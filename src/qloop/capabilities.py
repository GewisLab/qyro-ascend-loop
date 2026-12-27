"""Cross-platform node capability probe (Windows / macOS / Linux x86_64 / ARM64 Ascend)."""

from __future__ import annotations

import dataclasses
import importlib.util
import os
import platform
import re
import shutil
import subprocess
from typing import Any

FORBIDDEN_NPU_FAMILIES = ("310P", "310B", "310")
CERTIFIED_DEFAULT_SOCS = ("910B",)


@dataclasses.dataclass
class NodeProfile:
    os_name: str
    arch: str
    python_version: str
    cpu_count: int
    has_git: bool
    has_git_lfs: bool
    has_pytest: bool
    has_npu: bool
    npu_soc: str | None
    npu_family: str | None
    npu_allowed: bool
    has_torch_npu: bool
    has_triton_ascend: bool
    has_gpu: bool
    gpu_name: str | None
    has_cuda: bool
    has_autodl_mcp: bool
    has_mujoco: bool
    forge_role: str  # "maintainer_dual_forge" | "contributor_atomgit_only"

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    def can_run_gpu_oracle(self) -> bool:
        return self.has_gpu or self.has_autodl_mcp

    def can_run_npu(self) -> bool:
        return self.has_npu and self.npu_allowed


def _run_cmd(args: list[str], timeout: float = 4.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, (proc.stdout + "\n" + proc.stderr).strip()
    except (OSError, subprocess.SubprocessError):
        return 127, ""


def _classify_npu_family(soc: str | None) -> str | None:
    if not soc:
        return None
    upper = soc.upper()
    if "310P" in upper:
        return "310P"
    if "910C" in upper or "910_95" in upper:
        return "910C"
    if "950" in upper:
        return "950"
    if "910B" in upper or "910_93" in upper or "ASCEND910" in upper:
        return "910B"
    return upper


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _detect_npu() -> tuple[bool, str | None, str | None]:
    env_soc = os.environ.get("QLOOP_NPU_SOC")
    if env_soc:
        fam = _classify_npu_family(env_soc)
        return True, env_soc, fam

    if shutil.which("npu-smi"):
        rc, out = _run_cmd(["npu-smi", "info"])
        if rc == 0 and out:
            m = re.search(r"(Ascend\w+|910B\w*|910C\w*|950\w*|310P\w*)", out, re.IGNORECASE)
            soc = m.group(1) if m else "Ascend-unknown"
            return True, soc, _classify_npu_family(soc)
    return False, None, None


def _detect_gpu() -> tuple[bool, str | None]:
    env_gpu = os.environ.get("QLOOP_GPU_NAME")
    if env_gpu:
        return True, env_gpu
    if shutil.which("nvidia-smi"):
        rc, out = _run_cmd(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"])
        if rc == 0 and out.strip():
            first = out.strip().splitlines()[0].strip()
            return True, first
    return False, None


def _detect_forge_role() -> str:
    explicit = os.environ.get("QLOOP_FORGE_ROLE", "").strip().lower()
    if explicit in ("maintainer", "maintainer_dual_forge"):
        return "maintainer_dual_forge"
    if explicit in ("contributor", "contributor_atomgit_only", "atomgit_only"):
        return "contributor_atomgit_only"
    # Safe default: never assume GitHub write role without explicit opt-in
    # so cloud NPU nodes and external contributors stay AtomGit-only.
    return "contributor_atomgit_only"


def probe_node() -> NodeProfile:
    has_git = shutil.which("git") is not None
    has_git_lfs = False
    if shutil.which("git-lfs"):
        has_git_lfs = True
    elif has_git:
        rc, _ = _run_cmd(["git", "lfs", "version"])
        has_git_lfs = rc == 0

    has_npu, npu_soc, npu_family = _detect_npu()
    npu_allowed = True
    if npu_family and any(npu_family.upper().startswith(f) for f in FORBIDDEN_NPU_FAMILIES):
        npu_allowed = False

    has_gpu, gpu_name = _detect_gpu()
    has_autodl_mcp = os.environ.get("QLOOP_AUTODL_MCP", "").strip() in ("1", "true", "yes")
    has_torch_npu = _has_module("torch_npu")
    has_triton_ascend = _has_module("triton_ascend") or _has_module("triton")
    has_cuda = has_gpu or bool(os.environ.get("CUDA_HOME"))

    return NodeProfile(
        os_name=platform.system(),
        arch=platform.machine(),
        python_version=platform.python_version(),
        cpu_count=os.cpu_count() or 1,
        has_git=has_git,
        has_git_lfs=has_git_lfs,
        has_pytest=_has_module("pytest"),
        has_npu=has_npu,
        npu_soc=npu_soc,
        npu_family=npu_family,
        npu_allowed=npu_allowed,
        has_torch_npu=has_torch_npu,
        has_triton_ascend=has_triton_ascend,
        has_gpu=has_gpu,
        gpu_name=gpu_name,
        has_cuda=has_cuda,
        has_autodl_mcp=has_autodl_mcp,
        has_mujoco=_has_module("mujoco"),
        forge_role=_detect_forge_role(),
    )
