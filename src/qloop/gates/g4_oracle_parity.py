"""G4: Oracle parity gate (honest hardware deferral, LFS pointer check, SHA256, backend separation)."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from ..capabilities import NodeProfile
from .. import yaml_lite
from ..receipt import Receipt, file_sha256, make_receipt
from .common import is_lfs_pointer_file


def _verify_manifest(repo_root: pathlib.Path, manifest_path: pathlib.Path) -> tuple[bool, list[str], list[dict[str, Any]]]:
    errs: list[str] = []
    entries_out: list[dict[str, Any]] = []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, [f"Invalid artifact manifest {manifest_path}: {exc}"], []

    for item in manifest.get("artifacts", []):
        rel = item.get("path", "")
        expected_sha = item.get("sha256")
        fp = repo_root / rel
        if not fp.exists():
            errs.append(f"Missing artifact: {rel}")
            entries_out.append({"path": rel, "ok": False, "reason": "missing"})
            continue
        if is_lfs_pointer_file(fp):
            errs.append(f"Artifact is an un-pulled Git LFS pointer (run 'git lfs pull'): {rel}")
            entries_out.append({"path": rel, "ok": False, "reason": "lfs_pointer_unpulled"})
            continue
        actual = file_sha256(fp)
        if expected_sha and actual != expected_sha:
            errs.append(f"SHA256 mismatch for {rel}: expected {expected_sha}, got {actual}")
            entries_out.append({"path": rel, "ok": False, "reason": "sha256_mismatch"})
        else:
            entries_out.append({"path": rel, "ok": True, "sha256": actual})
    return len(errs) == 0, errs, entries_out


def _check_operator_catalog(repo_root: pathlib.Path) -> tuple[bool, list[str]]:
    cat = repo_root / "ascend" / "physics" / "PHYSICS_OPERATOR_CATALOG.yaml"
    if not cat.exists():
        return True, []
    errs: list[str] = []
    try:
        data = yaml_lite.load_file(cat)
    except Exception as exc:
        return False, [f"Failed parsing PHYSICS_OPERATOR_CATALOG.yaml: {exc}"]
    for op in data.get("operators", []) or []:
        fb = (op.get("fallback") or {})
        if fb.get("silent_fallback") is True:
            errs.append(f"Operator {op.get('id')} permits silent_fallback=true (forbidden)")
    return len(errs) == 0, errs


def run(
    repo_root: pathlib.Path,
    run_dir: pathlib.Path | None,
    contract: dict[str, Any] | None,
    node: NodeProfile,
    trust_level: str,
) -> Receipt:
    checks: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []
    artifacts_out: list[dict[str, Any]] = []

    hw = (contract or {}).get("hardware_requirements") or {}
    need_gpu = bool(hw.get("requires_gpu_oracle", False))
    need_npu = bool(hw.get("requires_npu", False))

    # 1. Operator catalog silent_fallback audit
    cat_ok, cat_errs = _check_operator_catalog(repo_root)
    checks.append({"name": "operator_catalog_no_silent_fallback", "ok": cat_ok, "errors": cat_errs})
    errors.extend(cat_errs)

    # 2. Verify artifact manifest & LFS pointers if present
    manifest_rel = ((contract or {}).get("artifact_policy") or {}).get("manifest_path")
    manifest_path = (repo_root / manifest_rel) if manifest_rel else (run_dir / "artifact_manifest.json" if run_dir else None)
    has_gpu_manifest = False
    if manifest_path and manifest_path.exists():
        m_ok, m_errs, m_entries = _verify_manifest(repo_root, manifest_path)
        checks.append({"name": "artifact_manifest_sha256", "ok": m_ok, "entries": m_entries})
        artifacts_out.extend(m_entries)
        errors.extend(m_errs)
        has_gpu_manifest = m_ok
    else:
        checks.append({"name": "artifact_manifest_sha256", "ok": not need_gpu, "note": "manifest not present"})

    # 3. Check optional parity report backend-separation guard
    parity_report = run_dir / "parity_report.json" if run_dir else None
    if parity_report and parity_report.exists():
        try:
            pr = json.loads(parity_report.read_text(encoding="utf-8"))
            if pr.get("overall_pass") is False:
                errors.append("parity_report.json reports overall_pass=false")
            # Reject conflating warp_cpu vs native_mujoco as NPU error
            if pr.get("candidate_backend") == "native_mujoco" and pr.get("reference_backend") in ("warp_cuda", "warp_cpu"):
                errors.append("Invalid attribution: comparing native_mujoco directly against Warp backend as NPU error")
            checks.append({"name": "parity_report_check", "ok": not errors, "backend": pr.get("candidate_backend")})
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Malformed parity_report.json: {exc}")

    # 4. Forbidden SoC guard (310P never allowed for training/parity certification)
    if node.has_npu and not node.npu_allowed:
        errors.append(f"Forbidden NPU SoC detected: {node.npu_soc} ({node.npu_family})")
        return make_receipt(
            gate_id="g4",
            status="FAIL",
            trust_level=trust_level,
            repo_root=repo_root,
            node=node,
            checks=checks,
            errors=errors,
            warnings=warnings,
            artifacts=artifacts_out,
        )

    if errors:
        return make_receipt(
            gate_id="g4",
            status="FAIL",
            trust_level=trust_level,
            repo_root=repo_root,
            node=node,
            checks=checks,
            errors=errors,
            warnings=warnings,
            artifacts=artifacts_out,
        )

    # 5. Honest hardware deferral (never fake PASS without GPU oracle / NPU execution)
    if need_gpu and not has_gpu_manifest and not node.can_run_gpu_oracle():
        warnings.append("GPU golden oracle manifest missing and no GPU/AutoDL MCP on this node; deferring to GPU oracle relay.")
        return make_receipt(
            gate_id="g4",
            status="DEFERRED_NEED_GPU",
            trust_level=trust_level,
            repo_root=repo_root,
            node=node,
            checks=checks,
            errors=[],
            warnings=warnings,
            artifacts=artifacts_out,
        )

    has_npu_report = bool(run_dir and (run_dir / "npu_parity_evidence.json").exists())
    if need_npu and not node.can_run_npu() and not has_npu_report:
        warnings.append("No Ascend NPU on this node and no npu_parity_evidence.json present; deferring to Cloud NPU relay.")
        return make_receipt(
            gate_id="g4",
            status="DEFERRED_NEED_NPU",
            trust_level=trust_level,
            repo_root=repo_root,
            node=node,
            checks=checks,
            errors=[],
            warnings=warnings,
            artifacts=artifacts_out,
        )

    if (need_gpu and not has_gpu_manifest) and node.can_run_gpu_oracle():
        warnings.append("GPU oracle available on this node but artifact_manifest.json not generated yet.")
        return make_receipt(
            gate_id="g4",
            status="DEFERRED_NEED_GPU",
            trust_level=trust_level,
            repo_root=repo_root,
            node=node,
            checks=checks,
            errors=[],
            warnings=warnings,
            artifacts=artifacts_out,
        )

    if need_npu and node.can_run_npu() and not has_npu_report:
        warnings.append("NPU detected on this node; run accuracy_suite / replay script and save npu_parity_evidence.json.")
        return make_receipt(
            gate_id="g4",
            status="DEFERRED_NEED_NPU",
            trust_level=trust_level,
            repo_root=repo_root,
            node=node,
            checks=checks,
            errors=[],
            warnings=warnings,
            artifacts=artifacts_out,
        )

    return make_receipt(
        gate_id="g4",
        status="PASS",
        trust_level=trust_level,
        repo_root=repo_root,
        node=node,
        checks=checks,
        errors=[],
        warnings=warnings,
        artifacts=artifacts_out,
    )
