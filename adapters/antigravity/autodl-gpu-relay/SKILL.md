---
name: qloop-autodl-gpu-relay
description: "Mac Mini Antigravity skill that fulfills WAITING_GPU_ORACLE AtomGit PRs by running official GPU golden logging on AutoDL via autodl MCP, committing golden NPZ via Git LFS + g4_gpu.json, and releasing the instance automatically."
---

# Antigravity AutoDL GPU 黄金采数接力 Skill（Mac Mini 控制面专用）

当某个 AtomGit PR / Q-Loop Run 停留在 `WAITING_GPU_ORACLE` 时，本 Skill 在 Mac Mini 的 **Antigravity** 中通过 `autodl` MCP 自动完成「选卡 → 开机 → 采数 → 拉回 → Git LFS 提交 AtomGit → 关机释放」。

## 前置检查

1. 确认本机环境变量：`QLOOP_FORGE_ROLE=maintainer`、`QLOOP_AUTODL_MCP=1`。
2. `git lfs install` 已就绪。
3. 读取目标 PR 分支的 `.qloop/runs/<RUN_ID>/contract.yaml` 与 `relay_ticket.md`，确认 `upstream_sha`、`seed`、`embodiment`、`workload`。

## 自动化执行流程

1. **查库存选卡**：调用 `autodl_gpu_stock` 选择性价比最高的 CUDA 12.8 兼容卡（如 RTX 4090 / 4080S）。
2. **创建实例**：调用 `autodl_create_instance` 启动目标镜像（记录 `instance_uuid`）。
3. **强制 `try/finally` 释放保护**：无论采数成功或失败，最终必须调用 `autodl_release_instance` 释放实例，避免空转计费。
4. **运行官方采数脚本**：调用 `autodl_run` 检出锁定的 `upstream_sha`，运行官方黄金日志采集（如 `q1-task-bench/benchmark/gpu_precision.py`），生成 `20/100/500` 步 `.npz` 与 `replay_tensors.npz`。
5. **拉回并校验证据**：调用 `autodl_download` 下载到本地对应目录，计算 SHA256 写入 `.qloop/runs/<RUN_ID>/artifact_manifest.json`（标明实际 GPU 型号，**严禁把 4080S 标成 4090D**）。
6. **Git LFS 入仓并回写回执**：
   - 确认 `.gitattributes` 已将大 `.npz` 跟踪为 Git LFS。
   - 运行 `qloop gate --repo . --run-id <RUN_ID> --gate g4 --trust-level maintainer_hw_verified`。
   - 推送分支回 **AtomGit PR**（不推 GitHub）。
   - 若下一步需要 NPU，执行 `qloop transition --to WAITING_NPU_VERIFY` 并 `qloop relay`，在 PR 评论区贴出新的 `relay_ticket.md` 交棒云端 910B Claude Code。
