---
name: qloop
description: "Qyro-Ascend Loop (Q-Loop): Federated Git-native, single-model adversarial & deterministic-gate engineering loop for adapting QyroTech robotics (Q1/T1/RL/WorldModel/VLA/kernels/sim) from NVIDIA GPU to Huawei Ascend NPU. Use when starting, relaying, verifying, red-teaming, arbitrating, or preparing upstream PRs for QyroTech GPU-to-NPU adaptation tasks."
---

# Q-Loop 总控 Skill（联邦式 Git 原生 · 单模型对抗 · 机械门禁）

本 Skill 可被 **Claude Code（云端 910B / 本地开发）**、**Antigravity（Mac Mini 控制面 + AutoDL MCP）** 及任何遵循 `agentskills.io` 的 Agent 直接消费。所有机械门禁由零依赖 Python 3 stdlib 内核 `qloop` 强制执行。

## 一、铁律（不可妥协）

1. **AtomGit 是唯一开发主仓与状态总线**：非 Maintainer 节点（云端 910B、外部协作者）**严禁配置或推送 GitHub / 官方上游**。
2. **先探测本机能力再干活**：第一步始终运行 `qloop profile`，按节点角色（`contributor_atomgit_only` vs `maintainer_dual_forge`）与硬件能力（CPU / GPU / AutoDL MCP / Ascend 910B）自动路由。
3. **诚实终态，严禁伪造 PASS**：无 GPU 或无 NPU 时，G4 必须返回 `DEFERRED_NEED_GPU` / `DEFERRED_NEED_NPU` 并生成 `relay_ticket.md`；**禁止 mock 替代**；禁止把 `310P` 或未认证 `910C/950` 冒充 `910B` 认证结论。
4. **单模型硬隔离对抗（Zero-CoT Context Isolation）**：
   - `contract-challenger`、`redteam-challenger`、`delivery-judge` 必须在**全新独立 Subagent 上下文**中启动。
   - **绝对禁止把执行方（`npu-executor`）的自述/推理过程传给挑战方**。
   - 挑战方质疑必须落成**可执行反例脚本或故障注入测试**，跑挂才触发回退。
5. **四级侵入度边界**：
   - Tier-0（默认）：零侵入外挂适配，官方仓 0 改动。
   - Tier-1：厂商中立上游贡献，落 `upstream/<repo>/`，AST 禁含 `torch_npu/triton_ascend/hccl/torchair/acl`，PR 分支逐字节 SHA256 对齐。
   - Tier-2：隔离态 Triton-Ascend / C++ 算子，自带 CPU/数学参考实现，强制 `silent_fallback: false`。
   - Tier-3：受控暂存补丁 `patches/*.patch`，附等价性验证与 A/B 计时。
6. **大文件同仓走 Git LFS**：重要二进制产物（`.npz/.pt/.pth/.onnx/.om/.mp4`）由 `.gitattributes` 走 Git LFS，临时/缓存文件严禁入仓。

## 二、标准执行流程（5 阶段状态机）

### 启动 / 接力入口

```bash
qloop profile
# 新建任务
qloop init --repo . --target-repo qyro_rl_mjlab --embodiment q1 --workload rl_tracking --tier 2 --title "<任务标题>"
# 查看当前状态与回执
qloop status --repo . --run-id <RUN_ID>
# 跨端接力（生成 relay_ticket.md 并指出本机该做什么）
qloop relay --repo . --run-id <RUN_ID>
```

### Phase 1：契约与对抗关口 #1
1. 调用独立 Subagent `spec-architect` 完善 `.qloop/runs/<RUN_ID>/contract.yaml`（编号场景 `SC-xx`、必填 `non_claims`、`forbid_silent_fallback: true`、锁定 `upstream_sha`）。
2. 运行机械门禁：`qloop gate --repo . --run-id <RUN_ID> --gate g1`。
3. `qloop transition --to SPEC_ADVERSARIAL`。
4. 调用独立 Subagent `contract-challenger`（不传递 architect 对话），检查遗漏边界/容差/漂移。通过后 `qloop transition --to CONTRACT_FROZEN` 并打 Git 基线 checkpoint。

### Phase 2：分层编码与防火墙
1. `qloop transition --to CODING`。
2. 根据任务类型懒加载对应 Playbook（**一次只读匹配的那份**）：
   - `playbooks/rl-mjlab-supermimic.md`
   - `playbooks/triton-ascend-physics.md`
   - `playbooks/worldmodel-vla.md`
   - `playbooks/sim2real-sdk-guard.md`
3. 由 `npu-executor` 按 `invasiveness_tier` 实现，禁止越级写入。
4. `qloop transition --to BUILD_COMPAT_CHECK` 并运行 `qloop gate --gate g2 --gate g3`。失败则 `qloop rollback --failure-class IMPL_OR_BUILD_DEFECT`（或 `CONTRACT_CONFLICT`）。

### Phase 3：极简 GPU 黄金包 + 双端真机对账与单模型红队证伪
1. 先查阅 `playbooks/minimal-gpu-golden-oracle.md`：**严禁为了对齐精度在 GPU 跑全量长训练**。先查 `golden_packs/<embodiment>/<upstream_sha>/manifest.json`（命中即免去 `WAITING_GPU_ORACLE`）；若缺失，仅采一次覆盖 **6 个正交维度（`D1`~`D6`）且 `>=3` 条动作/激励** 的冻结黄金包（Git LFS）。
2. 运行 `qloop gate --gate g4 --gate g5`（硬件就绪时 `G4` 自动执行 `contract.parity_commands`）：
   - 若返回 `DEFERRED_NEED_GPU`：`qloop transition --to WAITING_GPU_ORACLE`，运行 `qloop relay`，推送 AtomGit PR，交由 Mac Mini Antigravity + AutoDL MCP 或 GPU 协作者接力。
   - 若返回 `DEFERRED_NEED_NPU`：`qloop transition --to WAITING_NPU_VERIFY`，运行 `qloop relay`，推送 AtomGit PR，交由云端 910B Claude Code 接力。
2. 硬件验证通过后 `qloop transition --to REDTEAM_ADVERSARIAL`。
3. 读取 `playbooks/redteam-attack-playbook.md`，**独立启动 `redteam-challenger` Subagent**（只传 `contract.yaml` + `git diff` + `receipts/`，**禁传 executor 解释**）。
4. 若红队产出复现失败的反例，执行：
   `qloop rollback --failure-class REDTEAM_REPRODUCED --evidence <counterexample_path> --reason "<摘要>"`

### Phase 4：交付裁决（仅 Maintainer 控制面）
1. 推送 AtomGit Draft PR，等待 AtomGit CI 产出 `ci_verified` 回执。
2. 在 Maintainer 控制面运行 `qloop gate --gate g6` 与 `qloop verify-receipts`。
3. 独立启动 `delivery-judge` Subagent（仅看签名回执、信任等级、红队退出码与 `Non-Claims`）。
4. 裁决：`DELIVERED_FULL` / `DELIVERED_DOWNSTREAM` / `BLOCKED`。

### Phase 5：发布、分阶段汇报与上游 PR（严格遵守双平台协议）
1. 读取 `playbooks/upstream-pr-protocol.md`。
2. 仅 Maintainer 控制面执行：合入 AtomGit `main` → 触发 GitHub Actions `mirror.yml` → 若含 Tier-1 中立包，经临时 fork 逐字节 SHA256 对齐草拟官方 `QyroTech/*` PR，**必须人工确认后发出**。
3. **每轮 Loop 结束必须执行分阶段汇报**（向用户总结本轮完成了什么、遗留什么、并给出下一轮 Loop 方案）：
   ```bash
   qloop stage-report --repo . --run-id <RUN_ID>
   ```
   若本机仓库改名或需同步给云端 910B 节点，运行 `qloop sync-notice --output docs/NPU_SYNC_NOTICE.md`。

## 三、类型化回退表

| `failure_class` | 默认回退状态 | 触发条件 |
|---|---|---|
| `CONTRACT_CONFLICT` | `SPEC_DRAFT` | 实现与冻结契约或官方语义冲突 |
| `COVERAGE_GAP` | `SPEC_DRAFT` | 对抗关口 #1 发现缺失场景/异常态/Non-Claims |
| `IMPL_OR_BUILD_DEFECT` | `CODING` | G2/G3 失败（越权改写、AST 漏入厂商导入、单测失败） |
| `REDTEAM_REPRODUCED` | `CODING` | 红队 A1~A6 产出可执行反例且复现失败 |
| `MISSING_EVIDENCE` | `VERIFY_PARITY_PERF` | 缺 SHA256、LFS 未拉取、缺 perf 分解字段 |
| `PR_REVIEW_FEEDBACK` | `SPEC_DRAFT` | 外部官方 PR 评审意见回流（Outer Loop 0） |
