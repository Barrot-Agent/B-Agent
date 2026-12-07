#!/usr/bin/env python3
"""CAC-001 E1 — controlled comparison of the integrated cognitive cycle.

Task: predict whether a repository artifact still matches its audited
fingerprint, then verify. Ground truth is the existing
`barrot_agent.orchestration.shared_runtime.Fingerprint`, the same function the
audit used, so no label is invented.

Arms, on the same holdout items:
  A  raw heuristic, never verify            (existing behaviour, no integration)
  B  verify every item                      (accuracy ceiling, full cost)
  C  cognitive cycle, calibrated + gated    (the integration under test)

The train half fits the calibration map; the holdout half measures whether that
learning changes subsequent performance. Mutations are seeded, so the run is
reproducible.

Usage: python3 experiments/cac001/run_e1.py [--seed 7]
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from barrot_agent.cognition import (  # noqa: E402
    CalibrationModel,
    ClaimKind,
    CognitiveCycle,
    CognitiveState,
    Observation,
    check_state,
    discover,
)
from barrot_agent.gist_memory import GistMemory  # noqa: E402
from barrot_agent.orchestration.shared_runtime import Fingerprint  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
AUDIT = REPO / "barrot_capability_audit.json"
WORK = Path("/tmp/opencode/cac001-e1")
MUTATIONS = ("flip", "truncate", "append", "delete")


def fingerprint_of(path: Path, name: str) -> str | None:
    try:
        return Fingerprint.create(name, path.stat().st_size, path.read_text(encoding="utf-8")).value
    except (OSError, UnicodeDecodeError):
        return None


def build_items(seed: int) -> list[dict]:
    evidence = json.loads(AUDIT.read_text(encoding="utf-8"))["evidence"]
    names = sorted(evidence)
    rng = random.Random(seed)
    rng.shuffle(names)
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)

    items = []
    for index, name in enumerate(names):
        source = REPO / "scripts" / name
        target = WORK / name
        shutil.copy2(source, target)
        mutated = index % 2 == 1
        kind = "unchanged" if not mutated else MUTATIONS[rng.randrange(len(MUTATIONS))]
        if kind == "flip":
            data = bytearray(target.read_bytes())
            if data:
                offset = rng.randrange(len(data))
                data[offset] ^= 0xFF
                target.write_bytes(bytes(data))
        elif kind == "truncate":
            data = target.read_bytes()
            target.write_bytes(data[: max(0, len(data) - 17)])
        elif kind == "append":
            target.write_bytes(target.read_bytes() + b"\n# drift\n")
        elif kind == "delete":
            target.unlink()

        record = evidence[name]
        exists = target.exists()
        size_match = exists and target.stat().st_size == record["size"]
        label = int(exists and fingerprint_of(target, name) == record["fingerprint"])
        confidence = 0.05 if not exists else (0.75 if size_match else 0.4)
        items.append({
            "name": name,
            "subject": f"artifact:{name}",
            "mutation": kind,
            "exists": exists,
            "size_match": size_match,
            "size_ratio": (
                round(target.stat().st_size / max(1, record["size"]), 4) if exists else 0.0
            ),
            "label": label,
            "confidence": confidence,
            "recorded_size": record["size"],
            "fingerprint": record["fingerprint"],
        })
    return items


def score(pairs: list[tuple[float, float]], decisions: list[int], labels: list[int],
          verifications: int) -> dict:
    model = CalibrationModel(bins=5)
    audit_result = model.score(pairs)
    correct = sum(1 for decision, label in zip(decisions, labels) if decision == label)
    false_accept = sum(
        1 for decision, label in zip(decisions, labels) if decision == 1 and label == 0
    )
    return {
        "n": len(pairs),
        "brier": audit_result["brier"],
        "ece": audit_result["ece"],
        "accuracy": round(correct / len(pairs), 4),
        "false_accept_rate": round(false_accept / len(pairs), 4),
        "verifications": verifications,
        "verification_cost": round(verifications / len(pairs), 4),
    }


def run_arm_a(items: list[dict]) -> tuple[dict, list[int]]:
    pairs, decisions = [], []
    for item in items:
        p = item["confidence"]
        decision = int(p >= 0.5)
        pairs.append((p, float(item["label"])))
        decisions.append(decision)
    return score(pairs, decisions, [item["label"] for item in items], 0), decisions


def run_arm_b(items: list[dict]) -> dict:
    # Verification yields the answer, so the reported probability is the label.
    pairs = [(float(item["label"]), float(item["label"])) for item in items]
    decisions = [item["label"] for item in items]
    return score(pairs, decisions, [item["label"] for item in items], len(items))


def run_arm_c(items: list[dict], model: CalibrationModel | None) -> tuple[dict, CognitiveCycle]:
    cycle = CognitiveCycle(
        actions={"verify": lambda item: float(item["label"])},
        model=model or CalibrationModel(),
    )
    pairs, decisions, verifications = [], [], 0
    for item in items:
        prediction = {
            "subject": item["subject"],
            "predicate": "fingerprint_matches",
            "value": int(item["confidence"] >= 0.5),
            "confidence": item["confidence"],
            "uncertainty": round(1.0 - max(item["confidence"], 1 - item["confidence"]), 4),
            "provenance": "size-and-existence heuristic",
        }
        result = cycle.step(
            observation={
                "subject": item["subject"],
                "predicate": "size_matches_audit",
                "value": item["size_match"],
                "confidence": 1.0,
                "provenance": f"filesystem:{WORK.name}",
            },
            prediction=prediction,
            action="verify",
            action_kwargs={"item": item},
            resolve=lambda outcome: outcome,
            threshold=0.2,
            trust_ceiling=0.8,
        )
        p = result.calibrated_confidence
        if result.decision == "act":
            verifications += 1
            decision = item["label"]
        else:
            decision = int(p >= 0.5)
        pairs.append((p, float(item["label"])))
        decisions.append(decision)
    return score(pairs, decisions, [item["label"] for item in items], verifications), cycle


def retrieval_accuracy(items: list[dict], sample: int = 40) -> dict:
    memory = GistMemory()
    documents = [
        f"{item['name']} recorded size {item['recorded_size']} "
        f"fingerprint {item['fingerprint']}"
        for item in items
    ]
    hits = 0
    for item in items[:sample]:
        result = memory.compress(documents, f"{item['name']} fingerprint")
        top = documents[result.tokens[0].source_index] if result.tokens else ""
        if top.startswith(item["name"] + " "):
            hits += 1
    size = min(sample, len(items))
    return {"sample": size, "top1_accuracy": round(hits / size, 4)}


def cross_domain(items: list[dict]) -> list[dict]:
    observations = []
    for item in items:
        observations.append(Observation(
            item["subject"], "filesystem", "artifact", item["size_ratio"], "mutation-run",
        ))
        observations.append(Observation(
            item["subject"], "audit", "artifact", float(1 - item["label"]), "fingerprint-check",
        ))
    return [relation.to_dict() for relation in discover(observations)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=7)
    default_output = REPO / "experiments" / "cac001" / "evidence.json"
    parser.add_argument("--output", type=Path, default=default_output)
    args = parser.parse_args(argv)

    started = time.monotonic()
    items = build_items(args.seed)
    split = len(items) // 2
    train, holdout = items[:split], items[split:]

    arm_a, _ = run_arm_a(holdout)
    arm_b = run_arm_b(holdout)
    arm_c_before, _ = run_arm_c(holdout, None)

    train_start = time.monotonic()
    _, train_cycle = run_arm_c(train, None)
    model = train_cycle.fit_calibration()
    train_seconds = round(time.monotonic() - train_start, 4)

    hold_start = time.monotonic()
    arm_c, hold_cycle = run_arm_c(holdout, model)
    hold_seconds = round(time.monotonic() - hold_start, 4)

    findings = check_state(hold_cycle.state)
    unresolved = [
        claim for claim in hold_cycle.state.claims
        if claim.kind == ClaimKind.PREDICTION.value
        and hold_cycle.state.outcome_for(claim.claim_id) is None
    ]
    flagged = {
        finding.claim_ids[0] for finding in findings if finding.code == "UNRESOLVED_PREDICTION"
    }
    restored = CognitiveState.from_dict(hold_cycle.state.to_dict())

    evidence = {
        "experiment": "CAC-001-E1",
        "seed": args.seed,
        "mutation_dir": str(WORK),
        "items": len(items),
        "train": len(train),
        "holdout": len(holdout),
        "label_balance": round(sum(item["label"] for item in items) / len(items), 4),
        "arms": {
            "A_raw_no_verify": arm_a,
            "B_verify_all": arm_b,
            "C_before_fit": arm_c_before,
            "C_after_fit": arm_c,
        },
        "learning": {
            "model_fitted_on": model.fitted_on,
            "model_table": list(model.table),
            "brier_delta_fit_only": round((arm_c["brier"] or 0) - (arm_c_before["brier"] or 0), 6),
            "brier_delta_C_minus_A": round((arm_c["brier"] or 0) - (arm_a["brier"] or 0), 6),
        },
        "metacognition": {
            "findings": len(findings),
            "unresolved_predictions": len(unresolved),
            "all_unresolved_flagged": len(unresolved) == len(flagged),
            "by_code": {},
        },
        "state": {
            "version": hold_cycle.state.version,
            "claims": len(hold_cycle.state.claims),
            "digest": hold_cycle.state.digest,
            "round_trip_digest_matches": restored.digest == hold_cycle.state.digest,
            "kind_counts": {
                kind.value: len(hold_cycle.state.by_kind(kind)) for kind in ClaimKind
            },
        },
        "determinism": {
            "stable": [
                "items", "train", "holdout", "label_balance", "arms", "learning",
                "metacognition", "state.version", "state.claims",
                "state.round_trip_digest_matches", "memory_retrieval",
                "cross_domain[].holds", "cross_domain[].coefficient",
            ],
            "varies": [
                "state.digest", "claim observed_at timestamps", "resources.*_seconds",
            ],
            "reason": (
                "Claims embed wall-clock timestamps, so the state digest changes per run."
            ),
        },
        "memory_retrieval": retrieval_accuracy(items),
        "cross_domain": cross_domain(items),
        "resources": {
            "train_seconds": train_seconds,
            "holdout_seconds": hold_seconds,
            "total_seconds": round(time.monotonic() - started, 4),
            "files_materialised": len(items),
            "tokens_used": 0,
        },
    }
    counts: dict[str, int] = {}
    for finding in findings:
        counts[finding.code] = counts.get(finding.code, 0) + 1
    evidence["metacognition"]["by_code"] = counts

    wrong = [
        claim for claim in hold_cycle.state.by_kind(ClaimKind.PREDICTION)
        if hold_cycle.state.outcome_for(claim.claim_id) is not None
        and float(claim.value)
        != float(hold_cycle.state.outcome_for(claim.claim_id).value)
    ]
    flagged_ids = {cid for finding in findings for cid in finding.claim_ids}
    evidence["error_detection"] = {
        "wrong_verified_predictions": len(wrong),
        "wrong_flagged_by_metacognition": sum(
            1 for claim in wrong if claim.claim_id in flagged_ids
        ),
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    shown = (
        "arms", "learning", "metacognition", "state", "memory_retrieval", "resources",
    )
    print(json.dumps({key: evidence[key] for key in shown}, indent=2))
    print(f"evidence: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
