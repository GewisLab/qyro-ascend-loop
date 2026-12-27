# qyro-ascend-loop (Q-Loop)

A **federated, Git-native, single-model adversarial & deterministic-gate engineering loop** for adapting the **QyroTech robotics stack** (Q1 / T1 / RL locomotion / world models / VLA / Triton-Ascend kernels / simulation) from NVIDIA GPU to Huawei Ascend NPU.

> **Core design**: Zero-dependency Python 3 stdlib kernel (identical behavior across Windows, macOS, x86_64 Linux, and ARM64 Ascend 910B) + standard `agentskills.io` Skills + 3 thin adapters (Claude Code / Antigravity AutoDL MCP / AtomGit CI) + in-repo Git LFS for important binary artifacts.

*(AtomGit primary: `https://atomgit.com/GewisLab/qyro-ascend-loop` — Chinese original preserved as `README.zh.md` on the GitHub mirror.)*

## Federated Relay Architecture

Instead of assuming a single orchestrator has SSH access to every machine, **AtomGit PR branches act as the single state bus and evidence ledger**:

1. **Heterogeneous Contributors (Windows / CPU / pure GPU / pure NPU)** — AtomGit-only permissions; draft contracts (`AscendSpec`), implement code, run reachable gates, and push PR branches.
2. **GPU Oracle Nodes (Mac Mini Antigravity + AutoDL MCP or pure-GPU contributors)** — fulfill `WAITING_GPU_ORACLE` requests, store golden `.npz` replay traces via Git LFS, and commit `g4_gpu.json` with SHA256 verification.
3. **Cloud Ascend NPU Nodes (910B running Claude Code + Skill)** — AtomGit-only credentials; implement Triton-Ascend kernels, run `G4-NPU` & `G5` attribution, and execute **isolated single-model red-team falsification (Gate #2)** producing executable counterexamples.
4. **Maintainer Control Plane (Mac Mini)** — executes final evidence-only arbitration (Gate #3), merges AtomGit `main`, syncs GitHub mirrors via GitHub Actions, and opens byte-identical minimal PRs against official `QyroTech/*` repos.

## Five-Phase State Machine & Six Mechanical Gates

- **G1 (`g1_contract`)**: Validates numbered scenarios (`SC-xx`), mandatory `non_claims`, `forbid_silent_fallback: true`, invasiveness tier `0..3`, traceability, and registry IDs.
- **G2 (`g2_invasion_compat`)**: Enforces `allowed_globs`/`readonly_paths`, **AST vendor-import firewall** (blocks `torch_npu`/`triton_ascend`/`hccl`/`torchair`/`acl` under `upstream/`), Git LFS enforcement for large binaries, dependency-lock sanity, and stale `PrimebotTech` reference detection.
- **G3 (`g3_static_build`)**: Python AST syntax checks and CPU-only test execution.
- **G4 (`g4_oracle_parity`)**: Returns honest `DEFERRED_NEED_GPU` / `DEFERRED_NEED_NPU` when hardware is absent (no faking PASS), verifies artifact SHA256 & detects un-pulled Git LFS pointers, enforces backend attribution separation (`warp_cuda` / `warp_cpu` / `native_mujoco`), and integrates with `q1-task-bench` tools when present.
- **G5 (`g5_perf_attribution`)**: AST scanner for hidden host-device syncs (`.item()`, `torch.any()`, `torch.all()`, `.cpu()`, `.numpy()`) in hot paths; validates decomposed perf reports (`pure_kernel_ms`, `api_launch_ms`, `transfer_ms`, `e2e_metric`, `soc`, `certification_status`); rejects `310P` and marks untested `910C/950` as `uncertified`.
- **G6 (`g6_upstream_delivery`)**: Verifies receipt chain integrity, enforces the **two-tier trust model** (`ci_verified` / `maintainer_hw_verified` vs `contributor_hw_reported`), checks Tier-1 SHA256 byte-identity, scans for secret leaks, verifies `## Scope and Non-Claims`, and guards GitHub/upstream submission behind `forge_role == maintainer_dual_forge`.

## Quickstart

```bash
pip install -e . --no-build-isolation
qloop profile
qloop init --repo /path/to/q1-task-bench --target-repo qyro_rl_mjlab --embodiment q1 --workload rl_tracking --tier 2 --title "Q1 PD Controller Triton kernel"
qloop gate --repo /path/to/q1-task-bench --run-id <RUN_ID> --all
qloop relay --repo /path/to/q1-task-bench --run-id <RUN_ID>
python3 adapters/claude-code/install_claude_code.py --target ~/.claude
```

## License

Apache-2.0.
