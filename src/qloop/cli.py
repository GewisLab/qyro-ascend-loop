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
from .receipt import load_receipt, save_receipt, verify_receipt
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

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"qloop error: {exc}", file=sys.stderr)
        return 1
