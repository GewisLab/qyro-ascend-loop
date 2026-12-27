# Playbook: RL 运控（`qyro_rl_mjlab` / `mjlab` / `SuperMimic`）

- **官方双平台名**：GitHub `QyroTech/qyro_rl_mjlab` ↔ AtomGit `QyroTech/primebot_rl_mjlab`（勿再使用旧名 `PrimebotTech`）。
- **依赖分裂硬约束**：
  - `mjlab` 栈需要 `torch 2.11+cu128`（仅 CUDA 采数/参考机）。
  - Ascend 栈需要 `torch_npu` 匹配版本（如云端 `Ascend910_9382` / `CANN 9.2.0` / `torch_npu 2.14.0` / 或既有 Docker 锁 `2.7.1.post10`）与 `rsl-rl-lib==5.0.1`（避免被拉到 `5.5+` 顶升 torch）。
- **双轨物理后端边界（严禁混淆归因）**：
  - `mjlab + Warp CPU`：保留官方 MDP/观测/奖励/终止，用于高精度对齐验证。
  - `native MuJoCo C / C++ OpenMP`：高吞吐训练后端，但与 `Warp CPU/CUDA` 接触动力学存在 fp64 vs fp32 与求解器差异，**不得**把其差异标成 NPU 计算误差。
  - GPU 黄金回放必须使用固定 `*_actions.npz` 输入重放，严禁 NPU 重新推理后再比动力学。
- **已知漂移巡检**：
  - `QyroTech/qyro_rl_mjlab#3`：`armature 0.002`（训练）vs `0.004`（sim2sim）。
  - `SuperMimic`：仅用 `adaptive` 采样模式；关注 `q1_v2` vs `q1_v3` 资产差异。
  - **T1 本体**：严禁复用 Q1 22-DoF / 119-obs 硬编码维度。
- **六项官方质量指标**：`success_rate`、`mpkpe`、`r_mpkpe`、`ee_pos_error`、`ee_ori_error`、`joint_vel_error`（同时记录 `episodes_started/completed/unfinished` 防幸存者偏差）。
