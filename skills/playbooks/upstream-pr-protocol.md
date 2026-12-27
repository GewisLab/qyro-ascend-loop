# Playbook: 双平台维护与官方 `QyroTech/*` PR 协议

## 1. 仓库流向（严格单向）

1. 所有开发、分支、Draft PR、黄金 NPZ（Git LFS）先落 **AtomGit `GewisLab/*`**。
2. GitHub `GewisLab/*` 由 GitHub Actions `mirror.yml` 定期或手动单向同步（`README.en.md` 自动转为默认 `README.md`，中文存 `README.zh.md`）。
3. **非 Maintainer 节点禁止直接向 GitHub 或 `QyroTech/*` push/pr**。

## 2. 官方 `QyroTech/*` 小 PR 提交协议（仅 Maintainer 控制面）

1. **先 Issue 后 PR**：架构/接口变动必须先关联前置 Issue（如 `QyroTech/qyro_rl_mjlab#1`）。
2. **临时 Fork + 逐字节 SHA256**：从 `upstream/<repo>/` 原样复制到临时 fork 分支，生成 `upstream_sha256_manifest.json` 并通过 `G2`（AST 零厂商依赖）与 `G6`。
3. **信任等级门槛**：所有必需回执必须为 `ci_verified` 或 `maintainer_hw_verified`；严禁拿未复现的 `contributor_hw_reported` 宣称官方精度结论。
4. **强制 `## Scope and Non-Claims`**：PR 正文必须同时列出「包含项（Included）」与「明确不宣称项（Not included / Not claimed）」。
5. **人工确认门**：发出 `gh pr create` 或 `git push` 到官方上游 fork 前，必须停下等待用户确认。
6. **Outer Loop 0（评审意见回流）**：官方维护者提出修改意见时，执行 `qloop rollback --failure-class PR_REVIEW_FEEDBACK` 回到 `SPEC_DRAFT` 重新走闭环。
