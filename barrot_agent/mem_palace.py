#!/usr/bin/env python3
import datetime
import os

# MemPalace Constants
PALACE_ROOT = os.path.expanduser("~/B-Agent/MemPalace")
HALLS = ["facts", "events", "discoveries", "preferences", "advice"]


def initialize_palace(root=None):
    root = os.fspath(root) if root is not None else PALACE_ROOT
    for hall in HALLS:
        os.makedirs(f"{root}/hall_{hall}", exist_ok=True)
    print("MemPalace Structure Initialized.")


def store_memory(wing, room, hall, content, root=None):
    """
    wing: Project name (e.g., 'XRP_Accumulation')
    room: Sub-topic (e.g., 'syndrome_extraction')
    hall: One of the 5 Halls

    `root` is optional so a caller (a test or a bounded mission run) can use a
    temporary palace instead of the operator's home directory. The default is
    unchanged: PALACE_ROOT.
    """
    base = os.fspath(root) if root is not None else PALACE_ROOT
    if hall not in HALLS:
        raise ValueError(f"unknown hall: {hall!r}; expected one of {HALLS}")
    directory = f"{base}/hall_{hall}"
    os.makedirs(directory, exist_ok=True)
    path = f"{directory}/{wing}_{room}.md"
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with open(path, "a") as f:
        f.write(f"\n--- ENTRY: {timestamp} ---\n{content}\n")
    print(f"Memory anchored in {hall}: {wing}_{room}")
    return path


if __name__ == "__main__":
    initialize_palace()
    # Usage: python mem_palace.py [Wing] [Room] [Hall] [Content]
