from __future__ import annotations

import pathlib

import pytest

from qloop.capabilities import NodeProfile
from qloop.contract import build_default_contract, save_contract
from qloop.receipt import make_receipt, save_receipt
from qloop.state_machine import (
    compute_relay_action,
    init_state,
    load_state,
    rollback,
    save_state,
    transition,
    write_relay_ticket,
)


def _node(
    *,
    has_npu: bool = False,
    npu_soc: str | None = None,
    has_gpu: bool = False,
    has_autodl: bool = False,
    forge_role: str = "contributor_atomgit_only",
) -> NodeProfile:
    return NodeProfile(
        os_name="Darwin",
        arch="arm64",
        python_version="3.12.0",
        cpu_count=8,
        has_git=True,
        has_git_lfs=True,
        has_pytest=True,
        has_npu=has_npu,
        npu_soc=npu_soc,
        npu_family="910B" if has_npu else None,
        npu_allowed=True,
        has_torch_npu=has_npu,
        has_triton_ascend=has_npu,
        has_gpu=has_gpu,
        gpu_name="RTX 4090" if has_gpu else None,
        has_cuda=has_gpu,
        has_autodl_mcp=has_autodl,
        has_mujoco=False,
        forge_role=forge_role,
    )


def _pass_gate(repo: pathlib.Path, rdir: pathlib.Path, gid: str, node: NodeProfile) -> None:
    rec = make_receipt(
        gate_id=gid,
        status="PASS",
        trust_level="ci_verified",
        repo_root=repo,
        node=node,
        checks=[{"name": "ok", "ok": True}],
    )
    save_receipt(rdir, rec)


def test_happy_path_and_gate_enforcement(tmp_path: pathlib.Path) -> None:
    rdir = tmp_path / ".qloop" / "runs" / "r1"
    rdir.mkdir(parents=True)
    contract = build_default_contract(
        run_id="r1", title="Test Q1", target_repo="qyro_rl_mjlab", tier=2
    )
    save_contract(rdir, contract)
    save_state(rdir, init_state("r1", tmp_path, "Test Q1"))

    transition(rdir, tmp_path, "SPEC_DRAFT", "draft")
    transition(rdir, tmp_path, "SPEC_ADVERSARIAL", "check")

    # Cannot freeze contract without G1 PASS
    with pytest.raises(RuntimeError, match="g1=MISSING"):
        transition(rdir, tmp_path, "CONTRACT_FROZEN", "freeze")

    n = _node()
    _pass_gate(tmp_path, rdir, "g1", n)
    transition(rdir, tmp_path, "CONTRACT_FROZEN", "freeze")
    transition(rdir, tmp_path, "CODING", "code")
    transition(rdir, tmp_path, "BUILD_COMPAT_CHECK", "build")

    # Cannot enter VERIFY_PARITY_PERF without g2/g3
    with pytest.raises(RuntimeError, match="g2=MISSING"):
        transition(rdir, tmp_path, "VERIFY_PARITY_PERF", "verify")

    _pass_gate(tmp_path, rdir, "g2", n)
    _pass_gate(tmp_path, rdir, "g3", n)
    transition(rdir, tmp_path, "VERIFY_PARITY_PERF", "verify")
    transition(rdir, tmp_path, "REDTEAM_ADVERSARIAL", "redteam")
    transition(rdir, tmp_path, "READY_FOR_ARBITRATION", "ready")
    transition(rdir, tmp_path, "DELIVERY_ARBITRATION", "arb")

    _pass_gate(tmp_path, rdir, "g4", n)
    _pass_gate(tmp_path, rdir, "g5", n)
    _pass_gate(tmp_path, rdir, "g6", n)
    transition(rdir, tmp_path, "DELIVERED_FULL", "done")
    assert load_state(rdir)["state"] == "DELIVERED_FULL"


def test_typed_rollback_and_invalid_edge(tmp_path: pathlib.Path) -> None:
    rdir = tmp_path / ".qloop" / "runs" / "r2"
    rdir.mkdir(parents=True)
    save_state(rdir, init_state("r2", tmp_path, "Rollback test"))
    with pytest.raises(ValueError, match="Disallowed transition"):
        transition(rdir, tmp_path, "DELIVERED_FULL", "illegal jump")

    transition(rdir, tmp_path, "SPEC_DRAFT", "d")
    st = rollback(
        rdir,
        tmp_path,
        "REDTEAM_REPRODUCED",
        "Silent fallback triggered",
        evidence_path="adversarial/test_a1.py",
    )
    assert st["state"] == "CODING"
    assert st["rollback_count"] == 1
    assert st["history"][-1]["evidence_path"] == "adversarial/test_a1.py"


def test_federated_relay_routing(tmp_path: pathlib.Path) -> None:
    rdir = tmp_path / ".qloop" / "runs" / "r3"
    rdir.mkdir(parents=True)
    contract = build_default_contract(
        run_id="r3", title="Relay", target_repo="qyro_rl_mjlab", tier=2
    )
    save_contract(rdir, contract)
    st = init_state("r3", tmp_path, "Relay")
    st["state"] = "WAITING_GPU_ORACLE"
    save_state(rdir, st)

    # Pure CPU contributor -> handoff to GPU oracle
    rel_cpu = compute_relay_action(st, contract, _node(), rdir)
    assert rel_cpu["action"] == "HANDOFF_GPU_ORACLE"

    # Mac Mini with AutoDL MCP -> runs GPU oracle
    rel_mac = compute_relay_action(
        st, contract, _node(has_autodl=True, forge_role="maintainer_dual_forge"), rdir
    )
    assert rel_mac["action"] == "RUN_GPU_ORACLE"

    # Waiting for NPU -> Cloud 910B executes, CPU hands off
    st["state"] = "WAITING_NPU_VERIFY"
    rel_npu = compute_relay_action(st, contract, _node(has_npu=True, npu_soc="Ascend910_9382"), rdir)
    assert rel_npu["action"] == "RUN_NPU_VERIFY_AND_REDTEAM"
    ticket = write_relay_ticket(rdir, st, contract, rel_npu)
    assert ticket.exists() and "RUN_NPU_VERIFY_AND_REDTEAM" in ticket.read_text(encoding="utf-8")

    # Ready for arbitration -> contributor hands off, maintainer arbitrates
    st["state"] = "READY_FOR_ARBITRATION"
    assert compute_relay_action(st, contract, _node(), rdir)["action"] == "HANDOFF_MAINTAINER"
    assert (
        compute_relay_action(st, contract, _node(forge_role="maintainer_dual_forge"), rdir)["action"]
        == "ARBITRATE_AND_PUBLISH"
    )
