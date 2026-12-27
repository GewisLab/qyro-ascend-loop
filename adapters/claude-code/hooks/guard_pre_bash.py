"""Claude Code PreToolUse (Bash) mechanical guard.

Enforces:
1. Non-maintainer nodes (contributor_atomgit_only) CANNOT push to GitHub or run gh pr create / gh repo fork.
2. Even maintainer nodes CANNOT run gh pr create / push to QyroTech/* unless active run has G6 == PASS.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import sys

_REPO_SRC = pathlib.Path(__file__).resolve().parents[3] / "src"
if str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

GITHUB_WRITE_PATTERNS = [
    re.compile(r"\bgh\s+pr\s+create\b"),
    re.compile(r"\bgh\s+repo\s+fork\b"),
    re.compile(r"\bgit\s+push\b.*github\.com"),
    re.compile(r"\bgit\s+push\b.*\bgithub\b"),
]

UPSTREAM_PUSH_PATTERNS = [
    re.compile(r"\bgit\s+push\b.*QyroTech"),
    re.compile(r"\bgh\s+pr\s+create\b.*QyroTech"),
]


def _find_latest_g6(cwd: pathlib.Path) -> tuple[str | None, str | None]:
    runs = cwd / ".qloop" / "runs"
    if not runs.exists():
        return None, None
    dirs = [d for d in sorted(runs.iterdir()) if d.is_dir() and (d / "state.json").exists()]
    if not dirs:
        return None, None
    latest = dirs[-1]
    g6 = latest / "receipts" / "g6.json"
    if not g6.exists():
        return latest.name, "MISSING"
    try:
        return latest.name, json.loads(g6.read_text(encoding="utf-8")).get("status")
    except (OSError, json.JSONDecodeError):
        return latest.name, "INVALID"


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0

    cmd = str((payload.get("tool_input") or {}).get("command") or "")
    if not cmd:
        return 0
    cwd = pathlib.Path(payload.get("cwd") or ".")
    forge_role = os.environ.get("QLOOP_FORGE_ROLE", "contributor_atomgit_only").strip().lower()
    is_maintainer = forge_role in ("maintainer", "maintainer_dual_forge")

    if any(p.search(cmd) for p in GITHUB_WRITE_PATTERNS) and not is_maintainer:
        print(
            "[Q-Loop BLOCK] Non-maintainer node (AtomGit-only) cannot push to GitHub or create GitHub PRs. Push to AtomGit and hand off READY_FOR_ARBITRATION.",
            file=sys.stderr,
        )
        return 2

    if any(p.search(cmd) for p in UPSTREAM_PUSH_PATTERNS):
        run_id, g6_status = _find_latest_g6(cwd)
        if run_id and g6_status != "PASS":
            print(
                f"[Q-Loop BLOCK] Official QyroTech submission blocked: run {run_id} has G6={g6_status} (must be PASS).",
                file=sys.stderr,
            )
            return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
