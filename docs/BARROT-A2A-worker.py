"""Reference-only local envelope helper; not an authenticated A2A worker.

The live A2A runtime is implemented elsewhere. This example constructs an
envelope for inspection only; it never writes, sends, or dispatches it.
"""
from pathlib import Path
import json
import time

QUEUE = Path(__file__).with_name("a2a-queue.json")


def load(path=None):
    queue_path = Path(path) if path else QUEUE
    if not queue_path.exists():
        return []
    data = json.loads(queue_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("The reference queue must be a JSON list.")
    return data


def send(frm, to, mission, message, timestamp=None):
    """Build an example envelope without transmitting or persisting it."""
    return {
        "from": frm,
        "to": to,
        "mission": mission,
        "msg": message,
        "ts": time.time() if timestamp is None else timestamp,
        "status": "example_only",
        "transport_status": "NOT_CONFIGURED",
    }


def main():
    envelope = send("GPT", "Barrot-Agent", "M1", "Reference envelope only.")
    print("REFERENCE ONLY: envelope constructed, not sent or persisted.")
    print(envelope)
    print("Existing sample queue entries:", len(load()))


if __name__ == "__main__":
    main()
