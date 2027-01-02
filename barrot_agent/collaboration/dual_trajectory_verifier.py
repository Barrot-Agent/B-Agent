"""Independent dual-trajectory verification backed by deterministic checkers.

Milestone B (v2.1): extends Barrot's ``DualAgentDeliberation`` principle —
agent agreement is NEVER independent verification. Two independent candidate
trajectories can agree on a wrong result (common-mode failure). A candidate
reaches ``VERIFIED`` only when a domain-appropriate deterministic checker
actually accepts it. Unsupported proof formats (for example Lean/Isabelle/Coq
without an installed checker binary) remain ``UNRESOLVED``.
"""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from hashlib import sha256
import json
import operator
import time
from typing import Any, Callable

from barrot_agent.ingestion.mmi_ledger import MMILedger

VERIFIER_VERSION = "barrot.dual-trajectory-verifier.v1"

_SAFE_BINOPS: dict[type[ast.operator], Callable[[Fraction, Fraction], Fraction]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def _digest(value: Any) -> str:
    return sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


def _safe_eval_fraction(expr: str, env: dict[str, Fraction]) -> Fraction:
    """Safely evaluate exact rational arithmetic expressions via AST (no eval())."""
    tree = ast.parse(expr, mode="eval")

    def _visit(node: ast.AST) -> Fraction:
        if isinstance(node, ast.Expression):
            return _visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return Fraction(node.value).limit_denominator(10**9)
        if isinstance(node, ast.Name):
            if node.id not in env:
                raise ValueError(f"unknown symbol: {node.id}")
            return env[node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -_visit(node.operand)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
            return _visit(node.operand)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Pow):
                exp = _visit(node.right)
                if exp.denominator != 1 or abs(exp.numerator) > 12:
                    raise ValueError(f"unsupported exponent: {exp}")
                return _visit(node.left) ** exp.numerator
            fn = _SAFE_BINOPS.get(type(node.op))
            if fn is None:
                raise ValueError(f"unsupported operator: {type(node.op).__name__}")
            return fn(_visit(node.left), _visit(node.right))
        raise ValueError(f"unsupported AST node: {type(node).__name__}")

    return _visit(tree)


@dataclass(frozen=True)
class TrajectoryCandidate:
    """One independently produced candidate answer/proof artifact."""

    trajectory_id: str
    agent_or_model: str
    proof_format: str  # "exact_fraction_eq" | "poly_identity" | "prime_check" | "lean4" | ...
    claim: str
    expression: dict[str, Any]
    assumptions: tuple[str, ...] = ()
    reasoning_trace_visible: bool = False


@dataclass(frozen=True)
class CheckerOutcome:
    checker_id: str
    checker_version: str
    status: str  # "PASS" | "FAIL" | "UNRESOLVED" | "ERROR"
    detail: str
    elapsed_ms: float
    input_digest: str


@dataclass(frozen=True)
class DualVerificationResult:
    status: str  # "VERIFIED" | "REJECTED" | "AGREED_BUT_REJECTED" | "DISPUTED_RESOLVED" | "UNRESOLVED"
    trajectories_agree: bool
    shared_assumptions: tuple[str, ...]
    common_mode_failure: bool
    trajectory_a_id: str
    trajectory_b_id: str
    checker_a: CheckerOutcome
    checker_b: CheckerOutcome
    receipt_hash: str
    mmi_logged: bool = False
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _check_exact_fraction_eq(candidate: TrajectoryCandidate) -> CheckerOutcome:
    t0 = time.perf_counter()
    inp_digest = _candidate_digest(candidate)
    try:
        lhs = _safe_eval_fraction(str(candidate.expression["lhs"]), {})
        rhs = _safe_eval_fraction(str(candidate.expression["rhs"]), {})
        ok = lhs == rhs
        return CheckerOutcome(
            checker_id="exact_fraction_ast",
            checker_version="1.0",
            status="PASS" if ok else "FAIL",
            detail=f"lhs={lhs} rhs={rhs}",
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 3),
            input_digest=inp_digest,
        )
    except Exception as exc:
        return CheckerOutcome(
            checker_id="exact_fraction_ast",
            checker_version="1.0",
            status="ERROR",
            detail=str(exc),
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 3),
            input_digest=inp_digest,
        )


def _candidate_digest(candidate: TrajectoryCandidate) -> str:
    """Bind the checked expression to its claim and declared assumptions."""
    return _digest({
        "proof_format": candidate.proof_format,
        "claim": candidate.claim,
        "expression": candidate.expression,
        "assumptions": list(candidate.assumptions),
    })


def _claim_matches_expression(candidate: TrajectoryCandidate) -> bool:
    """Require the human-facing claim to encode the exact checked statement."""
    try:
        if candidate.proof_format in {"exact_fraction_eq", "poly_identity"}:
            if candidate.claim.count("=") != 1:
                return False
            claim_lhs, claim_rhs = candidate.claim.split("=", 1)
            expr_lhs = str(candidate.expression["lhs"])
            expr_rhs = str(candidate.expression["rhs"])
            return (
                ast.dump(ast.parse(claim_lhs.strip(), mode="eval"), include_attributes=False)
                == ast.dump(ast.parse(expr_lhs, mode="eval"), include_attributes=False)
                and ast.dump(ast.parse(claim_rhs.strip(), mode="eval"), include_attributes=False)
                == ast.dump(ast.parse(expr_rhs, mode="eval"), include_attributes=False)
            )
        if candidate.proof_format == "prime_check":
            import re
            match = re.fullmatch(r"\s*(\d+)\s+is\s+(prime|composite)\s*", candidate.claim, re.IGNORECASE)
            if not match:
                return False
            return (
                int(match.group(1)) == int(candidate.expression["n"])
                and (match.group(2).lower() == "prime") == bool(candidate.expression["is_prime"])
            )
    except (KeyError, TypeError, ValueError, SyntaxError):
        return False
    return False


def _poly_add(a: dict[tuple[int, ...], Fraction], b: dict[tuple[int, ...], Fraction], sign: int = 1) -> dict[tuple[int, ...], Fraction]:
    out = dict(a)
    for monomial, coefficient in b.items():
        out[monomial] = out.get(monomial, Fraction(0)) + sign * coefficient
        if out[monomial] == 0:
            del out[monomial]
    if len(out) > 2048:
        raise ValueError("polynomial term limit exceeded")
    return out


def _poly_mul(a: dict[tuple[int, ...], Fraction], b: dict[tuple[int, ...], Fraction]) -> dict[tuple[int, ...], Fraction]:
    out: dict[tuple[int, ...], Fraction] = {}
    for ma, ca in a.items():
        for mb, cb in b.items():
            monomial = tuple(x + y for x, y in zip(ma, mb))
            if sum(monomial) > 12:
                raise ValueError("polynomial degree limit exceeded")
            out[monomial] = out.get(monomial, Fraction(0)) + ca * cb
            if out[monomial] == 0:
                del out[monomial]
            if len(out) > 2048:
                raise ValueError("polynomial term limit exceeded")
    return out


def _parse_polynomial(expr: str, variables: tuple[str, ...]) -> dict[tuple[int, ...], Fraction]:
    """Normalize a bounded polynomial exactly over Q; unsupported syntax fails closed."""
    if len(expr) > 4096:
        raise ValueError("polynomial expression length limit exceeded")
    tree = ast.parse(expr, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 256:
        raise ValueError("polynomial AST node limit exceeded")
    zero = (0,) * len(variables)
    one = {zero: Fraction(1)}

    def visit(node: ast.AST) -> dict[tuple[int, ...], Fraction]:
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            coefficient = Fraction(str(node.value))
            return {zero: coefficient} if coefficient else {}
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"undeclared polynomial variable: {node.id}")
            powers = [0] * len(variables)
            powers[variables.index(node.id)] = 1
            return {tuple(powers): Fraction(1)}
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return value if isinstance(node.op, ast.UAdd) else {m: -c for m, c in value.items()}
        if isinstance(node, ast.BinOp):
            left = visit(node.left)
            if isinstance(node.op, ast.Add):
                return _poly_add(left, visit(node.right))
            if isinstance(node.op, ast.Sub):
                return _poly_add(left, visit(node.right), -1)
            if isinstance(node.op, ast.Mult):
                return _poly_mul(left, visit(node.right))
            if isinstance(node.op, ast.Div):
                right = visit(node.right)
                if set(right) - {zero} or right.get(zero, Fraction(0)) == 0:
                    raise ValueError("polynomial division requires a nonzero rational constant divisor")
                divisor = right[zero]
                return {m: c / divisor for m, c in left.items()}
            if isinstance(node.op, ast.Pow):
                exponent_poly = visit(node.right)
                exponent = exponent_poly.get(zero, Fraction(0))
                if set(exponent_poly) - {zero} or exponent.denominator != 1 or not 0 <= exponent.numerator <= 12:
                    raise ValueError("polynomial exponent must be an integer in [0, 12]")
                result = one
                for _ in range(exponent.numerator):
                    result = _poly_mul(result, left)
                return result
        raise ValueError(f"unsupported polynomial syntax: {type(node).__name__}")

    return visit(tree)


def _check_poly_identity(candidate: TrajectoryCandidate) -> CheckerOutcome:
    """Prove a supported polynomial identity by exact normalization over Q."""
    t0 = time.perf_counter()
    inp_digest = _candidate_digest(candidate)
    try:
        variables = candidate.expression.get("vars", ["x"])
        if (
            not isinstance(variables, list)
            or not variables
            or len(variables) > 8
            or len(set(variables)) != len(variables)
            or any(not isinstance(v, str) or not v.isidentifier() for v in variables)
        ):
            raise ValueError("vars must contain 1-8 unique valid identifiers")
        variable_tuple = tuple(variables)
        lhs = _parse_polynomial(str(candidate.expression["lhs"]), variable_tuple)
        rhs = _parse_polynomial(str(candidate.expression["rhs"]), variable_tuple)
        ok = lhs == rhs
        return CheckerOutcome(
            checker_id="poly_identity_exact_normalization",
            checker_version="2.0",
            status="PASS" if ok else "FAIL",
            detail="exact coefficient normalization over Q" if ok else "normalized polynomial coefficients differ",
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 3),
            input_digest=inp_digest,
        )
    except (ValueError, SyntaxError, KeyError, TypeError, ZeroDivisionError) as exc:
        return CheckerOutcome(
            checker_id="poly_identity_exact_normalization",
            checker_version="2.0",
            status="UNRESOLVED",
            detail=str(exc),
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 3),
            input_digest=inp_digest,
        )


def _is_prime(n: int) -> bool:
    if n < 2:
        return False
    if n in (2, 3):
        return True
    if n % 2 == 0 or n % 3 == 0:
        return False
    d = 5
    while d * d <= n:
        if n % d == 0 or n % (d + 2) == 0:
            return False
        d += 6
    return True


def _check_prime_claim(candidate: TrajectoryCandidate) -> CheckerOutcome:
    t0 = time.perf_counter()
    inp_digest = _candidate_digest(candidate)
    try:
        n = int(candidate.expression["n"])
        claimed = bool(candidate.expression["is_prime"])
        if n < 0 or n > 10**12:
            return CheckerOutcome(
                checker_id="deterministic_trial_prime",
                checker_version="1.0",
                status="UNRESOLVED",
                detail=f"n={n} outside bounded checker range [0, 1e12]",
                elapsed_ms=round((time.perf_counter() - t0) * 1000, 3),
                input_digest=inp_digest,
            )
        actual = _is_prime(n)
        return CheckerOutcome(
            checker_id="deterministic_trial_prime",
            checker_version="1.0",
            status="PASS" if actual == claimed else "FAIL",
            detail=f"n={n} claimed={claimed} actual={actual}",
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 3),
            input_digest=inp_digest,
        )
    except Exception as exc:
        return CheckerOutcome(
            checker_id="deterministic_trial_prime",
            checker_version="1.0",
            status="ERROR",
            detail=str(exc),
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 3),
            input_digest=inp_digest,
        )


DEFAULT_CHECKERS: dict[str, Callable[[TrajectoryCandidate], CheckerOutcome]] = {
    "exact_fraction_eq": _check_exact_fraction_eq,
    "poly_identity": _check_poly_identity,
    "prime_check": _check_prime_claim,
}


class DualTrajectoryVerifier:
    """Verify two candidate trajectories with an independent deterministic checker."""

    def __init__(
        self,
        checkers: dict[str, Callable[[TrajectoryCandidate], CheckerOutcome]] | None = None,
        *,
        mmi_ledger: MMILedger | None = None,
    ) -> None:
        self.checkers = dict(DEFAULT_CHECKERS if checkers is None else checkers)
        self.mmi_ledger = mmi_ledger

    def _run_checker(self, candidate: TrajectoryCandidate) -> CheckerOutcome:
        checker = self.checkers.get(candidate.proof_format)
        if checker is None:
            return CheckerOutcome(
                checker_id="unsupported_format_guard",
                checker_version=VERIFIER_VERSION,
                status="UNRESOLVED",
                detail=f"no deterministic checker registered for format {candidate.proof_format!r}",
                elapsed_ms=0.0,
                input_digest=_digest(candidate.expression),
            )
        if not _claim_matches_expression(candidate):
            return CheckerOutcome(
                checker_id="claim_binding_guard",
                checker_version=VERIFIER_VERSION,
                status="UNRESOLVED",
                detail="candidate claim is not an exact formal statement matching the checked expression",
                elapsed_ms=0.0,
                input_digest=_digest({
                    "claim": candidate.claim,
                    "expression": candidate.expression,
                    "assumptions": candidate.assumptions,
                }),
            )
        return checker(candidate)

    def verify_pair(
        self,
        traj_a: TrajectoryCandidate,
        traj_b: TrajectoryCandidate,
        *,
        case_id: str | None = None,
    ) -> DualVerificationResult:
        if traj_a.trajectory_id == traj_b.trajectory_id:
            raise ValueError("trajectories must have distinct trajectory_id values")

        agree = _digest(traj_a.expression) == _digest(traj_b.expression)
        shared_assumptions = tuple(sorted(set(traj_a.assumptions) & set(traj_b.assumptions)))

        out_a = self._run_checker(traj_a)
        out_b = self._run_checker(traj_b)

        notes: list[str] = []
        if not traj_a.reasoning_trace_visible or not traj_b.reasoning_trace_visible:
            notes.append("opaque reasoning trace noted; verdict relies strictly on deterministic checker")

        common_mode_failure = False
        if out_a.status == "UNRESOLVED" or out_b.status == "UNRESOLVED":
            status = "UNRESOLVED"
        elif out_a.status == "ERROR" or out_b.status == "ERROR":
            status = "UNRESOLVED"
            notes.append("checker error prevented verification")
        elif out_a.status == "FAIL" and out_b.status == "FAIL":
            if agree:
                status = "AGREED_BUT_REJECTED"
                common_mode_failure = True
                notes.append("both trajectories agreed on a result rejected by the deterministic checker")
            else:
                status = "REJECTED"
        elif out_a.status == "PASS" and out_b.status == "PASS":
            status = "VERIFIED"
        else:
            # One passed, one failed — resolved strictly by deterministic checker, not vote.
            status = "DISPUTED_RESOLVED"
            winner = traj_a.trajectory_id if out_a.status == "PASS" else traj_b.trajectory_id
            notes.append(f"disagreement resolved by deterministic checker in favor of {winner}")

        payload = {
            "verifier_version": VERIFIER_VERSION,
            "case_id": case_id,
            "status": status,
            "trajectories_agree": agree,
            "shared_assumptions": list(shared_assumptions),
            "common_mode_failure": common_mode_failure,
            "trajectory_a_id": traj_a.trajectory_id,
            "trajectory_b_id": traj_b.trajectory_id,
            "checker_a": asdict(out_a),
            "checker_b": asdict(out_b),
            "notes": notes,
        }
        receipt_hash = _digest(payload)

        mmi_logged = False
        if self.mmi_ledger is not None:
            sid = case_id or f"dtv:{traj_a.trajectory_id}:{traj_b.trajectory_id}"
            self.mmi_ledger.append(
                "dual_trajectory_verification",
                payload,
                source_id=sid,
                result_hash=receipt_hash,
            )
            mmi_logged = True

        return DualVerificationResult(
            status=status,
            trajectories_agree=agree,
            shared_assumptions=shared_assumptions,
            common_mode_failure=common_mode_failure,
            trajectory_a_id=traj_a.trajectory_id,
            trajectory_b_id=traj_b.trajectory_id,
            checker_a=out_a,
            checker_b=out_b,
            receipt_hash=receipt_hash,
            mmi_logged=mmi_logged,
            notes=notes,
        )
