"""Cross-platform CLI for Q-Loop (qyro-ascend-loop)."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import Any

from .capabilities import probe_node
from .contract import build_default_contract, load_contract, make_run_id, save_contract
from .gates import run_gate, run_gates
from .receipt import file_sha256, load_receipt, save_receipt, verify_receipt
from .reporting import generate_stage_report, generate_sync_notice
from .state_machine import (
    compute_relay_action,
    init_state,
    load_state,
    rollback,
    save_state,
    transition,
    write_relay_ticket,
)


def _run_dir(repo: pathlib.Path, run_id: str) -> pathlib.Path:
    return repo / ".qloop" / "runs" / run_id


def _latest_run_id(repo: pathlib.Path) -> str | None:
    runs = repo / ".qloop" / "runs"
    if not runs.exists():
        return None
    dirs = [d for d in sorted(runs.iterdir()) if d.is_dir() and (d / "state.json").exists()]
    return dirs[-1].name if dirs else None


def _cmd_profile(args: argparse.Namespace) -> int:
    profile = probe_node()
    print(json.dumps(profile.to_dict(), ensure_ascii=False, indent=2))
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    run_id = args.run_id or make_run_id(args.embodiment, args.workload, args.title)
    rdir = _run_dir(repo, run_id)
    if rdir.exists() and not args.force:
        print(f"Error: run directory already exists: {rdir}", file=sys.stderr)
        return 1
    rdir.mkdir(parents=True, exist_ok=True)
    contract = build_default_contract(
        run_id=run_id,
        title=args.title,
        target_repo=args.target_repo,
        embodiment=args.embodiment,
        workload=args.workload,
        tier=args.tier,
        upstream_sha=args.upstream_sha,
    )
    if args.parent_run:
        contract.setdefault("stage_meta", {})["parent_run_id"] = args.parent_run
    if args.stage_id:
        contract.setdefault("stage_meta", {})["stage_id"] = args.stage_id
    save_contract(rdir, contract)
    state = init_state(run_id, repo, args.title)
    save_state(rdir, state)
    transition(rdir, repo, "SPEC_DRAFT", "Created initial AscendSpec contract", enforce_gates=False)
    print(json.dumps({"run_id": run_id, "run_dir": str(rdir), "state": "SPEC_DRAFT"}, ensure_ascii=False, indent=2))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    run_id = args.run_id or _latest_run_id(repo)
    if not run_id:
        print(json.dumps({"runs": [], "message": "No .qloop/runs found"}, ensure_ascii=False, indent=2))
        return 0
    rdir = _run_dir(repo, run_id)
    state = load_state(rdir)
    receipts: dict[str, Any] = {}
    rec_dir = rdir / "receipts"
    if rec_dir.exists():
        for p in sorted(rec_dir.glob("*.json")):
            d = load_receipt(p)
            ok, msg = verify_receipt(d)
            receipts[p.stem] = {"status": d.get("status"), "trust_level": d.get("trust_level"), "sig_valid": ok, "sig_msg": msg}
    print(json.dumps({"run_id": run_id, "state": state["state"], "rollback_count": state.get("rollback_count", 0), "blocked_reason": state.get("blocked_reason"), "receipts": receipts}, ensure_ascii=False, indent=2))
    return 0


def _cmd_gate(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    run_id = args.run_id or _latest_run_id(repo)
    rdir = _run_dir(repo, run_id) if run_id else None
    node = probe_node()
    trust_level = args.trust_level or ("maintainer_hw_verified" if node.forge_role == "maintainer_dual_forge" and (node.has_gpu or node.has_npu) else "local_self_reported")

    if args.all:
        gate_ids = ["g1", "g2", "g3", "g4", "g5", "g6"]
    elif args.gate:
        gate_ids = args.gate
    else:
        gate_ids = ["g2"]

    if rdir and rdir.exists():
        results = run_gates(
            gate_ids,
            repo_root=repo,
            run_dir=rdir,
            node=node,
            trust_level=trust_level,
            save=True,
        )
    else:
        results = []
        for gid in gate_ids:
            results.append(run_gate(gid, repo_root=repo, run_dir=None, node=node, trust_level=trust_level))

    summary = [
        {"gate_id": r.gate_id, "status": r.status, "trust_level": r.trust_level, "errors": r.errors, "warnings": r.warnings}
        for r in results
    ]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    # FAIL fails exit code; DEFERRED_NEED_* returns 0 so relay scripts can inspect cleanly unless --strict
    if any(r.status == "FAIL" for r in results):
        return 1
    if args.strict and any(r.status.startswith("DEFERRED_") for r in results):
        return 2
    return 0


def _cmd_transition(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    run_id = args.run_id or _latest_run_id(repo)
    if not run_id:
        print("Error: no active run found", file=sys.stderr)
        return 1
    rdir = _run_dir(repo, run_id)
    state = transition(rdir, repo, args.to, args.reason, enforce_gates=not args.no_enforce)
    print(json.dumps({"run_id": run_id, "state": state["state"]}, ensure_ascii=False, indent=2))
    return 0


def _cmd_rollback(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    run_id = args.run_id or _latest_run_id(repo)
    if not run_id:
        print("Error: no active run found", file=sys.stderr)
        return 1
    rdir = _run_dir(repo, run_id)
    state = rollback(
        rdir,
        repo,
        args.failure_class,
        args.reason,
        evidence_path=args.evidence,
        target_override=args.to,
    )
    print(json.dumps({"run_id": run_id, "state": state["state"], "rollback_count": state["rollback_count"]}, ensure_ascii=False, indent=2))
    return 0


def _cmd_relay(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    run_id = args.run_id or _latest_run_id(repo)
    if not run_id:
        print("Error: no active run found", file=sys.stderr)
        return 1
    rdir = _run_dir(repo, run_id)
    node = probe_node()
    state = load_state(rdir)
    contract = load_contract(rdir)
    relay = compute_relay_action(state, contract, node, rdir)
    ticket_path = write_relay_ticket(rdir, state, contract, relay)
    relay["ticket_path"] = str(ticket_path)
    print(json.dumps(relay, ensure_ascii=False, indent=2))
    return 0


def _cmd_verify_receipts(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    run_id = args.run_id or _latest_run_id(repo)
    if not run_id:
        print("Error: no active run found", file=sys.stderr)
        return 1
    rdir = _run_dir(repo, run_id)
    rec_dir = rdir / "receipts"
    if not rec_dir.exists():
        print("No receipts found", file=sys.stderr)
        return 1
    ok_all = True
    out = {}
    for p in sorted(rec_dir.glob("*.json")):
        d = load_receipt(p)
        ok, msg = verify_receipt(d)
        out[p.stem] = {"valid": ok, "status": d.get("status"), "trust_level": d.get("trust_level"), "message": msg}
        if not ok:
            ok_all = False
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if ok_all else 1


def _cmd_bundle_pr(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    run_id = args.run_id or _latest_run_id(repo)
    if not run_id:
        print("Error: no active run found", file=sys.stderr)
        return 1
    rdir = _run_dir(repo, run_id)
    contract = load_contract(rdir)
    state = load_state(rdir)

    # 1. Hash Tier-1 / upstream files if directory given or auto-detected
    hashed_files: list[dict[str, str]] = []
    scan_dirs: list[pathlib.Path] = []
    if args.upstream_dir:
        scan_dirs.append(repo / args.upstream_dir)
    elif (contract.get("upstream_pr") or {}).get("enabled", False):
        for pat in contract.get("tier1_paths") or ["upstream/**"]:
            base = pat.rstrip("/*")
            cand = repo / base
            if cand.exists():
                scan_dirs.append(cand)

    skip_parts = {"__pycache__", ".pytest_cache", ".git"}
    for sd in scan_dirs:
        if sd.is_file():
            rel = str(sd.resolve().relative_to(repo)).replace("\\", "/")
            hashed_files.append({"path": rel, "sha256": file_sha256(sd)})
        elif sd.is_dir():
            for fp in sorted(sd.rglob("*")):
                if fp.is_dir() or any(part in skip_parts for part in fp.parts):
                    continue
                if fp.suffix in {".pyc", ".pyo"}:
                    continue
                rel = str(fp.resolve().relative_to(repo)).replace("\\", "/")
                hashed_files.append({"path": rel, "sha256": file_sha256(fp)})

    hashed_files.sort(key=lambda x: x["path"])
    manifest_path = rdir / "upstream_sha256_manifest.json"
    if hashed_files or args.upstream_dir:
        manifest_path.write_text(
            json.dumps({"run_id": run_id, "files": hashed_files}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    # 2. Build PR draft markdown with mandatory Scope and Non-Claims
    rec_rows = []
    rec_dir = rdir / "receipts"
    for gid in ("g1", "g2", "g3", "g4", "g5", "g6"):
        rp = rec_dir / f"{gid}.json"
        if rp.exists():
            d = load_receipt(rp)
            ok, _ = verify_receipt(d)
            rec_rows.append(f"| `{gid}` | `{d.get('status')}` | `{d.get('trust_level')}` | `{'valid' if ok else 'INVALID'}` |")
        else:
            rec_rows.append(f"| `{gid}` | `MISSING` | `-` | `-` |")

    draft_rel = (contract.get("upstream_pr") or {}).get("draft_path")
    draft_path = (repo / draft_rel) if draft_rel else (rdir / "pr_draft.md")
    draft_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# {contract.get('title', run_id)}",
        "",
        "## What",
        "",
        f"- **Run ID**: `{run_id}`",
        f"- **Target Repo**: `{contract.get('target_repo', '')}` (upstream SHA: `{contract.get('upstream_sha', 'TBD')}`)",
        f"- **Embodiment / Workload**: `{contract.get('embodiment')}` / `{contract.get('workload')}`",
        f"- **Invasiveness Tier**: `Tier-{contract.get('invasiveness_tier')}`",
        f"- **State**: `{state.get('state')}`",
        "",
        "## Scope and Non-Claims",
        "",
        "### Included",
        "",
    ]
    for sc in contract.get("scenarios", []):
        if isinstance(sc, dict):
            lines.append(f"- `{sc.get('id')}`: {sc.get('description', '')}")
    lines.extend(["", "### Not Included / Not Claimed", ""])
    for nc in contract.get("non_claims", []):
        lines.append(f"- {nc}")
    lines.extend(
        [
            "",
            "## Gate Receipts",
            "",
            "| Gate | Status | Trust Level | Signature |",
            "|---|---|---|---|",
            *rec_rows,
            "",
            "## Verification",
            "",
        ]
    )
    for cmd in list(contract.get("cpu_test_commands") or []) + list(contract.get("parity_commands") or []):
        lines.append(f"- `{cmd}`")
    if hashed_files:
        lines.extend(["", "### Tier-1 SHA256 Manifest", ""])
        for item in hashed_files:
            lines.append(f"- `{item['path']}`: `{item['sha256']}`")
    issue_ref = (contract.get("upstream_pr") or {}).get("issue_ref")
    if issue_ref:
        lines.extend(["", f"Related issue: {issue_ref}"])

    draft_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "manifest_path": str(manifest_path) if (hashed_files or args.upstream_dir) else None,
                "pr_draft_path": str(draft_path),
                "files_hashed": len(hashed_files),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _cmd_stage_report(args: argparse.Namespace) -> int:
    repo = pathlib.Path(args.repo).resolve()
    run_id = args.run_id or _latest_run_id(repo)
    if not run_id:
        print("Error: no active run found", file=sys.stderr)
        return 1
    rdir = _run_dir(repo, run_id)
    _, meta = generate_stage_report(
        repo,
        rdir,
        next_title=args.next_title,
        next_embodiment=args.next_embodiment,
        next_workload=args.next_workload,
        next_tier=args.next_tier,
        next_goal=args.next_goal,
    )
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


def _cmd_sync_notice(args: argparse.Namespace) -> int:
    out_path = pathlib.Path(args.output).resolve() if args.output else None
    text = generate_sync_notice(out_path, note=args.note or "")
    if not out_path:
        print(text)
    else:
        print(json.dumps({"output": str(out_path), "bytes": len(text.encode("utf-8"))}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="qloop", description="Qyro-Ascend Loop (Q-Loop) CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("profile", help="Probe current node capabilities")
    sp.set_defaults(func=_cmd_profile)

    si = sub.add_parser("init", help="Initialize a new Q-Loop run in a repo")
    si.add_argument("--repo", default=".")
    si.add_argument("--run-id", default=None)
    si.add_argument("--target-repo", required=True)
    si.add_argument("--embodiment", default="q1")
    si.add_argument("--workload", default="rl_tracking")
    si.add_argument("--tier", type=int, choices=[0, 1, 2, 3], default=2)
    si.add_argument("--title", required=True)
    si.add_argument("--upstream-sha", default="TBD")
    si.add_argument("--parent-run", default=None, help="Parent run ID when chaining staged loops")
    si.add_argument("--stage-id", default=None, help="Optional stage identifier (e.g. S1, S2)")
    si.add_argument("--force", action="store_true")
    si.set_defaults(func=_cmd_init)

    ss = sub.add_parser("status", help="Show run status and receipts")
    ss.add_argument("--repo", default=".")
    ss.add_argument("--run-id", default=None)
    ss.set_defaults(func=_cmd_status)

    sg = sub.add_parser("gate", help="Run mechanical gates")
    sg.add_argument("--repo", default=".")
    sg.add_argument("--run-id", default=None)
    sg.add_argument("--gate", action="append", choices=["g1", "g2", "g3", "g4", "g5", "g6"])
    sg.add_argument("--all", action="store_true")
    sg.add_argument("--trust-level", default=None)
    sg.add_argument("--strict", action="store_true")
    sg.set_defaults(func=_cmd_gate)

    st = sub.add_parser("transition", help="Advance FSM state")
    st.add_argument("--repo", default=".")
    st.add_argument("--run-id", default=None)
    st.add_argument("--to", required=True)
    st.add_argument("--reason", default="")
    st.add_argument("--no-enforce", action="store_true")
    st.set_defaults(func=_cmd_transition)

    sr = sub.add_parser("rollback", help="Typed rollback to responsible upstream node")
    sr.add_argument("--repo", default=".")
    sr.add_argument("--run-id", default=None)
    sr.add_argument("--failure-class", required=True)
    sr.add_argument("--reason", required=True)
    sr.add_argument("--evidence", default=None)
    sr.add_argument("--to", default=None)
    sr.set_defaults(func=_cmd_rollback)

    srl = sub.add_parser("relay", help="Compute federated relay action and write relay_ticket.md")
    srl.add_argument("--repo", default=".")
    srl.add_argument("--run-id", default=None)
    srl.set_defaults(func=_cmd_relay)

    sv = sub.add_parser("verify-receipts", help="Verify SHA256 signatures of stored receipts")
    sv.add_argument("--repo", default=".")
    sv.add_argument("--run-id", default=None)
    sv.set_defaults(func=_cmd_verify_receipts)

    sb = sub.add_parser("bundle-pr", help="Generate upstream_sha256_manifest.json and pr_draft.md with Non-Claims")
    sb.add_argument("--repo", default=".")
    sb.add_argument("--run-id", default=None)
    sb.add_argument("--upstream-dir", default=None, help="Relative path to hash (e.g. upstream/primebot_rl_mjlab)")
    sb.set_defaults(func=_cmd_bundle_pr)

    ssr = sub.add_parser("stage-report", help="Generate staged handoff report (done / gaps / next loop proposal)")
    ssr.add_argument("--repo", default=".")
    ssr.add_argument("--run-id", default=None)
    ssr.add_argument("--next-title", default=None)
    ssr.add_argument("--next-embodiment", default=None)
    ssr.add_argument("--next-workload", default=None)
    ssr.add_argument("--next-tier", type=int, choices=[0, 1, 2, 3], default=None)
    ssr.add_argument("--next-goal", default=None)
    ssr.set_defaults(func=_cmd_stage_report)

    ssn = sub.add_parser("sync-notice", help="Generate copy-pasteable Cloud 910B NPU sync notice")
    ssn.add_argument("--output", default=None)
    ssn.add_argument("--note", default="")
    ssn.set_defaults(func=_cmd_sync_notice)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"qloop error: {exc}", file=sys.stderr)
        return 1
