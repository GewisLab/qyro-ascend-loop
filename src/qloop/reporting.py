"""Staged handoff reporting and Cloud NPU sync notice generators for Q-Loop."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from .contract import load_contract, load_registries
from .receipt import load_receipt, now_utc8_iso, verify_receipt
from .state_machine import load_state


def generate_stage_report(
    repo_root: pathlib.Path,
    run_dir: pathlib.Path,
    *,
    next_title: str | None = None,
    next_embodiment: str | None = None,
    next_workload: str | None = None,
    next_tier: int | None = None,
    next_goal: str | None = None,
) -> tuple[pathlib.Path, dict[str, Any]]:
    contract = load_contract(run_dir)
    state = load_state(run_dir)
    run_id = state["run_id"]
    rec_dir = run_dir / "receipts"

    rec_rows: list[str] = []
    open_gaps: list[str] = []
    for gid in ("g1", "g2", "g3", "g4", "g5", "g6"):
        rp = rec_dir / f"{gid}.json"
        if not rp.exists():
            rec_rows.append(f"| `{gid}` | `MISSING` | `-` | `-` |")
            open_gaps.append(f"Gate `{gid}` has no receipt yet.")
            continue
        d = load_receipt(rp)
        ok, msg = verify_receipt(d)
        st = d.get("status", "UNKNOWN")
        rec_rows.append(f"| `{gid}` | `{st}` | `{d.get('trust_level')}` | `{'valid' if ok else 'INVALID'}` |")
        if st != "PASS":
            detail = "; ".join(d.get("errors") or d.get("warnings") or [st])
            open_gaps.append(f"Gate `{gid}` is `{st}`: {detail}")
        if not ok:
            open_gaps.append(f"Gate `{gid}` signature invalid: {msg}")

    if state.get("blocked_reason"):
        open_gaps.insert(0, f"BLOCKED: {state['blocked_reason']}")

    redteam_summary = "No redteam_verdict.json recorded."
    rt_path = run_dir / "adversarial" / "redteam_verdict.json"
    if rt_path.exists():
        try:
            rt = json.loads(rt_path.read_text(encoding="utf-8"))
            redteam_summary = f"verdict=`{rt.get('verdict')}`, attacks={len(rt.get('attacks') or [])}"
            if rt.get("verdict") == "FAIL":
                open_gaps.append("Red-team adversarial verdict is FAIL; unresolved counterexamples remain.")
        except (OSError, json.JSONDecodeError) as exc:
            redteam_summary = f"unreadable redteam_verdict.json ({exc})"

    # Check whether a frozen GoldenPack already exists for this embodiment + upstream SHA
    emb = contract.get("embodiment", "q1")
    sha = contract.get("upstream_sha", "TBD")
    pack_dir = (contract.get("golden_oracle") or {}).get("pack_dir") or f"golden_packs/{emb}/{sha}"
    pack_cached = (repo_root / pack_dir / "manifest.json").exists()

    n_emb = next_embodiment or emb
    n_wl = next_workload or contract.get("workload", "rl_tracking")
    n_tier = next_tier if next_tier is not None else int(contract.get("invasiveness_tier", 2))
    n_title = next_title or (
        f"Follow-up stage after {run_id}: close open gaps"
        if open_gaps
        else f"Next stage after {run_id}: expand coverage or next embodiment"
    )
    next_cmd = (
        f'qloop init --repo . --target-repo {contract.get("target_repo", "qyro_rl_mjlab")} '
        f'--embodiment {n_emb} --workload {n_wl} --tier {n_tier} '
        f'--parent-run {run_id} --title "{n_title}"'
    )

    lines = [
        f"# Q-Loop Stage Report — `{run_id}`",
        "",
        f"- **Generated At (UTC+8)**: `{now_utc8_iso()}`",
        f"- **Title**: {contract.get('title', '')}",
        f"- **Target Repo / Embodiment / Workload**: `{contract.get('target_repo')}` / `{emb}` / `{contract.get('workload')}`",
        f"- **Invasiveness Tier**: `Tier-{contract.get('invasiveness_tier')}`",
        f"- **Parent Run**: `{(contract.get('stage_meta') or {}).get('parent_run_id') or 'NONE'}`",
        f"- **Current State**: `{state.get('state')}` (rollbacks: `{state.get('rollback_count', 0)}`)",
        f"- **Frozen GoldenPack Cache**: `{'HIT' if pack_cached else 'MISS'}` (`{pack_dir}`)",
        "",
        "## 1. 上一轮 Loop 完成摘要（What Was Done & Verified）",
        "",
        "| Gate | Status | Trust Level | Signature |",
        "|---|---|---|---|",
        *rec_rows,
        "",
        f"- **Red-Team Gate #2**: {redteam_summary}",
        "- **Preserved Non-Claims**:",
    ]
    for nc in contract.get("non_claims", []):
        lines.append(f"  - {nc}")

    lines.extend(["", "## 2. 遗留缺口与阻塞归因（Open Gaps & Blockers）", ""])
    if open_gaps:
        for gap in open_gaps:
            lines.append(f"- {gap}")
    else:
        lines.append("- None — all recorded gates passed.")

    lines.extend(
        [
            "",
            "## 3. 下一轮 Loop 建议方案（Next Loop Proposal）",
            "",
            f"- **Recommended Title**: {n_title}",
            f"- **Goal**: {next_goal or ('Resolve listed open gaps before expanding scope.' if open_gaps else 'Advance to next embodiment (e.g. T1) or workload (SuperMimic/PrimeSim/SG2Dex).')}",
            f"- **GPU Oracle Needed?**: `{'No (reuse cached GoldenPack)' if pack_cached else 'Check GoldenPack first — capture once with minimal 6D protocol (NO full training)'}`",
            "- **Init Command**:",
            "",
            "```bash",
            next_cmd,
            "```",
            "",
            "### Exit Criteria",
            "- All required gates (`g1`–`g6`) signed and verified; zero un-addressed red-team counterexamples.",
            "- Run `qloop stage-report` again at the end of the next stage.",
        ]
    )

    out_path = run_dir / "stage_handoff_report.md"
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    meta = {
        "report_path": str(out_path),
        "run_id": run_id,
        "state": state.get("state"),
        "open_gap_count": len(open_gaps),
        "golden_pack_cached": pack_cached,
        "next_command": next_cmd,
    }
    return out_path, meta


def generate_sync_notice(output_path: pathlib.Path | None = None, *, note: str = "") -> str:
    regs = load_registries()
    gewis = regs.get("repos", {}).get("gewislab_repos", [])
    rows = [
        f"| `{r.get('id')}` | `https://atomgit.com/{r.get('atomgit')}.git` | {r.get('role')} |"
        for r in gewis
    ]
    lines = [
        "# 云端昇腾 910B NPU 同步通知（Q-Loop / `qyro-*` 统一命名升级）",
        "",
        f"> 生成时间：`{now_utc8_iso()}` | Q-Loop 内核版本：`0.1.0`（版本保持不变）",
        "",
        "## 1. 仓库已统一更名为 `qyro-*` 全家桶（AtomGit 主仓优先）",
        "",
        "| 新仓库名 | AtomGit 地址（云端 NPU 只用 AtomGit） | 职责 |",
        "|---|---|---|",
        *rows,
        "",
        "旧名迁移关系：`q1-task-bench` → `qyro-ascend`、`q1-docker` → `qyro-env`、`q1-collaboration` → `qyro-collaboration`。",
        "",
        "## 2. 请在云端 910B 立即执行的切换命令",
        "",
        "```bash",
        "# A. 如果已有旧 clone，直接更新 remote（不要新建重复目录）",
        "if [ -d ~/q1-task-bench/.git ]; then mv ~/q1-task-bench ~/qyro-ascend; fi",
        "git -C ~/qyro-ascend remote set-url origin https://atomgit.com/GewisLab/qyro-ascend.git",
        "git -C ~/qyro-ascend fetch origin && git -C ~/qyro-ascend checkout main && git -C ~/qyro-ascend pull --ff-only",
        "",
        "# B. 更新/拉取 qyro-ascend-loop（版本保持 0.1.0，已补齐 4 项加固 + 极简 GPU 6D 黄金包 + 分阶段汇报）",
        "test -d ~/qyro-ascend-loop/.git || git clone https://atomgit.com/GewisLab/qyro-ascend-loop.git ~/qyro-ascend-loop",
        "git -C ~/qyro-ascend-loop pull --ff-only origin main",
        "pip install --no-deps --no-build-isolation -e ~/qyro-ascend-loop",
        "",
        "# C. 一键挂载 Skill（含随包 6+1 份 Playbooks）+ 6 个硬隔离 Agent + 4 个项目级硬拦截 Hook",
        "python3 ~/qyro-ascend-loop/adapters/claude-code/install_claude_code.py \\",
        "  --target ~/.claude --project ~/qyro-ascend",
        "",
        "# D. 云端 NPU 安全角色声明（严禁配 GitHub 凭证 / 严禁推送 GitHub）",
        "export QLOOP_FORGE_ROLE=contributor_atomgit_only",
        "```",
        "",
        "## 3. 重要流程升级（务必遵守）",
        "",
        "1. **极简 GPU 多维黄金包（NO full GPU training）**：",
        "   - 先查 `golden_packs/<embodiment>/<upstream_sha>/manifest.json`，命中直接复用，不再要求 GPU 重跑长训练。",
        "   - 新采黄金包须覆盖 6 个正交维度（`D1_op_isolated` ~ `D6_invariants_and_faults`）且至少 3 条动作/激励，防止单场景过拟合。",
        "2. **分阶段 Loop 汇报（每轮必做）**：",
        "   - 每轮 Loop 结束必须运行 `qloop stage-report --repo . --run-id <RUN_ID>`，输出：",
        "     - 上一轮干了什么 & 门禁回执",
        "     - 遗留缺口与阻塞归因",
        "     - 下一轮 Loop 建议方案与启动命令",
        "3. **官方仓库命名已统一 `QyroTech/*`**（严禁残留旧组织名），大文件（`.npz`/`.pt`/`.onnx`/`.om`/`.mp4`）同仓走 Git LFS。",
        "4. **多本体架构**：`qyro-ascend/embodiments/{base,q1,t1}.py` 已建立，T1 严禁复用 Q1 的 22-DoF / 119-obs 硬编码。",
        "5. **保护文件**：`upstream/primebot_rl_mjlab/{src,tests}/` 4 个文件对应 open PR #2，保持逐字节不变。",
        "",
    ]
    if note:
        lines.extend(["## 4. 补充说明", "", note, ""])
    text = "\n".join(lines)
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text, encoding="utf-8")
    return text
