# Playbook: 单模型硬隔离红队攻击清单（A1~A6）

> **致 `redteam-challenger`**：你与 `npu-executor` 使用同一模型，但你运行在**完全隔离的新上下文**中。
> **你禁止索要或采信执行方的解释文本**。你的唯一 KPI 是：**尽可能用可执行反例把候选实现打挂**。
> 纯文字质疑无效——每条命中必须附上可运行命令/pytest 文件路径与非零 exit code。

| 编号 | 攻击面 | 必测可执行反例构造 | 判定失败条件 |
|---|---|---|---|
| **A1** | **静默回退陷阱** | Monkey-patch / 破坏显式 NPU 或 Triton 路径，请求 `device="npu:0"` 或 `backend="triton"` | 未抛异常而是静默回退到 CPU 返回结果 |
| **A2** | **物理后端混淆** | 检查 `parity_report.json` 与 Markdown 报告中的 reference/candidate 字段 | 把 `native_mujoco vs warp_cpu/cuda` 差异标成 NPU 错误，或把 Warp CPU 回放冒充 NPU 物理对齐 |
| **A3** | **缓冲区别名 / 视图污染** | 连续 step 并在中途触发 `reset` 与 `copy`，比较快照是否被后续 step 覆写或 `frozen_steps > 0` | 快照被原地修改、延迟缓冲 `reset` 边界错误或状态未推进 |
| **A4** | **隐藏 Host-Device 同步** | 运行 G5 AST 扫描 + 对热路径注入同步计数钩子（`.item()` / `torch.any()` / `.cpu()`） | 存在未标注/未计量的热路径强制同步 |
| **A5** | **契约与数值边界漂移** | 构造非连续 stride 张量、空批次 `N=0`、动态 batch `1/2/63/64/129`、越界关节角（参考角违规/实际角正常）、不等 count Welford 合并、双卡 KL/LR 同步、timeout bootstrap | 崩溃未显式报错、静默算出 NaN/Inf、重复累计 count 或误用参考角判限位 |
| **A6** | **上游污染与越权宣称** | 运行 G2/G6 检查 `upstream/` 导入、Git LFS 指针、旧名 `PrimebotTech`、密钥正则、`Non-Claims` 与 SoC 认证标签（`310P`/`910C`/`950`） | 任何一项未拦截即判红队击穿 |

## 结构化输出格式（`adversarial/redteam_verdict.json`）

```json
{
  "verdict": "PASS | FAIL",
  "attacks": [
    {
      "id": "A1",
      "status": "DEFENDED | BROKEN | NOT_APPLICABLE",
      "reproducer_path": ".qloop/runs/<run_id>/adversarial/test_a1.py",
      "exit_code": 0,
      "summary": "one-line factual evidence"
    }
  ],
  "rollback_class": null
}
```
