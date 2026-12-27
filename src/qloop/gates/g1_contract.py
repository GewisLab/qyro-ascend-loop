"""G1: AscendSpec contract completeness, Non-Claims, traceability, and registry check."""

from __future__ import annotations

import pathlib
from typing import Any

from ..capabilities import NodeProfile
from ..contract import load_registries
from ..receipt import Receipt, make_receipt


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

    if contract is None:
        return make_receipt(
            gate_id="g1",
            status="FAIL",
            trust_level=trust_level,
            repo_root=repo_root,
            node=node,
            checks=[{"name": "contract_exists", "ok": False}],
            errors=["Missing contract.yaml for G1 validation"],
        )

    required_fields = [
        "schema_version",
        "run_id",
        "title",
        "target_repo",
        "embodiment",
        "workload",
        "invasiveness_tier",
        "device_plan",
        "precision_contract",
        "hardware_requirements",
        "scenarios",
        "non_claims",
        "traceability",
    ]
    missing = [f for f in required_fields if f not in contract or contract[f] is None]
    checks.append({"name": "required_fields", "ok": not missing, "missing": missing})
    if missing:
        errors.append(f"Missing required contract fields: {missing}")

    tier = contract.get("invasiveness_tier")
    tier_ok = isinstance(tier, int) and tier in (0, 1, 2, 3)
    checks.append({"name": "invasiveness_tier_valid", "ok": tier_ok, "tier": tier})
    if not tier_ok:
        errors.append(f"Invalid invasiveness_tier={tier!r}; must be 0, 1, 2, or 3")

    dp = contract.get("device_plan") or {}
    no_fallback = dp.get("forbid_silent_fallback") is True
    checks.append({"name": "forbid_silent_fallback", "ok": no_fallback})
    if not no_fallback:
        errors.append("device_plan.forbid_silent_fallback must be true")

    non_claims = contract.get("non_claims") or []
    nc_ok = isinstance(non_claims, list) and len([x for x in non_claims if str(x).strip()]) >= 1
    checks.append({"name": "non_claims_present", "ok": nc_ok, "count": len(non_claims)})
    if not nc_ok:
        errors.append("contract.non_claims must contain at least one explicit boundary statement")

    scenarios = contract.get("scenarios") or []
    trace = contract.get("traceability") or {}
    sc_ids = []
    for sc in scenarios:
        sid = sc.get("id") if isinstance(sc, dict) else None
        if not sid or not str(sid).startswith("SC-"):
            errors.append(f"Scenario missing SC-xx ID: {sc!r}")
        else:
            sc_ids.append(sid)
    untraced = [sid for sid in sc_ids if not trace.get(sid)]
    tr_ok = bool(sc_ids) and not untraced
    checks.append({"name": "scenario_traceability", "ok": tr_ok, "untraced": untraced})
    if not sc_ids:
        errors.append("At least one numbered SC-xx scenario is required")
    elif untraced:
        errors.append(f"Unmapped scenarios in traceability: {untraced}")

    regs = load_registries()
    emb = contract.get("embodiment")
    wl = contract.get("workload")
    emb_ok = emb in regs["embodiments"] or emb == "multi"
    wl_ok = wl in regs["workloads"]
    checks.append({"name": "registry_match", "ok": emb_ok and wl_ok, "embodiment": emb, "workload": wl})
    if not emb_ok:
        warnings.append(f"Embodiment {emb!r} not in registries/embodiments")
    if not wl_ok:
        warnings.append(f"Workload {wl!r} not in registries/workloads")

    hw = contract.get("hardware_requirements") or {}
    if "310P" not in (hw.get("forbidden_socs") or []):
        warnings.append("hardware_requirements.forbidden_socs does not list 310P")

    if contract.get("upstream_sha") in (None, "", "TBD"):
        warnings.append("upstream_sha is still TBD; pin it before freezing contract")

    status = "PASS" if not errors else "FAIL"
    return make_receipt(
        gate_id="g1",
        status=status,
        trust_level=trust_level,
        repo_root=repo_root,
        node=node,
        checks=checks,
        errors=errors,
        warnings=warnings,
    )
