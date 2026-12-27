# qyro-ascend-loop 仓库约束

- 内核 `src/qloop/` 与 Hook 必须保持 **纯 Python 3.10+ 标准库**，零外部运行时依赖，确保 Windows / macOS / x86_64 Linux / ARM64 昇腾 910B 行为一致。
- **AtomGit 是唯一主仓**；GitHub 仅通过 Actions 镜像；非 Maintainer 节点禁止配置或使用 GitHub 凭证。
- 修改前先核实；未获明确证据不得宣称全链路对齐、性能倍数或已认证 SoC。
- 官方 `QyroTech/*` 仓库仅通过临时 fork + Tier-1 逐字节 SHA256 校验提交，严禁在 `upstream/` 渗入任何 `torch_npu`/`triton_ascend`/`hccl`/`torchair`/`acl` 导入。
- 重要大文件（`.npz`/`.pt`/`.onnx`/`.om`/`.mp4`）同仓走 Git LFS；临时产物与缓存不入仓。
