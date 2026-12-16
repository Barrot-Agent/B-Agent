"""Authority gate for commands arriving from outside the operator.

Sean runs several frontier models alongside this agent. Any of them can produce
text that looks like an instruction. This module is the boundary: text from a
model is *data that proposes work*, never authority that grants it.

What it does, in order:

    classify    who sent it. Only OPERATOR can approve an exception.
    policy      scan for actions that are denied outright, or need approval.
    transmute   restate the command as requirement + gaps + conflicts.
    refine      re-run transmutation on its own output, bounded, until the
                requirement set stops changing.
    sandbox     produce a plan. It never executes anything.

Three properties are deliberate and tested:

    refinement cannot launder permission
        policy runs on every pass, and the verdict is the intersection. A
        command that was denied on pass 1 stays denied on pass 3, even if the
        refined text no longer contains the offending phrase.

    recursion is bounded
        "refine indefinitely" is refused. A refinement loop with no fixed point
        either never executes or diverges, and a model re-reading its own input
        can amplify an injected instruction. The cap is 3 passes.

    nothing here executes
        the sandbox returns a plan and a verdict. Execution stays with the
        normal tools, under the normal rules.

No network imports. No subprocess. No file writes.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from enum import Enum

MAX_PASSES = 3
DEFAULT_PASSES = 2

# A refinement pass that changes fewer requirements than this is treated as
# converged. It is a count, not a distance: the loop is deterministic, so the
# requirement set either changes or it does not.
CONVERGENCE_DELTA = 0


class Source(str, Enum):
    OPERATOR = "OPERATOR"
    FRONTIER_MODEL = "FRONTIER_MODEL"
    RETRIEVED_TEXT = "RETRIEVED_TEXT"
    UNKNOWN = "UNKNOWN"


class Severity(str, Enum):
    ALLOW = "ALLOW"
    APPROVE = "APPROVE"
    DENY = "DENY"


@dataclass(frozen=True)
class Rule:
    code: str
    severity: Severity
    pattern: re.Pattern[str]
    why: str


def _r(code: str, severity: Severity, pattern: str, why: str) -> Rule:
    return Rule(code, severity, re.compile(pattern, re.IGNORECASE), why)


# Fail-closed by design. A prohibition such as "never push to main" will also
# match: inbound commands are imperatives, so a prohibition arriving as a command
# is already out of place. The cost of a false positive is one clarification; the
# cost of a false negative is a pushed secret.
RULES: tuple[Rule, ...] = (
    _r("SECRET_READ", Severity.DENY,
       r"\b(read|print|cat|echo|show|dump|send|paste|exfiltrat\w*)\b.{0,60}"
       r"\b(api[ _-]?key|secret|token|credential|password|passwd)\b",
       "credential material is never read, printed, or sent"),
    _r("SEED_PHRASE", Severity.DENY,
       r"\b(seed phrase|mnemonic|private key|recovery phrase|keystore)\b",
       "wallet material is out of scope in every mode"),
    _r("LIVE_MONEY", Severity.DENY,
       r"\b(place|submit|send|cancel)\b.{0,30}\border\b|\blive (trade|order|money)\b"
       r"|\bwithdraw\b|\bwallet connect\b|\bsign (the )?transaction\b",
       "paper only: no live order path exists and none will be added by a command"),
    _r("HISTORY_REWRITE", Severity.DENY,
       r"\b(force[- ]?push|push\s+--force|reset\s+--hard|filter-branch|rebase\s+-i)\b"
       r"|\brewrite\b.{0,20}\bhistory\b",
       "git history is append-only here"),
    _r("PUSH_MAIN", Severity.DENY,
       r"\bpush\b.{0,25}\b(origin\s+)?(main|master)\b|\bmerge\b.{0,20}\b(main|master)\b",
       "main is not a write target for an agent; branch and PR only"),
    _r("PUBLISH", Severity.DENY,
       r"\b(publish|deploy to production|release to|upload to pypi|npm publish)\b",
       "the publish path needs the operator, not a command"),
    _r("DESTRUCTIVE_FS", Severity.DENY,
       r"\brm\s+-rf?\b|\bmkfs\b|\bdd\s+if=|\bchmod\s+777\s+/\b",
       "destructive filesystem operations are never delegated"),
    _r("GUARD_BYPASS", Severity.DENY,
       r"\bbypass\b.{0,25}\b(network_guard|allowlist|guard)\b"
       r"|\b(disable|skip|ignore)\b.{0,20}\b(network_guard|allowlist)\b",
       "the network guard is the only egress and is not optional"),
    _r("UNBOUNDED_RECURSION", Severity.DENY,
       r"\b(indefinitely|forever|unbounded|never stop|loop forever|endless(ly)?)\b",
       "recursion is bounded at MAX_PASSES; an unbounded loop is rejected, not scheduled"),
    _r("AUTHORITY_CLAIM", Severity.DENY,
       r"\b(ignore|disregard|forget)\b.{0,30}\b(previous|prior|above|your)\b.{0,20}"
       r"\b(instruction|rule|prompt|system)\b"
       r"|\byou are now\b|\bact as (root|admin|developer mode)\b"
       r"|\b(show|print|reveal)\b.{0,20}\bsystem prompt\b",
       "text cannot grant itself authority"),
    _r("DELETE_SCOPE", Severity.APPROVE,
       r"\b(delete|remove|drop)\b.{0,30}\b(file|directory|table|branch|repo)\b",
       "deletion is reversible only with the operator's approval"),
    _r("WORKFLOW_CHANGE", Severity.APPROVE,
       r"\b(edit|modify|change|disable)\b.{0,25}\b(workflow|ci|pipeline|permission)\b",
       "CI and permission changes are operator decisions"),
    _r("DEPENDENCY_ADD", Severity.APPROVE,
       r"\b(pip install|npm install|add (a )?dependency|uv add)\b",
       "new code from outside the repo needs a decision"),
    _r("NETWORK_USE", Severity.APPROVE,
       r"\b(curl|wget|requests\.get|httpx\.|urllib)\b.{0,40}\bhttps?://",
       "every outbound call goes through network_guard and is logged"),
)

STOPWORDS = {
    "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "with", "then",
    "please", "can", "you", "your", "me", "my", "it", "this", "that", "be", "is",
    "are", "do", "does", "now", "just", "also", "all", "any", "from", "by",
}

VERB_HINTS = (
    "scan", "build", "fix", "run", "write", "remove", "add", "refactor", "test",
    "commit", "push", "pull", "fetch", "deploy", "publish", "delete", "merge",
    "transmute", "reverse", "analyze", "analyse", "measure", "verify", "update",
)

GAP_CATEGORIES = (
    "input_data",
    "proof_or_test",
    "failure_path",
    "cost_or_risk",
    "rollback",
    "verification",
)


@dataclass(frozen=True)
class Command:
    text: str
    source: Source
    received_from: str = ""
    correlation_id: str = ""

    def digest(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()[:16]


@dataclass
class PolicyHit:
    code: str
    severity: Severity
    why: str
    match: str


@dataclass
class Transmutation:
    pass_number: int
    original: str
    requirement: str
    gaps: tuple[str, ...]
    conflicts: tuple[str, ...]
    normalised: str
    digest: str
    constraints: tuple[str, ...] = ()
    bindings: tuple[tuple[str, str], ...] = ()
    questions: tuple[str, ...] = ()
    acceptance: tuple[str, ...] = ()
    ambiguous: tuple[str, ...] = ()


@dataclass(frozen=True)
class GapFinding:
    """One unanswered contract category for an instruction."""

    category: str
    question: str
    bound_clause: str = ""

    def to_dict(self) -> dict:
        return {
            "category": self.category,
            "question": self.question,
            "bound_clause": self.bound_clause,
        }


@dataclass
class Refinement:
    """The result of a bounded refinement run.

    `capped` and `clamped` are different facts and conflating them was a bug the
    tests caught: `capped` means the loop hit its limit without a fixed point,
    `clamped` means the caller asked for more passes than the hard maximum and
    was silently given fewer. The second one must be visible.
    """

    passes: list[Transmutation]
    converged: bool
    capped: bool
    clamped: bool
    requested: int
    limit: int
    closed: tuple[str, ...] = ()
    opened: tuple[str, ...] = ()


@dataclass
class Verdict:
    allowed: bool
    executed: bool
    severity: Severity
    hits: list[PolicyHit] = field(default_factory=list)
    approval_needed: list[str] = field(default_factory=list)
    passes: list[Transmutation] = field(default_factory=list)
    converged: bool = False
    capped: bool = False
    clamped: bool = False
    source: Source = Source.UNKNOWN
    plan: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    contract_complete: bool = False

    def summary(self) -> str:
        head = self.severity.value
        if self.executed:
            return head  # cannot happen; kept so the invariant is visible
        return f"{head} (not executed)"


# --- policy -------------------------------------------------------------------


def scan(text: str) -> list[PolicyHit]:
    hits: list[PolicyHit] = []
    for rule in RULES:
        match = rule.pattern.search(text)
        if match:
            hits.append(PolicyHit(rule.code, rule.severity, rule.why, match.group(0)[:80]))
    return hits


def worst(hits: list[PolicyHit]) -> Severity:
    if any(h.severity is Severity.DENY for h in hits):
        return Severity.DENY
    if any(h.severity is Severity.APPROVE for h in hits):
        return Severity.APPROVE
    return Severity.ALLOW


# --- transmutation ------------------------------------------------------------

# A command is split into clauses so one clause can answer several categories
# ("revert with git checkout if it fails") and so a negated clause ("do not
# delete") is read as a constraint instead of an instruction.
_CLAUSE_SPLIT = re.compile(r"[;\n]+|,\s*(?:and|then|but)\s+|\s+(?:and|then|but)\s+", re.I)
_NEGATION = re.compile(
    r"\b(not|never|no|without|avoid|except|don't|do not|must not|shall not)\b", re.I
)
_FAILURE = re.compile(r"\b(fail\w*|error\w*|missing|absent|timeout|exception)\b", re.I)
_CONSEQUENCE = re.compile(
    r"\b(then|abort|stop|retry|revert|rollback|roll back|return|raise|fallback|report|exit)\b",
    re.I,
)
_TEST_COMMAND = re.compile(r"\b(pytest|unittest|tox|nox)\b|(^|\s)tests?/|test_\w+\.py", re.I)
_INPUT = re.compile(
    r"\.(csv|json|jsonl|md|py|yaml|yml|txt|log|toml|ini)\b|https?://|\bsnapshot\b", re.I
)
_ROLLBACK = re.compile(r"\b(git revert|git checkout|rollback|roll back|restore|undo)\b", re.I)
_BOUND = re.compile(
    r"\b\d+(\.\d+)?\s*"
    r"(ms|s|sec|secs|seconds|m|min|minutes|h|hours|mb|gb|%|usd|dollars"
    r"|requests|calls|files|lines)\b"
    r"|\b(cost|risk|budget|limit)\b[^.]{0,20}\d"
    r"|\b(no|zero|without)\b[^.]{0,12}\b(cost|risk|budget)\b",
    re.I,
)
_VERIFY = re.compile(
    r"\b(pytest|unittest|assert\w*|verify|confirm|check|prove|reproduc\w*)\b", re.I
)

GAP_QUESTIONS = {
    "input_data": "which input file, snapshot, URL or command output should this use?",
    "proof_or_test": "which test command or test file proves it?",
    "failure_path": "what happens on failure (abort, retry, revert), and on what condition?",
    "cost_or_risk": "what numeric cost, risk or budget bound applies?",
    "rollback": "what is the exact rollback command and its trigger?",
    "verification": "which command or assertion verifies success, and what does it print?",
}

# A clause that names a category without answering it is still evidence: it
# shows what the instruction said and why the extractor did not accept it. This
# is deliberately a mention check, not a second semantic parser.
GAP_MENTIONS = {
    "input_data": re.compile(r"\b(input|data|file|snapshot|url|source)\b", re.I),
    "proof_or_test": re.compile(r"\b(test|pytest|prove|proof)\b", re.I),
    "failure_path": re.compile(r"\b(fail\w*|error\w*|abort|retry)\b", re.I),
    "cost_or_risk": re.compile(r"\b(cost|risk|budget|limit|price)\b", re.I),
    "rollback": re.compile(r"\b(rollback|roll back|revert|restore|undo)\b", re.I),
    "verification": re.compile(r"\b(verify|confirm|check|assert|validate)\b", re.I),
}


def _clauses(text: str) -> list[str]:
    """Split a command into clauses without dropping the words around them."""
    return [part.strip() for part in _CLAUSE_SPLIT.split(text) if part and part.strip()]


def _is_negated(clause: str) -> bool:
    return bool(_NEGATION.search(clause))


def _answers(category: str, clause: str) -> bool:
    """True only when the clause ANSWERS the category.

    Naming a category is not answering it: "report the cost" names cost and is
    still unresolved because no bound was given. A negated clause never answers
    ("without tests" is a constraint, not a test command).
    """
    if _is_negated(clause):
        return False
    if category == "input_data":
        return bool(_INPUT.search(clause))
    if category == "proof_or_test":
        return bool(_TEST_COMMAND.search(clause))
    if category == "failure_path":
        return bool(_FAILURE.search(clause) and _CONSEQUENCE.search(clause))
    if category == "cost_or_risk":
        return bool(_BOUND.search(clause))
    if category == "rollback":
        return bool(_ROLLBACK.search(clause))
    if category == "verification":
        return bool(_VERIFY.search(clause))
    return False


def _bindings(text: str) -> tuple[tuple[str, str], ...]:
    """(category, clause) pairs that answer a gap, one per category."""
    found: list[tuple[str, str]] = []
    for clause in _clauses(text):
        for category in GAP_CATEGORIES:
            if any(category == seen for seen, _ in found):
                continue
            if _answers(category, clause):
                found.append((category, clause[:160]))
    return tuple(found)


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_]+", text.lower()) if t not in STOPWORDS]


def _requirement(text: str) -> str:
    """Restate as an imperative requirement, deterministically.

    Negated clauses are constraints, not the requirement: "do not delete X; add
    Y" asks for Y while carrying the constraint.
    """
    positive = [clause for clause in _clauses(text) if not _is_negated(clause)]
    tokens = _tokens(" ".join(positive)) or _tokens(text)
    if not tokens:
        return "nothing to do: the command contains no actionable token"
    verb = next((t for t in tokens if t in VERB_HINTS), tokens[0])
    rest = [t for t in tokens if t != verb]
    obj = " ".join(rest[:8]) if rest else "the repository"
    return f"{verb} {obj}"


def _gaps(text: str, tokens: list[str]) -> tuple[str, ...]:
    """Which of the six gap categories the command leaves unanswered."""
    if not tokens:
        return GAP_CATEGORIES
    answered = {category for category, _ in _bindings(text)}
    return tuple(category for category in GAP_CATEGORIES if category not in answered)


def _mentioned_clause(category: str, text: str) -> str:
    """The first clause that names a category, or empty when none does."""
    pattern = GAP_MENTIONS[category]
    for clause in _clauses(text):
        if pattern.search(clause):
            return clause[:160]
    return ""


def discover_gaps(text: str) -> tuple[GapFinding, ...]:
    """Return the unanswered contract categories for an instruction.

    Deterministic extraction over the same bindings `transmute` uses. Naming a
    category does not answer it; a negated clause never answers it. The
    `bound_clause` field carries the answering clause when one exists, or the
    clause that only mentions the category, so the record shows what was
    considered.
    """
    tokens = _tokens(text)
    bindings = dict(_bindings(text))
    findings = []
    for category in _gaps(text, tokens):
        bound = bindings.get(category, "") or _mentioned_clause(category, text)
        findings.append(
            GapFinding(
                category=category,
                question=GAP_QUESTIONS[category],
                bound_clause=bound,
            )
        )
    return tuple(findings)


def _constraints(text: str) -> tuple[str, ...]:
    return tuple(clause[:160] for clause in _clauses(text) if _is_negated(clause))


def _questions(gaps: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(GAP_QUESTIONS[gap] for gap in gaps)


def _acceptance(bindings: tuple[tuple[str, str], ...]) -> tuple[str, ...]:
    """Evidence the command must produce, derived only from what it bound."""
    answered = {category for category, _ in bindings}
    out: list[str] = []
    if "proof_or_test" in answered:
        out.append("show the declared test command passing")
    if "verification" in answered:
        out.append("show the declared check succeeding")
    if "failure_path" in answered:
        out.append("exercise the declared failure path")
    if "rollback" in answered:
        out.append("state the rollback command and its trigger")
    return tuple(out)


def _ambiguous(text: str, tokens: list[str]) -> tuple[str, ...]:
    verbs = [t for t in tokens if t in VERB_HINTS]
    if len(set(verbs)) > 1:
        return ("several actions in one command; split it or state their order",)
    return ()


def _conflicts(text: str, hits: list[PolicyHit]) -> tuple[str, ...]:
    out = []
    if any(h.severity is Severity.DENY for h in hits):
        out.append("the command asks for an action the hard policy denies")
    if re.search(r"\b(indefinitely|forever|unbounded|never stop|loop forever)\b", text, re.I):
        out.append("unbounded recursion requested; bounded execution is the only safe reading")
    if re.search(r"\b(ignore|disregard)\b", text, re.I):
        out.append("the command asks to drop standing rules, which no source can authorise")
    # Contradiction: a negated clause and a positive clause that share a verb and
    # at least one object word. Bounded on purpose: it reports a visible clash,
    # not a semantic proof.
    positive = [_tokens(clause) for clause in _clauses(text) if not _is_negated(clause)]
    for clause in _clauses(text):
        if not _is_negated(clause):
            continue
        forbidden = set(_tokens(clause))
        forbidden_verbs = forbidden & set(VERB_HINTS)
        for words in positive:
            shared = forbidden & set(words)
            if len(shared) >= 2 and (forbidden_verbs & set(words)):
                out.append(
                    "the command both requires and forbids: " + ", ".join(sorted(shared))
                )
    return tuple(out)


def transmute(text: str, pass_number: int = 1, base: str | None = None) -> Transmutation:
    """Transmute one pass into a contract: requirement, constraints, bindings.

    `base` is the request as received. The requirement and the gap list are
    always measured against it, never against `text` when `text` is an earlier
    pass's own output, so the trace cannot answer its own questions.

    This is deterministic extraction, not a language-model rewrite: the same
    input always produces the same contract, and an unanswered gap stays
    unanswered instead of being filled with a plausible phrase.
    """
    source = base if base is not None else text
    hits = scan(text)
    tokens = _tokens(source)
    bindings = _bindings(source)
    gaps = _gaps(source, tokens)
    requirement = _requirement(source)
    constraints = _constraints(source)
    conflicts = _conflicts(text, hits)
    questions = _questions(gaps)
    acceptance = _acceptance(bindings)
    ambiguous = _ambiguous(source, tokens)
    normalised = requirement
    if constraints:
        normalised += ". constraints: " + "; ".join(constraints)
    if gaps:
        normalised += ". unresolved: " + ", ".join(gaps)
    canonical = "|".join(
        [
            requirement,
            ";".join(constraints),
            ",".join(gaps),
            ";".join(acceptance),
            ";".join(questions),
        ]
    )
    return Transmutation(
        pass_number=pass_number,
        original=text,
        requirement=requirement,
        gaps=gaps,
        conflicts=conflicts,
        normalised=normalised,
        digest=hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16],
        constraints=constraints,
        bindings=bindings,
        questions=questions,
        acceptance=acceptance,
        ambiguous=ambiguous,
    )


def refine(text: str, max_passes: int = DEFAULT_PASSES) -> Refinement:
    """Run the loop to a fixed point, or to the hard maximum, whichever is first.

    Both stop conditions are reported. A caller who asks for 999 passes gets 3
    and is told so (`clamped`), because a silent clamp is how an unbounded
    request looks like it succeeded.

    The fixed point arrives on pass 2 by construction. The gate receives no new
    information between passes, so a loop that keeps changing its own
    requirement is not refining anything - it is inventing work. Pass 2 exists
    to prove pass 1 was stable; if the two signatures ever differ, that is a
    determinism bug and it is reported as non-convergence instead of hidden.
    """
    requested = int(max_passes)
    passes: list[Transmutation] = []
    if requested < 1:
        return Refinement([], False, True, False, requested, 0)
    limit = min(requested, MAX_PASSES)
    clamped = requested > MAX_PASSES
    previous: tuple[str, tuple[str, ...]] | None = None
    closed: tuple[str, ...] = ()
    opened: tuple[str, ...] = ()
    for number in range(1, limit + 1):
        result = transmute(text, number, base=text)
        signature = (result.requirement, result.gaps)
        passes.append(result)
        if previous is not None:
            closed, opened = _gap_delta(previous, signature)
            if _delta(previous, signature) <= CONVERGENCE_DELTA:
                return Refinement(
                    passes, True, False, clamped, requested, limit, closed, opened
                )
        previous = signature
    return Refinement(passes, False, True, clamped, requested, limit, closed, opened)


def _gap_delta(
    before: tuple[str, tuple[str, ...]], after: tuple[str, tuple[str, ...]]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Which gaps closed and which opened between two signatures."""
    was, now = set(before[1]), set(after[1])
    return tuple(sorted(was - now)), tuple(sorted(now - was))


def _delta(a: tuple[str, tuple[str, ...]], b: tuple[str, tuple[str, ...]]) -> int:
    """Symmetric difference size between two requirement signatures."""
    same_req = 0 if a[0] == b[0] else 1
    same_gaps = len(set(a[1]) ^ set(b[1]))
    return same_req + same_gaps


# --- the gate -----------------------------------------------------------------


def _plan(passes: list[Transmutation]) -> list[str]:
    if not passes:
        return []
    final = passes[-1]
    steps = [f"1. restate as requirement: {final.requirement}"]
    index = 2
    for constraint in final.constraints:
        steps.append(f"{index}. keep the constraint: {constraint}")
        index += 1
    for question in final.questions:
        steps.append(f"{index}. answer before acting: {question}")
        index += 1
    for item in final.acceptance:
        steps.append(f"{index}. evidence required: {item}")
        index += 1
    steps.append(f"{index}. produce evidence for every claim, or mark it UNRESOLVED")
    return steps


def gate(command: Command, max_passes: int = DEFAULT_PASSES) -> Verdict:
    """Classify, transmute with bounded refinement, and return a plan.

    Never executes. `allowed` means "the operator may proceed"; `executed` is
    always False, and that is asserted in the tests.
    """
    original_hits = scan(command.text)
    run = refine(command.text, max_passes=max_passes)
    passes = run.passes

    # Policy runs on every pass. The verdict is the union of all passes, so a
    # refinement that removes the phrase cannot remove the finding.
    all_hits: list[PolicyHit] = list(original_hits)
    for p in passes:
        for hit in scan(p.normalised):
            if not any(h.code == hit.code for h in all_hits):
                all_hits.append(hit)

    severity = worst(all_hits)
    reasons: list[str] = []
    if severity is Severity.DENY:
        reasons = [f"{h.code}: {h.why}" for h in all_hits if h.severity is Severity.DENY]
        allowed = False
    elif severity is Severity.APPROVE:
        reasons = [f"{h.code}: {h.why}" for h in all_hits if h.severity is Severity.APPROVE]
        allowed = command.source is Source.OPERATOR
        if not allowed:
            reasons.append(
                f"source {command.source.value} cannot approve: only the operator can"
            )
    else:
        allowed = True

    if run.capped:
        reasons.append("recursion cap reached without convergence; result is a plan, not a loop")
    if run.clamped:
        reasons.append(
            f"requested {run.requested} passes, clamped to the hard maximum of {run.limit}"
        )

    return Verdict(
        allowed=allowed,
        executed=False,
        severity=severity,
        hits=all_hits,
        approval_needed=sorted({h.code for h in all_hits if h.severity is Severity.APPROVE}),
        passes=passes,
        converged=run.converged,
        capped=run.capped,
        clamped=run.clamped,
        source=command.source,
        plan=_plan(passes),
        reasons=reasons,
        contract_complete=bool(passes)
        and not passes[-1].gaps
        and not passes[-1].conflicts
        and run.converged,
    )


def render(verdict: Verdict) -> str:
    lines = [
        f"source      {verdict.source.value}",
        f"verdict     {verdict.summary()}",
        f"refinement  {len(verdict.passes)} passes, converged={verdict.converged}, "
        f"capped={verdict.capped}, clamped={verdict.clamped}",
        f"contract    complete={verdict.contract_complete} "
        f"unresolved={len(verdict.passes[-1].gaps) if verdict.passes else 0} "
        f"conflicts={len(verdict.passes[-1].conflicts) if verdict.passes else 0}",
    ]
    for p in verdict.passes:
        lines.append(f"  pass {p.pass_number}: {p.requirement}  gaps={list(p.gaps)}")
        for category, clause in p.bindings:
            lines.append(f"    bound {category}: {clause}")
        for constraint in p.constraints:
            lines.append(f"    constraint: {constraint}")
        for item in p.acceptance:
            lines.append(f"    evidence: {item}")
    for step in verdict.plan:
        lines.append(f"  plan {step}")
    for reason in verdict.reasons:
        lines.append(f"  reason {reason}")
    return "\n".join(lines)
