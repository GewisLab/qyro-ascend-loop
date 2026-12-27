"""Claude Code SubagentStop hook: validates red-team structured output and appends UTC+8 audit log."""

from __future__ import annotations

import datetime as _dt
import json
import pathlib
import sys

UTC8 = _dt.timezone(_dt.timedelta(hours=8))


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0

    cwd = pathlib.Path(payload.get("cwd") or ".")
    subagent_type = str(payload.get("subagent_type") or payload.get("agent_name") or "")

    # Append cross-platform audit entry (no bash date -d dependency!)
    audit_dir = cwd / ".qloop" / "tmp"
    audit_dir.mkdir(parents=True, exist_ok=True)
    ts = _dt.datetime.now(UTC8).isoformat(timespec="seconds")
    entry = {"timestamp_utc8": ts, "subagent_type": subagent_type, "event": "SubagentStop"}
    with (audit_dir / "audit.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # Enforce red-team executable verdict file when redteam-challenger finishes
    if "redteam" in subagent_type.lower():
        runs = cwd / ".qloop" / "runs"
        if runs.exists():
            dirs = [d for d in sorted(runs.iterdir()) if d.is_dir() and (d / "state.json").exists()]
            if dirs:
                verdict_path = dirs[-1] / "adversarial" / "redteam_verdict.json"
                if not verdict_path.exists():
                    print(
                        f"[Q-Loop BLOCK] redteam-challenger stopped without writing {verdict_path}",
                        file=sys.stderr,
                    )
                    return 2
                try:
                    data = json.loads(verdict_path.read_text(encoding="utf-8"))
                    if data.get("verdict") not in ("PASS", "FAIL"):
                        print("[Q-Loop BLOCK] redteam_verdict.json must have verdict in PASS|FAIL", file=sys.stderr)
                        return 2
                    for atk in data.get("attacks", []):
                        if atk.get("status") == "BROKEN" and not atk.get("reproducer_path"):
                            print(
                                f"[Q-Loop BLOCK] Red-team attack {atk.get('id')} marked BROKEN without executable reproducer_path",
                                file=sys.stderr,
                            )
                            return 2
                except (OSError, json.JSONDecodeError) as exc:
                    print(f"[Q-Loop BLOCK] Invalid redteam_verdict.json: {exc}", file=sys.stderr)
                    return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
