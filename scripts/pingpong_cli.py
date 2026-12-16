#!/usr/bin/env python3
"""Minimal CLI for the baseline Barrot Ping-Pong engine (relay only)."""
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from barrot_agent.collaboration.ping_pong import (
    PingPongSession,
    PingPongOrchestrator,
)


def read_multiline(msg):
    print(msg)
    print("(Paste content. Type END on its own line to submit.)")
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() == "END":
            break
        lines.append(line)
    return "\n".join(lines).strip()


def new_session():
    print("\n=== NEW SESSION ===")
    data = read_multiline("\nOriginal data / prompt:")
    if not data:
        print("Empty data — aborting.")
        sys.exit(1)
    models_raw = input("Models (comma-separated, e.g. Claude,GPT,Grok): ").strip()
    models = [m.strip() for m in models_raw.split(",") if m.strip()]
    roles_raw = input("Roles (comma-separated, one per model): ").strip()
    roles = [r.strip() for r in roles_raw.split(",") if r.strip()]
    if len(models) != len(roles):
        print(f"✗ {len(models)} models but {len(roles)} roles — must match.")
        sys.exit(1)
    if not models:
        print("No models — aborting.")
        sys.exit(1)
    return PingPongSession(
        session_id=uuid.uuid4().hex[:12],
        original_data=data,
        models=models,
        roles=roles,
    )


def resume_session():
    existing = PingPongSession.list_sessions()
    if not existing:
        return None
    print("\nExisting sessions:")
    for i, sid in enumerate(existing, 1):
        try:
            s = PingPongSession.load(sid)
            done = len(s.history) >= len(s.models)
            state = "done" if done else "in progress"
            print(f"  {i}. {sid}  [{len(s.history)}/{len(s.models)} {state}]")
        except Exception as e:
            print(f"  {i}. {sid}  [corrupt: {e}]")
    choice = input("\nSelect number, session ID, or 'n' for new: ").strip()
    if choice.lower() == "n":
        return None
    try:
        if choice.isdigit():
            return PingPongSession.load(existing[int(choice) - 1])
        return PingPongSession.load(choice)
    except Exception as e:
        print(f"✗ Could not load: {e}")
        return None


def run_session(session):
    orch = PingPongOrchestrator(session)
    while len(session.history) < len(session.models):
        idx = len(session.history)
        next_model = session.models[idx]
        next_role = session.roles[idx]

        try:
            prompt = orch.next_prompt()
        except Exception as e:
            print(f"✗ Could not build prompt: {e}")
            return

        print("\n" + "=" * 72)
        print(f"Session {session.session_id} | Turn {idx + 1}/{len(session.models)}")
        print(f"Next: {next_model} ({next_role})")
        print("=" * 72)
        print(f"\n--- COPY EVERYTHING BELOW INTO {next_model} ---\n")
        print(prompt)
        print(f"\n--- END PROMPT ---\n")

        output = read_multiline(f"\nPaste {next_model}'s response:")
        if not output:
            print("Empty output — aborting.")
            return

        try:
            orch.ingest_output(output)
            print("✓ Ingested.")
        except Exception as e:
            print(f"✗ Ingest error: {e}")
            retry = input("Type 'retry' to re-ingest, anything else to abort: ").strip()
            if retry != "retry":
                return

        try:
            session = PingPongSession.load(session.session_id)
            orch = PingPongOrchestrator(session)
        except Exception as e:
            print(f"✗ Reload error: {e}")
            return

    print("\n" + "=" * 72)
    print("SESSION COMPLETE")
    print("=" * 72)
    if session.history:
        last = session.history[-1]
        print(f"\nLast turn: {last['model']} ({last['role']})")
        print("\n--- LAST OUTPUT ---\n")
        print(last["output"])
        print("\n--- END LAST OUTPUT ---")


def main():
    args = sys.argv[1:]
    if args and args[0] == "--new":
        session = new_session()
    elif args:
        try:
            session = PingPongSession.load(args[0])
        except Exception as e:
            print(f"✗ {e}")
            sys.exit(1)
    else:
        existing = PingPongSession.list_sessions()
        session = resume_session() if existing else new_session()
        if session is None:
            session = new_session()
    session.save()
    run_session(session)


if __name__ == "__main__":
    main()
