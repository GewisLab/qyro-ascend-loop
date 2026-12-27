"""Five-phase Q-Loop FSM with typed rollbacks, git checkpoints, and federated relay routing."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from .capabilities import NodeProfile
from .receipt import git_head, now_utc8_iso

STATE_SCHEMA_VERSION = "qloop-state-v1"

STATES = (
    "INIT",
    "SPEC_DRAFT",
    "SPEC_ADVERSARIAL",
    "CONTRACT_FROZEN",
    "CODING",
    "BUILD_COMPAT_CHECK",
    "WAITING_GPU_ORACLE",
    "WAITING_NPU_VERIFY",
    "VERIFY_PARITY_PERF",
    "REDTEAM_ADVERSARIAL",
    "READY_FOR_ARBITRATION",
    "DELIVERY_ARBITRATION",
    "DELIVERED_DOWNSTREAM",
    "DELIVERED_FULL",
    "BLOCKED",
)

TERMINAL_STATES = ("DELIVERED_DOWNSTREAM", "DELIVERED_FULL", "BLOCKED")
WAITING_STATES = ("WAITING_GPU_ORACLE", "WAITING_NPU_VERIFY")

ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "INIT": ("SPEC_DRAFT", "BLOCKED"),
    "SPEC_DRAFT": ("SPEC_ADVERSARIAL", "BLOCKED"),
    "SPEC_ADVERSARIAL": ("CONTRACT_FROZEN", "SPEC_DRAFT", "BLOCKED"),
    "CONTRACT_FROZEN": ("CODING", "BLOCKED"),
    "CODING": ("BUILD_COMPAT_CHECK", "SPEC_DRAFT", "BLOCKED"),
    "BUILD_COMPAT_CHECK": (
        "WAITING_GPU_ORACLE",
        "WAITING_NPU_VERIFY",
        "VERIFY_PARITY_PERF",
        "CODING",
        "SPEC_DRAFT",
        "BLOCKED",
    ),
    "WAITING_GPU_ORACLE": ("WAITING_NPU_VERIFY", "VERIFY_PARITY_PERF", "BLOCKED"),
    "WAITING_NPU_VERIFY": ("VERIFY_PARITY_PERF", "BLOCKED"),
    "VERIFY_PARITY_PERF": (
        "REDTEAM_ADVERSARIAL",
        "WAITING_GPU_ORACLE",
        "WAITING_NPU_VERIFY",
        "CODING",
        "SPEC_DRAFT",
        "BLOCKED",
    ),
    "REDTEAM_ADVERSARIAL": ("READY_FOR_ARBITRATION", "CODING", "SPEC_DRAFT", "BLOCKED"),
    "READY_FOR_ARBITRATION": ("DELIVERY_ARBITRATION", "BLOCKED"),
    "DELIVERY_ARBITRATION": (
        "DELIVERED_DOWNSTREAM",
        "DELIVERED_FULL",
        "VERIFY_PARITY_PERF",
        "CODING",
        "SPEC_DRAFT",
        "BLOCKED",
    ),
    "DELIVERED_DOWNSTREAM": ("SPEC_DRAFT",),  # PR review / upstream drift outer loop
    "DELIVERED_FULL": ("SPEC_DRAFT",),
    "BLOCKED": ("SPEC_DRAFT", "CODING", "VERIFY_PARITY_PERF", "READY_FOR_ARBITRATION"),
}

# Gates that must hold PASS receipt before entering target state.
REQUIRED_GATES_FOR_ENTRY: dict[str, tuple[str, ...]] = {
    "CONTRACT_FROZEN": ("g1",),
    "VERIFY_PARITY_PERF": ("g1", "g2", "g3"),
    "REDTEAM_ADVERSARIAL": ("g1", "g2", "g3"),
    "DELIVERED_DOWNSTREAM": ("g1", "g2", "g3", "g6"),
    "DELIVERED_FULL": ("g1", "g2", "g3", "g4", "g5", "g6"),
}

ROLLBACK_TARGETS: dict[str, str] = {
    "CONTRACT_CONFLICT": "SPEC_DRAFT",
    "COVERAGE_GAP": "SPEC_DRAFT",
    "IMPL_OR_BUILD_DEFECT": "CODING",
    "REDTEAM_REPRODUCED": "CODING",
    "MISSING_EVIDENCE": "VERIFY_PARITY_PERF",
    "PR_REVIEW_FEEDBACK": "SPEC_DRAFT",
}


def init_state(run_id: str, repo_root: pathlib.Path, title: str) -> dict[str, Any]:
    sha = git_head(repo_root)
    ts = now_utc8_iso()
    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "run_id": run_id,
        "title": title,
        "state": "INIT",
        "created_at": ts,
        "updated_at": ts,
        "checkpoints": [
            {"state": "INIT", "git_sha": sha, "timestamp": ts, "note": "Run initialized"}
        ],
        "history": [
            {
                "from": None,
                "to": "INIT",
                "reason": "Initialized Q-Loop run",
                "timestamp": ts,
                "git_sha": sha,
            }
        ],
        "blocked_reason": None,
        "rollback_count": 0,
    }


def load_state(run_dir: pathlib.Path) -> dict[str, Any]:
    return json.loads((run_dir / "state.json").read_text(encoding="utf-8"))


def save_state(run_dir: pathlib.Path, state: dict[str, Any]) -> pathlib.Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "state.json"
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _load_gate_status(run_dir: pathlib.Path, gate_id: str) -> str | None:
    p = run_dir / "receipts" / f"{gate_id}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("status")
    except (OSError, json.JSONDecodeError):
        return None


def transition(
    run_dir: pathlib.Path,
    repo_root: pathlib.Path,
    target: str,
    reason: str = "",
    *,
    enforce_gates: bool = True,
) -> dict[str, Any]:
    if target not in STATES:
        raise ValueError(f"Unknown target state: {target}")
    state = load_state(run_dir)
    current = state["state"]
    allowed = ALLOWED_TRANSITIONS.get(current, ())
    if target not in allowed:
        raise ValueError(f"Disallowed transition: {current} -> {target} (allowed: {allowed})")

    if enforce_gates:
        req = REQUIRED_GATES_FOR_ENTRY.get(target, ())
        missing_or_failed = []
        for g in req:
            st = _load_gate_status(run_dir, g)
            if st != "PASS":
                missing_or_failed.append(f"{g}={st or 'MISSING'}")
        if missing_or_failed:
            raise RuntimeError(
                f"Cannot enter {target}: required gates not PASS: {', '.join(missing_or_failed)}"
            )

    ts = now_utc8_iso()
    sha = git_head(repo_root)
    state["state"] = target
    state["updated_at"] = ts
    state["blocked_reason"] = reason if target == "BLOCKED" else None
    state["history"].append(
        {"from": current, "to": target, "reason": reason, "timestamp": ts, "git_sha": sha}
    )
    if target in ("CONTRACT_FROZEN", "READY_FOR_ARBITRATION", "DELIVERED_DOWNSTREAM", "DELIVERED_FULL", "BLOCKED"):
        state["checkpoints"].append({"state": target, "git_sha": sha, "timestamp": ts, "note": reason})
    save_state(run_dir, state)
    return state


def rollback(
    run_dir: pathlib.Path,
    repo_root: pathlib.Path,
    failure_class: str,
    reason: str,
    evidence_path: str | None = None,
    target_override: str | None = None,
) -> dict[str, Any]:
    target = target_override or ROLLBACK_TARGETS.get(failure_class)
    if not target or target not in STATES:
        raise ValueError(f"Unknown failure_class={failure_class!r} and no valid target_override")
    state = load_state(run_dir)
    current = state["state"]
    ts = now_utc8_iso()
    sha = git_head(repo_root)
    state["state"] = target
    state["updated_at"] = ts
    state["rollback_count"] = int(state.get("rollback_count", 0)) + 1
    state["blocked_reason"] = None
    state["history"].append(
        {
            "from": current,
            "to": target,
            "event": "ROLLBACK",
            "failure_class": failure_class,
            "reason": reason,
            "evidence_path": evidence_path,
            "timestamp": ts,
            "git_sha": sha,
        }
    )
    save_state(run_dir, state)
    return state


def compute_relay_action(
    state: dict[str, Any],
    contract: dict[str, Any],
    node: NodeProfile,
    run_dir: pathlib.Path,
) -> dict[str, Any]:
    """Determine what the current node should execute vs hand off over AtomGit."""
    cur = state["state"]
    hw = contract.get("hardware_requirements", {})
    need_gpu = bool(hw.get("requires_gpu_oracle", False))
    need_npu = bool(hw.get("requires_npu", False))
    g4_status = _load_gate_status(run_dir, "g4")
    g5_status = _load_gate_status(run_dir, "g5")

    if cur in ("INIT", "SPEC_DRAFT", "SPEC_ADVERSARIAL", "CONTRACT_FROZEN", "CODING", "BUILD_COMPAT_CHECK"):
        return {
            "action": "RUN_LOCAL",
            "stage": cur,
            "next_commands": ["qloop gate --all"],
            "handoff_to": None,
            "summary": "Continue local contract/coding/build gates (G1/G2/G3).",
        }

    if cur == "WAITING_GPU_ORACLE" or (cur == "VERIFY_PARITY_PERF" and need_gpu and g4_status == "DEFERRED_NEED_GPU"):
        if node.can_run_gpu_oracle():
            via = "AutoDL MCP" if node.has_autodl_mcp else f"local GPU ({node.gpu_name})"
            return {
                "action": "RUN_GPU_ORACLE",
                "stage": cur,
                "next_commands": ["Generate Golden NPZ via official stack", "Commit via Git LFS + artifact_manifest.json", "qloop gate --gate g4"],
                "handoff_to": None,
                "summary": f"Node can fulfill GPU golden oracle using {via}.",
            }
        return {
            "action": "HANDOFF_GPU_ORACLE",
            "stage": "WAITING_GPU_ORACLE",
            "next_commands": ["Push branch to AtomGit PR", "Post relay_ticket.md comment"],
            "handoff_to": "gpu_oracle_node (Mac Mini Antigravity + AutoDL MCP or GPU contributor)",
            "summary": "Current node has no GPU or AutoDL MCP; hand off over AtomGit.",
        }

    if cur == "WAITING_NPU_VERIFY" or (cur == "VERIFY_PARITY_PERF" and need_npu and g4_status == "DEFERRED_NEED_NPU"):
        if node.can_run_npu():
            return {
                "action": "RUN_NPU_VERIFY_AND_REDTEAM",
                "stage": cur,
                "next_commands": ["qloop gate --gate g4 --gate g5", "Invoke isolated redteam-challenger subagent"],
                "handoff_to": None,
                "summary": f"Node can execute Ascend verification on {node.npu_soc}.",
            }
        return {
            "action": "HANDOFF_NPU_NODE",
            "stage": "WAITING_NPU_VERIFY",
            "next_commands": ["Push branch to AtomGit PR", "Post relay_ticket.md comment"],
            "handoff_to": "cloud_npu_node (Ascend 910B Claude Code + qloop skill)",
            "summary": "Current node lacks allowed Ascend NPU; hand off over AtomGit.",
        }

    if cur in ("VERIFY_PARITY_PERF", "REDTEAM_ADVERSARIAL"):
        return {
            "action": "RUN_LOCAL_VERIFY",
            "stage": cur,
            "next_commands": [f"qloop gate --gate g4 --gate g5 (g4={g4_status}, g5={g5_status})"],
            "handoff_to": None,
            "summary": "Run reachable verification gates and isolated red-team falsification.",
        }

    if cur in ("READY_FOR_ARBITRATION", "DELIVERY_ARBITRATION"):
        if node.forge_role == "maintainer_dual_forge":
            return {
                "action": "ARBITRATE_AND_PUBLISH",
                "stage": cur,
                "next_commands": ["qloop gate --gate g6", "Invoke delivery-judge subagent", "Merge AtomGit -> mirror GitHub -> optional QyroTech PR"],
                "handoff_to": None,
                "summary": "Maintainer control plane can perform final arbitration and dual-forge publish.",
            }
        return {
            "action": "HANDOFF_MAINTAINER",
            "stage": "READY_FOR_ARBITRATION",
            "next_commands": ["Push branch to AtomGit Draft PR (do NOT push GitHub)"],
            "handoff_to": "maintainer_dual_forge (Mac Mini control plane)",
            "summary": "Non-maintainer nodes stop at AtomGit PR; maintainer arbitrates and mirrors.",
        }

    return {
        "action": "DONE_OR_BLOCKED",
        "stage": cur,
        "next_commands": [],
        "handoff_to": None,
        "summary": f"Terminal state {cur}; blocked_reason={state.get('blocked_reason')}",
    }


def write_relay_ticket(
    run_dir: pathlib.Path,
    state: dict[str, Any],
    contract: dict[str, Any],
    relay: dict[str, Any],
) -> pathlib.Path:
    lines = [
        f"# Q-Loop Relay Ticket — `{state['run_id']}`",
        "",
        f"- **Title**: {contract.get('title', '')}",
        f"- **Target Repo**: `{contract.get('target_repo', '')}` (upstream SHA: `{contract.get('upstream_sha', 'TBD')}`)",
        f"- **Embodiment / Workload**: `{contract.get('embodiment')}` / `{contract.get('workload')}`",
        f"- **Invasiveness Tier**: `Tier-{contract.get('invasiveness_tier')}`",
        f"- **Current State**: `{state['state']}`",
        f"- **Relay Action**: `{relay['action']}`",
        f"- **Handoff To**: `{relay.get('handoff_to') or 'NONE (run locally)'}`",
        "",
        "## Summary",
        "",
        relay["summary"],
        "",
        "## Next Commands",
        "",
    ]
    for cmd in relay.get("next_commands", []):
        lines.append(f"- `{cmd}`")
    lines.append("")
    lines.append("## Non-Claims (must stay preserved)")
    lines.append("")
    for nc in contract.get("non_claims", []):
        lines.append(f"- {nc}")
    path = run_dir / "relay_ticket.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
