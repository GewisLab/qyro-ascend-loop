"""G6: Delivery arbitration, two-tier trust enforcement, Tier-1 SHA256 check, Non-Claims & secret scan."""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any

from ..capabilities import NodeProfile
from ..receipt import Receipt, file_sha256, load_receipt, make_receipt, verify_receipt

SECRET_PATTERNS = [
    re.compile(r"gho_[A-Za-z0-9]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"sk-[A-Za-z0-9]{24,}"),
    re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]

HIGH_TRUST_LEVELS = {"ci_verified", "maintainer_hw_verified"}


def _scan_secrets(text: str) -> list[str]:
    found = []
    for pat in SECRET_PATTERNS:
        if pat.search(text):
            found.append(pat.pattern)
    return found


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

    if run_dir is None or contract is None:
        return make_receipt(
            gate_id="g6",
            status="FAIL",
            trust_level=trust_level,
            repo_root=repo_root,
            node=node,
            checks=[{"name": "run_context", "ok": False}],
            errors=["G6 requires an initialized Q-Loop run directory and contract.yaml"],
        )

    # 1. Verify receipt chain signatures & statuses
    rec_dir = run_dir / "receipts"
    required = ["g1", "g2", "g3"]
    hw = contract.get("hardware_requirements") or {}
    is_upstream = bool((contract.get("upstream_pr") or {}).get("enabled", False))
    receipt_summary: dict[str, Any] = {}
    for gid in ("g1", "g2", "g3", "g4", "g5"):
        rp = rec_dir / f"{gid}.json"
        if not rp.exists():
            receipt_summary[gid] = "MISSING"
            if gid in required:
                errors.append(f"Required receipt missing: {gid}")
            continue
        data = load_receipt(rp)
        ok, msg = verify_receipt(data)
        receipt_summary[gid] = {"status": data.get("status"), "trust": data.get("trust_level"), "sig_ok": ok}
        if not ok:
            errors.append(f"Receipt {gid} signature invalid: {msg}")
        elif gid in required and data.get("status") != "PASS":
            errors.append(f"Required gate {gid} is {data.get('status')}, not PASS")
        elif is_upstream and data.get("trust_level") == "contributor_hw_reported":
            errors.append(
                f"Official upstream PR blocked: receipt {gid} has unverified trust_level='contributor_hw_reported'"
            )
    checks.append({"name": "receipt_chain", "ok": not errors, "receipts": receipt_summary})

    # 2. Tier-1 byte-identical manifest check
    tier1_manifest = run_dir / "upstream_sha256_manifest.json"
    if is_upstream:
        if not tier1_manifest.exists():
            warnings.append("No upstream_sha256_manifest.json yet; generate before submitting official PR")
        else:
            tm = json.loads(tier1_manifest.read_text(encoding="utf-8"))
            mismatches = []
            for item in tm.get("files", []):
                fp = repo_root / item["path"]
                if not fp.exists() or file_sha256(fp) != item["sha256"]:
                    mismatches.append(item["path"])
            checks.append({"name": "tier1_sha256_manifest", "ok": not mismatches, "mismatches": mismatches})
            if mismatches:
                errors.append(f"Tier-1 SHA256 mismatch vs manifest: {mismatches}")

    # 3. PR draft Non-Claims & secret-leak scan
    draft_rel = (contract.get("upstream_pr") or {}).get("draft_path")
    draft_path = (repo_root / draft_rel) if draft_rel else (run_dir / "pr_draft.md")
    if draft_path.exists():
        text = draft_path.read_text(encoding="utf-8", errors="ignore")
        has_nc = "non-claims" in text.lower() or "不宣称" in text
        if (contract.get("upstream_pr") or {}).get("require_non_claims_section", True) and not has_nc:
            errors.append("PR draft is missing required 'Scope and Non-Claims' section")
        leaks = _scan_secrets(text)
        if leaks:
            errors.append(f"Potential secret detected in PR draft (patterns: {leaks})")
        checks.append({"name": "pr_draft_hygiene", "ok": has_nc and not leaks, "has_non_claims": has_nc, "leaks": len(leaks)})
    elif is_upstream:
        errors.append(f"Upstream PR enabled but draft missing: {draft_path}")
        checks.append({"name": "pr_draft_hygiene", "ok": False, "note": "missing pr_draft.md"})
    else:
        checks.append({"name": "pr_draft_hygiene", "ok": True, "note": "not an upstream PR"})

    # 4. Upstream forge permission boundary
    if is_upstream and node.forge_role != "maintainer_dual_forge":
        warnings.append(
            "Node forge_role is 'contributor_atomgit_only'; hand off READY_FOR_ARBITRATION to maintainer control plane for official GitHub PR."
        )

    # 5. Note if GPU/NPU still deferred
    if (hw.get("requires_gpu_oracle") or hw.get("requires_npu")) and receipt_summary.get("g4") not in ("MISSING",) and isinstance(receipt_summary.get("g4"), dict):
        if receipt_summary["g4"]["status"] != "PASS":
            warnings.append(f"G4 status is {receipt_summary['g4']['status']}; only downstream draft delivery allowed.")

    status = "PASS" if not errors else "FAIL"
    return make_receipt(
        gate_id="g6",
        status=status,
        trust_level=trust_level,
        repo_root=repo_root,
        node=node,
        checks=checks,
        errors=errors,
        warnings=warnings,
    )
