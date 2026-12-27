# Playbook: 世界模型与 VLA（`PrimeSim` / `SG2Dex` / `steerumi`）

- **`PrimeSim`（动作条件多视角视频世界模型）**：
  - 路线：纯 PyTorch/`torch_npu` + `npu_fusion_attention` + 必要时 Triton-Ascend 融合 RoPE/Norm。
  - 对账真值：固定初始帧 + 固定 Prompt + 固定动作轨迹 + 固定噪声种子 → 分层激活余弦相似度、多视角视频 PSNR/SSIM、动作响应一致性。
  - 风险：BF16/FP16 下扩散去噪步溢出（必须查 NaN/Inf）；多卡序列并行/TP 走 HCCL。
- **`SG2Dex`（openpi π₀ / π₀.₅ Flow Matching VLA）**：
  - **跳过 JAX/XLA-NPU 路径**，锁定 PyTorch 路径。
  - 对账真值：冻结视觉帧 + 语言 + 本体状态 → action chunk MSE / MaxAbs / flow-matching 去噪步长误差。
- **`steerumi`（云端推理 + 边缘 OOD + 在线 DAgger 后训练）**：
  - 重点对齐云端 NPU 推理 P50/P99 延迟与边缘 OOD 检测阈值，避免精度微漂触发误报警或漏接管。
