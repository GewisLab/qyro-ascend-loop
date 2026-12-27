# qyro-ascend-loop (Q-Loop)

面向 **启元机器人全栈（Q1 / T1 / RL 运控 / 世界模型 / VLA / 算子 / 仿真）** 从 GPU 到华为昇腾 NPU 端到端适配的**联邦式 Git 原生、单模型强对抗、机械门禁驱动研发闭环**。

> **设计原则**：零外部依赖 Python 3 stdlib 内核（Windows / macOS / Linux x86_64 / ARM64 昇腾 910B 行为 100% 一致）+ 标准 `agentskills.io` Skill + 三个薄适配壳（Claude Code / Antigravity AutoDL MCP / AtomGit CI）+ Git LFS 同仓大文件治理。

## 为什么是联邦式接力架构？

真实多端协同不是「一台机器 SSH 遥控全场」，而是权限与算力分离：

```mermaid
flowchart LR
    subgraph BUS["AtomGit 主仓 / Feature PR 分支 (唯一状态总线与证据账本)"]
        STATE[".qloop/runs/run_id/<br/>state.json + contract.yaml<br/>receipts/ + artifact_manifest.json"]
        ATOMCI["AtomGit CI 服务端复验<br/>(ci_verified: G1/G2/G3/G6)"]
    end

    subgraph N_CONTRIB["异构协作者 (Windows / 纯CPU / 纯GPU / 纯NPU)"]
        C_WORK["无 GitHub 权限<br/>写契约/代码 + 本机可达门禁"]
    end

    subgraph N_GPU["GPU 黄金采数 (Mac Mini Antigravity + AutoDL MCP / 纯GPU)"]
        G_WORK["产出 Golden NPZ (Git LFS)<br/>回写 g4_gpu.json + SHA256"]
    end

    subgraph N_NPU["云端昇腾 NPU (910B 直接开 Claude Code + Skill)"]
        A_WORK["仅连 AtomGit<br/>Triton算子 + G4-NPU + G5<br/>单模型隔离红队证伪 (关口#2)"]
    end

    subgraph N_CTRL["Maintainer 控制面 (Mac Mini)"]
        M_WORK["终审裁决 (关口#3) → 合入 AtomGit<br/>→ GitHub Actions 镜像<br/>→ 官方 QyroTech PR/Issue"]
    end

    C_WORK -- "push 分支 + Draft PR" --> STATE
    STATE -- "WAITING_GPU_ORACLE" --> G_WORK
    G_WORK -- "LFS NPZ + 回执" --> STATE
    STATE -- "WAITING_NPU_VERIFY" --> A_WORK
    A_WORK -- "g4_npu / g5 / 红队反例" --> STATE
    STATE --> ATOMCI
    ATOMCI -- "READY_FOR_ARBITRATION" --> M_WORK
```

- **AtomGit 是唯一开发主仓与状态总线**：所有协作者与云端 NPU 节点只需 AtomGit 权限。
- **GitHub `GewisLab/*` 单向自动镜像**：由 GitHub Actions `mirror.yml` 同步（`README.en.md` 自动作为 GitHub 默认英文 `README.md`）。
- **官方 `QyroTech/*` PR/Issue 单点发出**：仅 Maintainer 控制面在通过 `G6` + `ci_verified` + `maintainer_hw_verified` 后，按临时 fork 逐字节对齐提交。

## 五阶段状态机与六道机械门禁

| 阶段 | 状态节点 | 门禁 / 关口 | 核心约束 |
|---|---|---|---|
| **① 契约** | `INIT → SPEC_DRAFT → SPEC_ADVERSARIAL → CONTRACT_FROZEN` | **G1** + 对抗关口 #1 | 编号场景 `SC-xx`、必填 `non_claims`、`forbid_silent_fallback: true`、侵入度等级 Tier-0~3 |
| **② 编码** | `CODING → BUILD_COMPAT_CHECK` | **G2** + **G3** | AST 厂商导入防火墙（`upstream/` 禁出现 `torch_npu/triton_ascend/hccl/torchair/acl`）、Git LFS 大文件校验、旧名 `PrimebotTech` 拦截、CPU 构建与单测 |
| **③ 验证** | `WAITING_GPU_ORACLE` / `WAITING_NPU_VERIFY` / `VERIFY_PARITY_PERF → REDTEAM_ADVERSARIAL` | **G4** + **G5** + 对抗关口 #2 | 硬件缺失时诚实挂起（`DEFERRED_NEED_GPU/NPU`）触发接力；区分 `warp_cuda`/`warp_cpu`/`native_mujoco`；热路径隐藏 host-sync 扫描；拒绝 `310P` 与未认证宣称；**单模型硬隔离红队必须提交可执行反例** |
| **④ 裁决** | `READY_FOR_ARBITRATION → DELIVERY_ARBITRATION` | **G6** + 对抗关口 #3 | 双层信任模型（`ci_verified` / `maintainer_hw_verified` / `contributor_hw_reported`）、密钥泄漏扫描、Tier-1 SHA256 对齐 |
| **⑤ 发布** | `DELIVERED_DOWNSTREAM` / `DELIVERED_FULL` / `BLOCKED` | 终态 | 允许诚实进入 `BLOCKED` 并记录恢复断点；PR 评审意见经外部回流触发器回到 `SPEC_DRAFT` |

## 四级非侵入分级

- **Tier-0（默认首选）**：零侵入外挂适配（官方仓 0 改动）。
- **Tier-1（厂商中立上游贡献）**：先落 `upstream/<repo>/`，AST 禁含任何昇腾/厂商引用，逐字节 SHA256 同步到临时 fork 提小 PR。
- **Tier-2（隔离态算子/物理核）**：`ascend/kernels/`、`ascend/physics/`，强制自带 CPU/数学参考实现与 `silent_fallback: false`。
- **Tier-3（受控暂存补丁）**：`patches/*.patch`，附带等价性验证脚本与 A/B 计时，禁脏改官方工作区。

## 快速开始（跨平台零依赖）

```bash
# 1. 安装（零第三方运行时依赖，Python >= 3.10）
pip install -e . --no-build-isolation
# 或者不安装直接跑：PYTHONPATH=src python3 -m qloop --help

# 2. 探测本机能力画像（自动识别 OS/架构/NPU/GPU/Git LFS/权限角色）
qloop profile

# 3. 初始化一个适配闭环
qloop init \
  --repo /path/to/q1-task-bench \
  --target-repo qyro_rl_mjlab \
  --embodiment q1 \
  --workload rl_tracking \
  --tier 2 \
  --title "Q1 PD Controller Triton-Ascend 算子"

# 4. 运行机械门禁 / 查看跨端接力动作
qloop gate --repo /path/to/q1-task-bench --run-id <RUN_ID> --all
qloop relay --repo /path/to/q1-task-bench --run-id <RUN_ID>

# 5. 分阶段汇报 / 生成云端 910B 同步通知 / 安装 Claude Code Skill + Hooks
qloop stage-report --repo /path/to/qyro-ascend --run-id <RUN_ID>
qloop sync-notice --output docs/NPU_SYNC_NOTICE.md
python3 adapters/claude-code/install_claude_code.py --target ~/.claude --project /path/to/qyro-ascend
```

## 目录结构

```text
qyro-ascend-loop/
├── src/qloop/                 # 纯 Python 3 stdlib 内核（零依赖，跨 OS）
│   ├── capabilities.py        # 节点能力探测 (NPU/GPU/CPU/LFS/forge_role)
│   ├── contract.py            # AscendSpec 契约生成与校验
│   ├── receipt.py             # 防篡改 SHA256 门禁回执
│   ├── state_machine.py       # 5 阶段状态机、类型化回退与接力路由
│   ├── yaml_lite.py           # 零依赖 YAML 子集读写器
│   ├── cli.py                 # qloop CLI
│   └── gates/                 # G1 ~ G6 六道机械门禁（本地与 AtomGit CI 共用）
├── registries/                # QyroTech 双平台仓库映射 + Q1/T1 本体 + 5 类负载契约
├── skills/qloop/
│   ├── SKILL.md               # 标准 agentskills.io 总控 Skill
│   └── playbooks/             # 6 份随包懒加载领域手册（含单模型红队攻击清单 A1~A6）
├── agents/                    # 6 个单模型硬隔离角色 Prompt
├── adapters/
│   ├── claude-code/           # Plugin + 4 个跨平台 Python Hooks + 安装器
│   ├── antigravity/           # Mac Mini AutoDL MCP GPU 黄金采数接力 Skill
│   └── atomgit-ci/            # AtomGit 服务端 PR 门禁工作流模板
└── tests/                     # 状态机 / 门禁对抗 / Hook 仿真 / 实仓联调测试
```

## Git LFS 策略

重要的二进制证据（`.npz` 黄金轨迹、`.pt/.onnx/.om` 模型、`.mp4` 验证录像等）通过同仓 **Git LFS** 提交管理；缓存/临时文件严格忽略，避免污染主仓。

## 与已有 `.npu-loop/` 的兼容

本框架直接吸收了 `GewisLab/q1-task-bench/.npu-loop/` 的实战经验（`Ascend910_9382` / `910B` / `CANN 9.2.0` / `RTX 4080 SUPER` 黄金日志、`BLOCKED` 诚实终态与边界检查），将其升级为可跨仓库、跨本体（Q1/T1）、跨负载（RL/世界模型/VLA）、跨操作系统复用的标准工程闭环。

## 许可

Apache-2.0。官方启元机器人资产与仓库（`QyroTech/*`）遵守各自许可，本仓库仅保存元数据映射与契约模板。
