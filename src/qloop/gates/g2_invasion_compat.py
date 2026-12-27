"""G2: Non-invasiveness, AST vendor-import firewall, Git LFS, dep-lock, and stale-name guard."""

from __future__ import annotations

import ast
import pathlib
import re
from typing import Any

from ..capabilities import NodeProfile
from ..contract import DEFAULT_READONLY_PATHS, DEFAULT_VENDOR_IMPORT_TOKENS
from ..receipt import Receipt, make_receipt
from .common import git_changed_files, git_tracked_files, is_lfs_tracked, match_any_glob

JUNK_PATTERNS = [
    "**/__pycache__/**",
    "**/.pytest_cache/**",
    "**/*.tmp",
    "**/*.log.tmp",
]

LARGE_BIN_EXTS = {".npz", ".pt", ".pth", ".onnx", ".om", ".safetensors", ".mp4", ".bin"}


def _scan_vendor_imports_ast(py_path: pathlib.Path, forbidden: tuple[str, ...]) -> list[str]:
    hits: list[str] = []
    try:
        src = py_path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(py_path))
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        return [f"parse_error: {exc}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                segs = alias.name.split(".")
                if any(seg in forbidden for seg in segs):
                    hits.append(f"L{node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            segs = [s for s in mod.split(".") if s]
            if any(seg in forbidden for seg in segs):
                hits.append(f"L{node.lineno}: from {mod} import ...")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            for tok in ("torch_npu", "triton_ascend"):
                if node.value == tok:
                    hits.append(f"L{node.lineno}: string ref {node.value!r}")
    return hits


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

    changed = git_changed_files(repo_root)
    readonly_paths = (contract or {}).get("readonly_paths") or list(DEFAULT_READONLY_PATHS)
    allowed_globs = (contract or {}).get("allowed_globs")
    tier1_paths = (contract or {}).get("tier1_paths") or ["upstream/**"]
    art_policy = (contract or {}).get("artifact_policy") or {}
    threshold_mb = float(art_policy.get("git_lfs_threshold_mb", 2))
    threshold_bytes = int(threshold_mb * 1024 * 1024)

    # 1. Readonly / allowed globs check on changed files
    ro_violations = [f for f in changed if match_any_glob(f, readonly_paths)]
    checks.append({"name": "readonly_paths", "ok": not ro_violations, "violations": ro_violations})
    if ro_violations:
        errors.append(f"Read-only upstream paths modified: {ro_violations}")

    if allowed_globs:
        scope_violations = [f for f in changed if not match_any_glob(f, allowed_globs)]
        checks.append({"name": "allowed_globs", "ok": not scope_violations, "violations": scope_violations})
        if scope_violations:
            errors.append(f"Files modified outside contract allowed_globs: {scope_violations}")
    else:
        checks.append({"name": "allowed_globs", "ok": True, "note": "No contract allowed_globs restriction"})

    # 2. AST vendor-import firewall on Tier-1 / upstream/ Python files (changed + existing)
    forbidden_tokens = tuple(DEFAULT_VENDOR_IMPORT_TOKENS)
    candidate_tier1 = sorted(
        {
            f
            for f in (changed + git_tracked_files(repo_root))
            if f.endswith(".py") and match_any_glob(f, tier1_paths)
        }
    )
    firewall_hits: dict[str, list[str]] = {}
    for rel in candidate_tier1:
        fp = repo_root / rel
        if fp.exists():
            hits = _scan_vendor_imports_ast(fp, forbidden_tokens)
            if hits:
                firewall_hits[rel] = hits
    checks.append(
        {"name": "ast_vendor_firewall", "ok": not firewall_hits, "scanned": len(candidate_tier1), "hits": firewall_hits}
    )
    if firewall_hits:
        errors.append(f"Vendor-specific imports leaked into Tier-1/upstream paths: {firewall_hits}")

    # 3. Git LFS enforcement for large binary artifacts & junk check (changed files only so legacy blobs don't block)
    lfs_violations: list[str] = []
    junk_violations: list[str] = []
    lfs_ok_files: list[str] = []
    for rel in changed:
        if match_any_glob(rel, JUNK_PATTERNS):
            junk_violations.append(rel)
            continue
        fp = repo_root / rel
        if not fp.exists() or fp.is_dir():
            continue
        ext = fp.suffix.lower()
        size = fp.stat().st_size
        if size > threshold_bytes and (ext in LARGE_BIN_EXTS or size > threshold_bytes):
            if is_lfs_tracked(repo_root, rel):
                lfs_ok_files.append(rel)
            else:
                lfs_violations.append(f"{rel} ({size / (1024 * 1024):.2f} MB, not tracked by Git LFS)")
    checks.append(
        {"name": "git_lfs_enforcement", "ok": not lfs_violations, "lfs_tracked": lfs_ok_files, "violations": lfs_violations}
    )
    if lfs_violations:
        errors.append(f"Large files (>{threshold_mb}MB) not tracked by Git LFS: {lfs_violations}")
    checks.append({"name": "junk_files", "ok": not junk_violations, "violations": junk_violations})
    if junk_violations:
        errors.append(f"Temporary/cache junk files in working changes: {junk_violations}")

    # 4. Dependency-lock conflict guard
    dep_warnings: list[str] = []
    for rel in changed:
        if rel.endswith(("requirements.txt", "requirements-native.txt", "pyproject.toml")):
            fp = repo_root / rel
            if fp.exists():
                txt = fp.read_text(encoding="utf-8", errors="ignore")
                if "rsl-rl-lib" in txt and re.search(r"rsl-rl-lib\s*[>=]=?\s*5\.[1-9]", txt):
                    dep_warnings.append(f"{rel}: rsl-rl-lib >=5.1 may conflict with torch_npu pin")
                if "torch-npu" in txt and "mujoco-warp" in txt:
                    dep_warnings.append(f"{rel}: torch-npu and mujoco-warp (cu128) in same env file")
    checks.append({"name": "dependency_lock_guard", "ok": not dep_warnings, "findings": dep_warnings})
    if dep_warnings:
        warnings.extend(dep_warnings)

    # 5. Stale PrimebotTech reference check in changed files
    stale_hits: list[str] = []
    for rel in changed:
        fp = repo_root / rel
        if not fp.exists() or fp.is_dir() or fp.suffix.lower() in LARGE_BIN_EXTS:
            continue
        if rel.startswith(".qloop/"):
            continue
        try:
            txt = fp.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "PrimebotTech" in txt:
            stale_hits.append(rel)
    checks.append({"name": "stale_primebottech_guard", "ok": not stale_hits, "files": stale_hits})
    if stale_hits:
        errors.append(f"Stale 'PrimebotTech' reference found in changed files (use QyroTech/*): {stale_hits}")

    status = "PASS" if not errors else "FAIL"
    return make_receipt(
        gate_id="g2",
        status=status,
        trust_level=trust_level,
        repo_root=repo_root,
        node=node,
        checks=checks,
        errors=errors,
        warnings=warnings,
    )
