# Playbook: Triton-Ascend 与物理算子开发

- **落盘位置**：Tier-2 隔离目录（`ascend/kernels/`、`ascend/physics/`），并在 `PHYSICS_OPERATOR_CATALOG.yaml` 登记。
- **三件套必齐**：
  1. 独立 CPU / MuJoCo 数学参考实现；
  2. Triton-Ascend / NPU 目标实现（`silent_fallback: false`，条件不满足显式抛异常）；
  3. 覆盖 `normal`、`non-contiguous`、`empty batch (N=0)`、`dynamic batch (1/2/63/64/129)`、`extreme/NaN` 的单测。
- **性能归因铁律（G5）**：
  - 报告必须拆解：`pure_kernel_ms`、`api_launch_ms`、`transfer_ms`、`e2e_metric`。
  - 绝不拿 micro-kernel 加速比宣称端到端训练加速。
  - 如某算子（如未融合的 MassMatrix/RNEA）慢于 MuJoCo C，必须在报告中诚实标注「未达关键路径性能」。
- **隐藏同步扫描**：热路径函数禁止裸写 `.item()`、`torch.any()`、`torch.all()`、`.cpu()`、`.numpy()`；确属官方 policy↔CPU sim 显式边界的，加注释 `# qloop: allow-sync(<reason>)` 并单独计量。
- **SoC 认证边界**：默认仅 `910B` 为已测基线；严禁使用 `310P`；未在 `910C`/`950` 实跑前必须标记 `certification_status: "uncertified"`。
