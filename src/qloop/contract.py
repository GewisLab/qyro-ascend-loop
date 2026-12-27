"""AscendSpec contract schema, generator, loader, and registry resolution."""

from __future__ import annotations

import datetime as _dt
import pathlib
import re
from typing import Any

from . import yaml_lite

CONTRACT_SCHEMA_VERSION = "qloop-ascend-spec-v1"
UTC8 = _dt.timezone(_dt.timedelta(hours=8))

DEFAULT_READONLY_PATHS = [
    "upstream_ref/**",
    "third_party/**",
    "assets/official/**",
]

DEFAULT_VENDOR_IMPORT_TOKENS = [
    "torch_npu",
    "triton_ascend",
    "hccl",
    "torchair",
    "acl",
]


def get_package_root() -> pathlib.Path:
    # src/qloop/contract.py -> repo root is parents[2]
    return pathlib.Path(__file__).resolve().parents[2]


def load_registries(root: pathlib.Path | None = None) -> dict[str, Any]:
    pkg = root or get_package_root()
    reg_dir = pkg / "registries"
    repos = yaml_lite.load_file(reg_dir / "repos_registry.yaml") if (reg_dir / "repos_registry.yaml").exists() else {}
    embodiments: dict[str, Any] = {}
    emb_dir = reg_dir / "embodiments"
    if emb_dir.exists():
        for f in sorted(emb_dir.glob("*.yaml")):
            embodiments[f.stem] = yaml_lite.load_file(f)
    workloads: dict[str, Any] = {}
    wl_dir = reg_dir / "workloads"
    if wl_dir.exists():
        for f in sorted(wl_dir.glob("*.yaml")):
            workloads[f.stem] = yaml_lite.load_file(f)
    return {"repos": repos, "embodiments": embodiments, "workloads": workloads}


def make_run_id(embodiment: str, workload: str, slug: str = "task") -> str:
    ts = _dt.datetime.now(UTC8).strftime("%Y%m%d-%H%M%S")
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", slug.strip().lower()).strip("-")[:28] or "task"
    return f"QLOOP-{ts}-{embodiment}-{workload}-{clean}"


def build_default_contract(
    *,
    run_id: str,
    title: str,
    target_repo: str,
    embodiment: str = "q1",
    workload: str = "rl_tracking",
    tier: int = 2,
    upstream_sha: str = "TBD",
    allowed_globs: list[str] | None = None,
    requires_gpu_oracle: bool | None = None,
    requires_npu: bool | None = None,
) -> dict[str, Any]:
    regs = load_registries()
    wl = regs["workloads"].get(workload, {})
    if requires_gpu_oracle is None:
        requires_gpu_oracle = bool(wl.get("requires_gpu_oracle", tier in (2, 3)))
    if requires_npu is None:
        requires_npu = bool(wl.get("requires_npu", tier == 2))

    if allowed_globs is None:
        if tier == 0:
            allowed_globs = ["ascend/**", "benchmark/**", "tests/**", "docs/**", ".qloop/**"]
        elif tier == 1:
            allowed_globs = ["upstream/**", "tests/**", "benchmark/**", "docs/**", ".qloop/**"]
        elif tier == 2:
            allowed_globs = [
                "ascend/kernels/**",
                "ascend/physics/**",
                "ascend/src/**",
                "ascend/tests/**",
                "benchmark/**",
                "reports/**",
                "docs/**",
                ".qloop/**",
            ]
        else:
            allowed_globs = ["patches/**", "benchmark/**", "reports/**", "docs/**", ".qloop/**"]

    tol = wl.get("default_tolerances", {"atol": 1e-5, "rtol": 1e-2})
    non_reset_steps = wl.get("non_reset_steps", [20, 100, 500])

    return {
        "schema_version": CONTRACT_SCHEMA_VERSION,
        "run_id": run_id,
        "title": title,
        "target_repo": target_repo,
        "embodiment": embodiment,
        "workload": workload,
        "upstream_sha": upstream_sha,
        "invasiveness_tier": int(tier),
        "stage_meta": {
            "stage_id": "S1",
            "parent_run_id": None,
            "next_stage_hint": "",
        },
        "golden_oracle": {
            "cache_key": f"{embodiment}:{upstream_sha}",
            "pack_dir": f"golden_packs/{embodiment}/{upstream_sha}",
            "forbid_full_gpu_training": True,
            "strict_multi_dim": False,
            "required_dimensions": [
                "D1_op_isolated",
                "D2_short_update",
                "D3_physics_multi_regime",
                "D4_cross_motion_ood",
                "D5_export_and_sim2sim",
                "D6_invariants_and_faults",
            ],
            "min_cross_motion_count": 3,
        },
        "allowed_globs": allowed_globs,
        "readonly_paths": list(DEFAULT_READONLY_PATHS),
        "tier1_paths": ["upstream/**"] if tier == 1 else ["upstream/**"],
        "device_plan": {
            "policy_device": "npu:0" if requires_npu else "cpu",
            "sim_device": "cpu",
            "post_devices": ["npu:0"] if requires_npu else [],
            "forbid_silent_fallback": True,
        },
        "precision_contract": {
            "atol": tol.get("atol", 1e-5),
            "rtol": tol.get("rtol", 1e-2),
            "non_reset_steps": non_reset_steps,
            "separate_backends": ["warp_cuda", "warp_cpu", "native_mujoco"],
        },
        "hardware_requirements": {
            "requires_gpu_oracle": bool(requires_gpu_oracle),
            "requires_npu": bool(requires_npu),
            "certified_socs": ["910B"],
            "forbidden_socs": ["310P"],
        },
        "scenarios": [
            {
                "id": "SC-01",
                "description": "Happy-path functional and numerical parity against reference",
                "required": True,
            },
            {
                "id": "SC-02",
                "description": "Invalid input / non-contiguous / empty batch explicit failure",
                "required": True,
            },
            {
                "id": "SC-03",
                "description": "No silent CPU fallback when explicit NPU/CUDA device fails",
                "required": True,
            },
        ],
        "failure_modes": [
            "FM-01: Silent fallback to CPU when explicit accelerator fails",
            "FM-02: Conflating Warp CPU vs native MuJoCo differences with NPU error",
            "FM-03: Hidden host-device synchronization in hot path",
        ],
        "non_claims": [
            "Does not claim full NPU contact/constraint physics unless explicitly verified by G4.",
            "Does not claim unverified SoC certification (910C/950 remain uncertified until tested).",
            "Does not claim end-to-end training speedup from kernel micro-benchmarks alone.",
        ],
        "traceability": {
            "SC-01": ["pytest:parity"],
            "SC-02": ["pytest:invalid_inputs"],
            "SC-03": ["pytest:no_silent_fallback"],
        },
        "cpu_test_commands": [],
        "parity_commands": [],
        "artifact_policy": {
            "git_lfs_threshold_mb": 2,
            "require_lfs_for_large_binaries": True,
            "manifest_path": f".qloop/runs/{run_id}/artifact_manifest.json",
        },
        "upstream_pr": {
            "enabled": tier == 1,
            "issue_ref": None,
            "draft_path": f".qloop/runs/{run_id}/pr_draft.md",
            "require_non_claims_section": True,
        },
    }


def load_contract(run_dir: pathlib.Path) -> dict[str, Any]:
    path = run_dir / "contract.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Missing contract: {path}")
    return yaml_lite.load_file(path)


def save_contract(run_dir: pathlib.Path, contract: dict[str, Any]) -> pathlib.Path:
    path = run_dir / "contract.yaml"
    yaml_lite.dump_file(path, contract)
    return path
