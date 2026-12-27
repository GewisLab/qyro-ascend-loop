from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

from qloop.contract import build_default_contract, save_contract
from qloop.state_machine import init_state, save_state

HOOKS_DIR = pathlib.Path(__file__).resolve().parents[1] / "adapters" / "claude-code" / "hooks"


def _run_hook(script: str, payload: dict, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(HOOKS_DIR / script)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )


def test_pre_edit_hook_blocks_early_edit_and_vendor_leak(tmp_path: pathlib.Path) -> None:
    rdir = tmp_path / ".qloop" / "runs" / "h1"
    rdir.mkdir(parents=True)
    save_contract(rdir, build_default_contract(run_id="h1", title="H1", target_repo="qyro_rl_mjlab", tier=1))
    st = init_state("h1", tmp_path, "H1")
    st["state"] = "SPEC_DRAFT"
    save_state(rdir, st)

    # Blocked before CONTRACT_FROZEN
    p = _run_hook("guard_pre_edit.py", {"cwd": str(tmp_path), "tool_input": {"file_path": "upstream/a.py", "content": "x=1"}})
    assert p.returncode == 2 and "not yet CONTRACT_FROZEN" in p.stderr

    # Blocked vendor import inside upstream/
    st["state"] = "CODING"
    save_state(rdir, st)
    p2 = _run_hook("guard_pre_edit.py", {"cwd": str(tmp_path), "tool_input": {"file_path": "upstream/a.py", "content": "import torch_npu"}})
    assert p2.returncode == 2 and "torch_npu" in p2.stderr

    # Allowed clean edit inside allowed_globs
    p3 = _run_hook("guard_pre_edit.py", {"cwd": str(tmp_path), "tool_input": {"file_path": "upstream/a.py", "content": "def f(): return 1"}})
    assert p3.returncode == 0


def test_pre_bash_hook_blocks_contributor_github_push(tmp_path: pathlib.Path) -> None:
    p = _run_hook(
        "guard_pre_bash.py",
        {"cwd": str(tmp_path), "tool_input": {"command": "gh pr create --repo QyroTech/qyro_rl_mjlab"}},
        env_extra={"QLOOP_FORGE_ROLE": "contributor_atomgit_only"},
    )
    assert p.returncode == 2 and "Non-maintainer" in p.stderr

    # Maintainer without G6 PASS is still blocked on QyroTech PR
    rdir = tmp_path / ".qloop" / "runs" / "h2"
    rdir.mkdir(parents=True)
    save_state(rdir, init_state("h2", tmp_path, "H2"))
    p2 = _run_hook(
        "guard_pre_bash.py",
        {"cwd": str(tmp_path), "tool_input": {"command": "gh pr create --repo QyroTech/qyro_rl_mjlab"}},
        env_extra={"QLOOP_FORGE_ROLE": "maintainer"},
    )
    assert p2.returncode == 2 and "G6=" in p2.stderr


def test_subagent_stop_and_stop_hooks(tmp_path: pathlib.Path) -> None:
    rdir = tmp_path / ".qloop" / "runs" / "h3"
    rdir.mkdir(parents=True)
    st = init_state("h3", tmp_path, "H3")
    st["state"] = "CODING"
    save_state(rdir, st)

    # redteam without verdict -> blocked
    p = _run_hook("guard_subagent_stop.py", {"cwd": str(tmp_path), "subagent_type": "redteam-challenger"})
    assert p.returncode == 2
    assert (tmp_path / ".qloop" / "tmp" / "audit.jsonl").exists()

    # Stop mid-flight -> blocked
    p_stop = _run_hook("guard_stop.py", {"cwd": str(tmp_path)})
    assert p_stop.returncode == 2

    # Stop in WAITING_NPU_VERIFY -> allowed
    st["state"] = "WAITING_NPU_VERIFY"
    save_state(rdir, st)
    assert _run_hook("guard_stop.py", {"cwd": str(tmp_path)}).returncode == 0
