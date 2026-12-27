# Playbook: 极简 GPU · 多维度冻结黄金包（Minimal-GPU Multi-Dimensional Golden Oracle）

> **核心原则**：**GPU 不跑全量训练来对齐精度！** 强化学习长程训练含随机扰动、耗时烧钱、且容易把「单动作偶然收敛」误当成「全链路对齐」。
> 每个锁定的 `(target_repo, embodiment, upstream_sha)` 只需在 GPU 上 **一次性采集 ~5–15 分钟** 的冻结黄金包 `GoldenPack`（Git LFS 存放在 `golden_packs/<embodiment>/<upstream_sha>/`），此后云端 910B 无限次离线复用，**零重复烧卡**。

## 六个正交验证维度（防止「只在当前内容对齐」）

| 维度 | 内容 | 为什么必须有 |
|---|---|---|
| **`D1_op_isolated`** | reset 态 + 108+ 非 reset 采样态 + 极端输入（高速、关节限位边界、非连续 stride、`N=0`、动态 batch `1/2/63/64/129`） | 抓出只在 reset 或默认 shape 才通过的假对齐 |
| **`D2_short_update`** | 固定初始 checkpoint + 固定 rollout buffer + 固定 seed，执行 **3–5 步确定性 PPO/训练更新**（逐层梯度、loss、参数 delta、Welford normalizer、KL/LR 同步） | **用 3–5 步确定性更新替代 30,000 iter GPU 训练**，既严谨又省 99% GPU 时间 |
| **`D3_physics_multi_regime`** | 20/100/500 步轨迹，覆盖 4 种控制激励：`zero_action`、`script_sine`、`policy_nominal`、`adversarial_perturbation`（严格区分 `warp_cuda` / `warp_cpu` / `native_mujoco`） | 覆盖无接触、正常接触、冲击与极限姿态，严禁混淆物理后端归因 |
| **`D4_cross_motion_ood`** | **至少 `>= 3` 条不同动作/场景**（如起身、躺下、闪身/动态步行或 OOD 脚本激励） | 强约束**反单动作过拟合** |
| **`D5_export_and_sim2sim`** | Torch CPU vs NPU vs ONNX（CPU/NPU provider）动态 batch 对账 + 关节顺序/clip 语义一致 | 保证导出链与真机 50Hz/500Hz 部署语义不分裂 |
| **`D6_invariants_and_faults`** | 物理不变量（质量矩阵对称正定、四元数单位范数、能量/约束界）、`silent_fallback=false` 故障注入、`frozen_steps == 0` | 不依赖参考硬件也能抓出静默回退和数值崩坏 |

## `golden_packs/<embodiment>/<upstream_sha>/manifest.json` 规范

```json
{
  "schema_version": "qloop-golden-pack-v1",
  "embodiment": "q1",
  "target_repo": "qyro_rl_mjlab",
  "upstream_sha": "c03c9c76358d2a75c425200f4cef80fd4f02e8a6",
  "gpu_model": "NVIDIA GeForce RTX 4080 SUPER",
  "generated_via": "deterministic_golden_capture",
  "dimensions": [
    "D1_op_isolated",
    "D2_short_update",
    "D3_physics_multi_regime",
    "D4_cross_motion_ood",
    "D5_export_and_sim2sim",
    "D6_invariants_and_faults"
  ],
  "motions": ["q1_getUp", "q1_lie", "script_perturbation"],
  "artifacts": [
    {"path": "golden_packs/q1/c03c9c76.../replay_tensors.npz", "sha256": "..."}
  ]
}
```

## 门禁硬规则（G4）
1. **缓存命中即跳过 GPU 等待**：若 `golden_packs/<embodiment>/<upstream_sha>/manifest.json` 存在且 SHA256/LFS 校验通过，直接视为 GPU 黄金真值就绪，**不再进入 `WAITING_GPU_ORACLE`**。
2. **禁止全量训练替代黄金采数**：若 `forbid_full_gpu_training: true` 且 manifest 标记 `generated_via: "full_rl_training"`，`G4` 直接拒绝。
3. **防单场景过拟合**：若声明了 `dimensions` / `motions` 且缺失必需维度或 `len(motions) < min_cross_motion_count`（默认 `3`），`strict_multi_dim: true` 时直接 `FAIL`，否则给出强警告。
