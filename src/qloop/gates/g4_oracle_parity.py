"""G4: Oracle parity gate (GoldenPack cache hit, 6D anti-overfitting, LFS pointer check, parity_commands, backend separation)."""

from __future__ import annotations

import json
import pathlib
import shlex
import subprocess
from typing import Any

from ..capabilities import NodeProfile
from .. import yaml_lite
from ..receipt import Receipt, file_sha256, make_receipt, now_utc8_iso
from .common import is_lfs_pointer_file


def _verify_manifest(repo_root: pathlib.Path, manifest_path: pathlib.Path) -> tuple[bool, list[str], list[dict[str, Any]], dict[str, Any]]:
    errs: list[str] = []
    entries_out: list[dict[str, Any]] = []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, [f"Invalid artifact manifest {manifest_path}: {exc}"], [], {}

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
    return len(errs) == 0, errs, entries_out, manifest


def _check_multi_dim_policy(
    manifest: dict[str, Any],
    contract: dict[str, Any] | None,
) -> tuple[list[str], list[str], dict[str, Any]]:
    errs: list[str] = []
    warns: list[str] = []
    go = (contract or {}).get("golden_oracle") or {}
    forbid_full = bool(go.get("forbid_full_gpu_training", True))
    strict_md = bool(go.get("strict_multi_dim", False))
    req_dims = list(go.get("required_dimensions") or [])
    min_motions = int(go.get("min_cross_motion_count", 3))

    if forbid_full and manifest.get("generated_via") == "full_rl_training":
        errs.append(
            "Golden oracle manifest was generated via full_rl_training (forbidden by contract.golden_oracle.forbid_full_gpu_training; use minimal deterministic capture)."
        )

    dims = list(manifest.get("dimensions") or [])
    motions = list(manifest.get("motions") or [])
    missing_dims = [d for d in req_dims if d not in dims] if dims or strict_md else []
    motion_short = (len(motions) < min_motions) if (motions or strict_md) else False

    if missing_dims:
        msg = f"Golden oracle missing required dimensions (anti-overfitting): {missing_dims}"
        (errs if strict_md else warns).append(msg)
    if motion_short:
        msg = f"Golden oracle has {len(motions)} motion(s), below min_cross_motion_count={min_motions} (single-motion overfitting risk)"
        (errs if strict_md else warns).append(msg)

    info = {
        "dimensions_present": dims,
        "missing_dimensions": missing_dims,
        "motions_count": len(motions),
        "strict_multi_dim": strict_md,
    }
    return errs, warns, info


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
        fb = op.get("fallback") or {}
        if fb.get("silent_fallback") is True:
            errs.append(f"Operator {op.get('id')} permits silent_fallback=true (forbidden)")
    return len(errs) == 0, errs


def _run_parity_commands(
    repo_root: pathlib.Path,
    cmds: list[str],
) -> tuple[bool, list[dict[str, Any]], list[str]]:
    results: list[dict[str, Any]] = []
    errs: list[str] = []
    for cmd in cmds:
        try:
            proc = subprocess.run(
                shlex.split(cmd),
                cwd=str(repo_root),
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
            ok = proc.returncode == 0
            results.append(
                {
                    "command": cmd,
                    "returncode": proc.returncode,
                    "ok": ok,
                    "tail": (proc.stdout + "\n" + proc.stderr).strip()[-600:],
                }
            )
            if not ok:
                errs.append(f"Parity command failed (rc={proc.returncode}): {cmd}")
        except (OSError, subprocess.SubprocessError) as exc:
            results.append({"command": cmd, "ok": False, "error": str(exc)})
            errs.append(f"Failed executing parity command: {cmd} ({exc})")
    return len(errs) == 0, results, errs


def _resolve_manifest_path(repo_root: pathlib.Path, run_dir: pathlib.Path | None, contract: dict[str, Any] | None) -> tuple[pathlib.Path | None, str]:
    manifest_rel = ((contract or {}).get("artifact_policy") or {}).get("manifest_path")
    primary = (repo_root / manifest_rel) if manifest_rel else (run_dir / "artifact_manifest.json" if run_dir else None)
    if primary and primary.exists():
        return primary, "run_manifest"
    # Check frozen GoldenPack cache (avoids redundant GPU oracle runs!)
    go = (contract or {}).get("golden_oracle") or {}
    emb = (contract or {}).get("embodiment")
    sha = (contract or {}).get("upstream_sha")
    pack_dir = go.get("pack_dir") or (f"golden_packs/{emb}/{sha}" if emb and sha and sha != "TBD" else None)
    if pack_dir:
        cached = repo_root / pack_dir / "manifest.json"
        if cached.exists():
            return cached, "golden_pack_cache"
    return None, "none"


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
    parity_cmds: list[str] = list((contract or {}).get("parity_commands") or [])

    # 1. Operator catalog silent_fallback audit
    cat_ok, cat_errs = _check_operator_catalog(repo_root)
    checks.append({"name": "operator_catalog_no_silent_fallback", "ok": cat_ok, "errors": cat_errs})
    errors.extend(cat_errs)

    # 2. Verify run manifest OR frozen GoldenPack cache
    manifest_path, manifest_source = _resolve_manifest_path(repo_root, run_dir, contract)
    has_gpu_manifest = False
    if manifest_path is not None:
        m_ok, m_errs, m_entries, manifest_obj = _verify_manifest(repo_root, manifest_path)
        checks.append(
            {
                "name": "artifact_manifest_sha256",
                "ok": m_ok,
                "source": manifest_source,
                "path": str(manifest_path),
                "entries": m_entries,
            }
        )
        artifacts_out.extend(m_entries)
        errors.extend(m_errs)
        has_gpu_manifest = m_ok
        if manifest_obj:
            md_errs, md_warns, md_info = _check_multi_dim_policy(manifest_obj, contract)
            checks.append({"name": "golden_oracle_multi_dim", "ok": not md_errs, **md_info})
            errors.extend(md_errs)
            warnings.extend(md_warns)
    else:
        checks.append({"name": "artifact_manifest_sha256", "ok": not need_gpu, "source": "none", "note": "manifest and GoldenPack cache not present"})

    # 3. Check optional parity report backend-separation guard
    parity_report = run_dir / "parity_report.json" if run_dir else None
    if parity_report and parity_report.exists():
        try:
            pr = json.loads(parity_report.read_text(encoding="utf-8"))
            if pr.get("overall_pass") is False:
                errors.append("parity_report.json reports overall_pass=false")
            if pr.get("candidate_backend") == "native_mujoco" and pr.get("reference_backend") in ("warp_cuda", "warp_cpu"):
                errors.append("Invalid attribution: comparing native_mujoco directly against Warp backend as NPU error")
            checks.append({"name": "parity_report_check", "ok": not errors, "backend": pr.get("candidate_backend")})
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Malformed parity_report.json: {exc}")

    # 4. Forbidden SoC guard (310P never allowed)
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

    # 5. Execute contract parity_commands when hardware requirements are satisfied locally
    hw_ready_for_cmds = (not need_gpu or has_gpu_manifest or node.can_run_gpu_oracle()) and (
        not need_npu or node.can_run_npu()
    )
    npu_evidence_path = (run_dir / "npu_parity_evidence.json") if run_dir else None
    if parity_cmds and hw_ready_for_cmds:
        p_ok, p_runs, p_errs = _run_parity_commands(repo_root, parity_cmds)
        checks.append({"name": "parity_commands", "ok": p_ok, "runs": p_runs})
        if not p_ok:
            errors.extend(p_errs)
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
        if need_npu and node.can_run_npu() and npu_evidence_path is not None:
            evidence = {
                "status": "PASS",
                "soc": node.npu_soc,
                "family": node.npu_family,
                "timestamp_utc8": now_utc8_iso(),
                "commands": p_runs,
            }
            npu_evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 6. Honest hardware deferral
    if need_gpu and not has_gpu_manifest and not node.can_run_gpu_oracle():
        warnings.append("GPU golden oracle / GoldenPack cache missing and no GPU/AutoDL MCP on this node; deferring to GPU oracle relay.")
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

    has_npu_report = bool(npu_evidence_path and npu_evidence_path.exists())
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

    if need_gpu and not has_gpu_manifest and node.can_run_gpu_oracle():
        warnings.append("GPU oracle available on this node; generate minimal 6D GoldenPack (NO full training).")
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
        warnings.append("NPU detected on this node; add parity_commands or save npu_parity_evidence.json.")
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
