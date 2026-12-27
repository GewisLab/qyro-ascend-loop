"""Claude Code PreToolUse (Edit|Write) mechanical guard.

Cross-platform pure Python stdlib. Exit 0 = allow, Exit 2 = hard block with message.
Enforces:
1. Never edit readonly official upstream paths.
2. When an active Q-Loop run exists in cwd, block source edits before CONTRACT_FROZEN.
3. Enforce contract allowed_globs.
4. Block vendor imports (torch_npu/triton_ascend/hccl/torchair/acl) inside upstream/ Python files.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys

# Ensure qloop kernel is importable if run directly from repo
_REPO_SRC = pathlib.Path(__file__).resolve().parents[3] / "src"
if str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

from qloop.contract import DEFAULT_READONLY_PATHS, DEFAULT_VENDOR_IMPORT_TOKENS, load_contract
from qloop.gates.common import match_any_glob, norm_rel
from qloop.state_machine import load_state

CODING_ALLOWED_STATES = {
    "CONTRACT_FROZEN",
    "CODING",
    "BUILD_COMPAT_CHECK",
    "VERIFY_PARITY_PERF",
    "WAITING_GPU_ORACLE",
    "WAITING_NPU_VERIFY",
    "REDTEAM_ADVERSARIAL",
}


def _find_active_run(cwd: pathlib.Path) -> pathlib.Path | None:
    runs = cwd / ".qloop" / "runs"
    if not runs.exists():
        return None
    dirs = [d for d in sorted(runs.iterdir()) if d.is_dir() and (d / "state.json").exists()]
    return dirs[-1] if dirs else None


def _rel_to_cwd(cwd: pathlib.Path, target_path: str) -> str:
    p = pathlib.Path(target_path)
    if not p.is_absolute():
        return norm_rel(str(p))
    try:
        return norm_rel(str(p.resolve().relative_to(cwd.resolve())))
    except ValueError:
        return norm_rel(str(p))


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0

    cwd = pathlib.Path(payload.get("cwd") or ".")
    tool_input = payload.get("tool_input") or {}
    file_path = tool_input.get("file_path") or tool_input.get("path") or ""
    if not file_path:
        return 0
    rel = _rel_to_cwd(cwd, file_path)

    # Always allow editing .qloop run metadata itself
    if rel.startswith(".qloop/"):
        return 0

    # Check vendor import leak into upstream/ even without an active run
    new_text = tool_input.get("content") or tool_input.get("new_string") or ""
    if rel.endswith(".py") and match_any_glob(rel, ["upstream/**"]):
        for tok in DEFAULT_VENDOR_IMPORT_TOKENS:
            if re.search(rf"\b(import|from)\s+{re.escape(tok)}\b", new_text):
                print(f"[Q-Loop BLOCK] Forbidden vendor import '{tok}' in Tier-1/upstream file: {rel}", file=sys.stderr)
                return 2

    run_dir = _find_active_run(cwd)
    if run_dir is None:
        # Still protect default readonly paths
        if match_any_glob(rel, DEFAULT_READONLY_PATHS):
            print(f"[Q-Loop BLOCK] Cannot edit read-only official path: {rel}", file=sys.stderr)
            return 2
        return 0

    state = load_state(run_dir)
    contract = load_contract(run_dir)
    ro = contract.get("readonly_paths") or DEFAULT_READONLY_PATHS
    if match_any_glob(rel, ro):
        print(f"[Q-Loop BLOCK] Cannot edit read-only path '{rel}' under run {state['run_id']}", file=sys.stderr)
        return 2

    cur_state = state.get("state", "INIT")
    if cur_state not in CODING_ALLOWED_STATES:
        print(
            f"[Q-Loop BLOCK] Run {state['run_id']} is in state '{cur_state}' (not yet CONTRACT_FROZEN). Freeze contract before editing '{rel}'.",
            file=sys.stderr,
        )
        return 2

    allowed = contract.get("allowed_globs")
    if allowed and not match_any_glob(rel, allowed):
        print(
            f"[Q-Loop BLOCK] File '{rel}' is outside contract allowed_globs: {allowed}",
            file=sys.stderr,
        )
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
