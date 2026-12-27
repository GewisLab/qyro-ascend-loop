# Playbook: 端侧运控与 SDK 契约守护（`mc_framework_q1(_c)` / `qyro-{q1,t1}-sdk` / `GMR`）

- **硬边界**：训练侧昇腾依赖（`torch_npu` / `triton_ascend` / `hccl` / `CANN`）**禁止进入** `mc_framework_*`、`qyro-*-sdk` 和 `GMR`。
- **导出契约验证**：
  - ONNX 三路对账：Torch CPU vs NPU vs ONNXRuntime，覆盖动态 batch `1/2/63/64/129`。
  - 核对关节顺序映射表、观测/动作维度、normalizer 统计量与 action clip 语义（共用 `DeterministicPolicy`）。
  - 检查 50Hz 推理 / 500Hz 控制环延迟预算与 `sim_mujoco_{x86,arm}` 闭环烟雾测试。
- **已知关注点**：
  - `QyroTech/q1-sdk#3`：接口文档关节限位表与 URDF/MJCF 逐关节差异核查。
  - Q1 SDK 构建必须使用系统 Python 3.10（避免 conda Python 3.11/3.12 破坏 `rosidl`）。
