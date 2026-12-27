"""Mechanical gate registry and runner (shared by local CLI, Hooks, and AtomGit CI)."""

from __future__ import annotations

import pathlib
from typing import Any, Callable

from ..capabilities import NodeProfile
from ..contract import load_contract
from ..receipt import Receipt, save_receipt
from . import (
    g1_contract,
    g2_invasion_compat,
    g3_static_build,
    g4_oracle_parity,
    g5_perf_attribution,
    g6_upstream_delivery,
)

GateFn = Callable[[pathlib.Path, pathlib.Path | None, dict[str, Any] | None, NodeProfile, str], Receipt]

GATES: dict[str, GateFn] = {
    "g1": g1_contract.run,
    "g2": g2_invasion_compat.run,
    "g3": g3_static_build.run,
    "g4": g4_oracle_parity.run,
    "g5": g5_perf_attribution.run,
    "g6": g6_upstream_delivery.run,
}


def run_gate(
    gate_id: str,
    *,
    repo_root: pathlib.Path,
    run_dir: pathlib.Path | None,
    node: NodeProfile,
    trust_level: str = "local_self_reported",
    save: bool = False,
) -> Receipt:
    if gate_id not in GATES:
        raise ValueError(f"Unknown gate: {gate_id}")
    contract = load_contract(run_dir) if run_dir and (run_dir / "contract.yaml").exists() else None
    rec = GATES[gate_id](repo_root, run_dir, contract, node, trust_level)
    if save and run_dir:
        save_receipt(run_dir, rec)
    return rec


def run_gates(
    gate_ids: list[str],
    *,
    repo_root: pathlib.Path,
    run_dir: pathlib.Path | None,
    node: NodeProfile,
    trust_level: str = "local_self_reported",
    save: bool = True,
) -> list[Receipt]:
    return [
        run_gate(gid, repo_root=repo_root, run_dir=run_dir, node=node, trust_level=trust_level, save=save)
        for gid in gate_ids
    ]
