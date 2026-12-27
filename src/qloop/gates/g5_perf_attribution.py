"""G5: Performance attribution decomposition, hidden host-sync AST scanner, and SoC certification guard."""

from __future__ import annotations

import ast
import json
import pathlib
from typing import Any

from ..capabilities import CERTIFIED_DEFAULT_SOCS, FORBIDDEN_NPU_FAMILIES, NodeProfile
from ..receipt import Receipt, make_receipt
from .common import git_changed_files

HOT_PATH_FUNC_NAMES = {
    "step",
    "compute",
    "forward",
    "append",
    "__getitem__",
    "write_data_to_sim",
    "postprocess",
    "rollout",
}

REQUIRED_PERF_FIELDS = (
    "pure_kernel_ms",
    "api_launch_ms",
    "transfer_ms",
    "e2e_metric",
    "soc",
    "certification_status",
)


def _scan_hidden_syncs(py_path: pathlib.Path) -> list[str]:
    try:
        src = py_path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(py_path))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    lines = src.splitlines()
    hits: list[str] = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name not in HOT_PATH_FUNC_NAMES:
            continue
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Call):
                continue
            call_name = None
            if isinstance(sub.func, ast.Attribute):
                attr = sub.func.attr
                if attr in ("item", "cpu", "numpy"):
                    call_name = f".{attr}()"
                elif attr in ("any", "all") and isinstance(sub.func.value, ast.Name) and sub.func.value.id == "torch":
                    call_name = f"torch.{attr}()"
            if not call_name:
                continue
            lineno = getattr(sub, "lineno", 0)
            line_text = lines[lineno - 1] if 0 < lineno <= len(lines) else ""
            if "qloop: allow-sync" in line_text:
                continue
            hits.append(f"{node.name} L{lineno}: {call_name}")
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

    changed_py = [f for f in git_changed_files(repo_root) if f.endswith(".py") and (repo_root / f).exists()]
    sync_hits: dict[str, list[str]] = {}
    for rel in changed_py:
        # Skip tests and benchmark scripts
        if "/tests/" in f"/{rel}" or rel.startswith("tests/") or rel.startswith("benchmark/"):
            continue
        h = _scan_hidden_syncs(repo_root / rel)
        if h:
            sync_hits[rel] = h
    checks.append({"name": "hotpath_host_sync_scan", "ok": not sync_hits, "hits": sync_hits})
    if sync_hits:
        errors.append(
            f"Potential hidden host-device syncs in hot paths (add '# qloop: allow-sync(<reason>)' if explicit boundary): {sync_hits}"
        )

    perf_path = run_dir / "perf_report.json" if run_dir else None
    if perf_path and perf_path.exists():
        try:
            perf = json.loads(perf_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid perf_report.json: {exc}")
            perf = {}
        missing = [k for k in REQUIRED_PERF_FIELDS if k not in perf]
        checks.append({"name": "perf_decomposition_schema", "ok": not missing, "missing": missing})
        if missing:
            errors.append(f"perf_report.json missing decomposed attribution fields: {missing}")

        soc = str(perf.get("soc", "")).upper()
        cert = str(perf.get("certification_status", "")).lower()
        certified_socs = tuple(
            s.upper() for s in ((contract or {}).get("hardware_requirements") or {}).get("certified_socs", CERTIFIED_DEFAULT_SOCS)
        )
        if any(f in soc for f in FORBIDDEN_NPU_FAMILIES):
            errors.append(f"Forbidden SoC in perf_report.json: {soc}")
        elif soc and not any(c in soc for c in certified_socs) and cert != "uncertified":
            errors.append(f"Untested SoC {soc} must declare certification_status='uncertified' (got {cert!r})")
        checks.append({"name": "soc_certification_guard", "ok": not errors, "soc": soc, "certification_status": cert})
    else:
        checks.append({"name": "perf_decomposition_schema", "ok": True, "note": "No perf_report.json submitted yet"})
        warnings.append("perf_report.json not found; attribution check skipped until perf report is written")

    status = "PASS" if not errors else "FAIL"
    return make_receipt(
        gate_id="g5",
        status=status,
        trust_level=trust_level,
        repo_root=repo_root,
        node=node,
        checks=checks,
        errors=errors,
        warnings=warnings,
    )
