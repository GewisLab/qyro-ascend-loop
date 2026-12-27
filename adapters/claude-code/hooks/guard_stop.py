"""Claude Code Stop hook: warns/blocks silent exit while a Q-Loop run is mid-flight without handoff/terminal state."""

from __future__ import annotations

import json
import pathlib
import sys

SAFE_EXIT_STATES = {
    "INIT",
    "WAITING_GPU_ORACLE",
    "WAITING_NPU_VERIFY",
    "READY_FOR_ARBITRATION",
    "DELIVERED_DOWNSTREAM",
    "DELIVERED_FULL",
    "BLOCKED",
}


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0

    cwd = pathlib.Path(payload.get("cwd") or ".")
    runs = cwd / ".qloop" / "runs"
    if not runs.exists():
        return 0
    dirs = [d for d in sorted(runs.iterdir()) if d.is_dir() and (d / "state.json").exists()]
    if not dirs:
        return 0
    latest = dirs[-1]
    try:
        state = json.loads((latest / "state.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0

    cur = state.get("state", "INIT")
    if cur not in SAFE_EXIT_STATES:
        print(
            f"[Q-Loop BLOCK] Run {state.get('run_id')} is still mid-flight in state '{cur}'. "
            "Transition to a terminal state (DELIVERED_*/BLOCKED) or a relay handoff state (WAITING_GPU_ORACLE/WAITING_NPU_VERIFY/READY_FOR_ARBITRATION) before stopping.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
