from __future__ import annotations

import json
import pathlib
import subprocess

import qloop
from qloop import cli
from qloop.capabilities import NodeProfile
from qloop.contract import build_default_contract, save_contract
from qloop.gates import run_gate
from qloop.receipt import file_sha256, make_receipt, save_receipt


def _git_init(repo: pathlib.Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    (repo / "README.md").write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def _node(**overrides) -> NodeProfile:
    base = dict(
        os_name="Linux",
        arch="aarch64",
        python_version="3.12.0",
        cpu_count=8,
        has_git=True,
        has_git_lfs=True,
        has_pytest=True,
        has_npu=False,
        npu_soc=None,
        npu_family=None,
        npu_allowed=True,
        has_torch_npu=False,
        has_triton_ascend=False,
        has_gpu=False,
        gpu_name=None,
        has_cuda=False,
        has_autodl_mcp=False,
        has_mujoco=False,
        forge_role="maintainer_dual_forge",
    )
    base.update(overrides)
    return NodeProfile(**base)


def test_golden_pack_cache_hit_and_anti_overfitting(tmp_path: pathlib.Path) -> None:
    _git_init(tmp_path)
    sha = "abc1234"
    pack_dir = tmp_path / "golden_packs" / "q1" / sha
    pack_dir.mkdir(parents=True)
    art = pack_dir / "replay.npz"
    art.write_bytes(b"real-golden")
    art_sha = file_sha256(art)

    rdir = tmp_path / ".qloop" / "runs" / "gp1"
    rdir.mkdir(parents=True)
    c = build_default_contract(run_id="gp1", title="GP", target_repo="qyro_rl_mjlab", upstream_sha=sha, tier=2)
    c["golden_oracle"]["strict_multi_dim"] = True
    save_contract(rdir, c)

    # 1. Reject full_rl_training manifest
    (pack_dir / "manifest.json").write_text(
        json.dumps(
            {
                "generated_via": "full_rl_training",
                "dimensions": ["D1_op_isolated"],
                "motions": ["q1_getUp"],
                "artifacts": [{"path": f"golden_packs/q1/{sha}/replay.npz", "sha256": art_sha}],
            }
        ),
        encoding="utf-8",
    )
    r_bad = run_gate("g4", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert r_bad.status == "FAIL"
    joined = "\n".join(r_bad.errors)
    assert "full_rl_training" in joined
    assert "missing required dimensions" in joined
    assert "single-motion overfitting" in joined

    # 2. Full 6D deterministic pack -> cache hit skips DEFERRED_NEED_GPU, only defers NPU
    (pack_dir / "manifest.json").write_text(
        json.dumps(
            {
                "generated_via": "deterministic_golden_capture",
                "dimensions": [
                    "D1_op_isolated",
                    "D2_short_update",
                    "D3_physics_multi_regime",
                    "D4_cross_motion_ood",
                    "D5_export_and_sim2sim",
                    "D6_invariants_and_faults",
                ],
                "motions": ["q1_getUp", "q1_lie", "script_perturbation"],
                "artifacts": [{"path": f"golden_packs/q1/{sha}/replay.npz", "sha256": art_sha}],
            }
        ),
        encoding="utf-8",
    )
    r_hit = run_gate("g4", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert r_hit.status == "DEFERRED_NEED_NPU"  # GPU oracle skipped via GoldenPack cache!
    assert any(ch.get("source") == "golden_pack_cache" for ch in r_hit.checks)


def test_stage_report_and_sync_notice_cli(tmp_path: pathlib.Path, capsys) -> None:
    _git_init(tmp_path)
    assert qloop.__version__ == "0.1.0"
    assert cli.main(["init", "--repo", str(tmp_path), "--target-repo", "qyro_rl_mjlab", "--stage-id", "S1", "--title", "Stage One"]) == 0
    run_id = json.loads(capsys.readouterr().out)["run_id"]
    rdir = tmp_path / ".qloop" / "runs" / run_id
    save_receipt(rdir, make_receipt(gate_id="g1", status="PASS", trust_level="ci_verified", repo_root=tmp_path, node=_node(), checks=[]))

    assert cli.main(["stage-report", "--repo", str(tmp_path), "--run-id", run_id, "--next-embodiment", "t1", "--next-title", "T1 Spec"]) == 0
    meta = json.loads(capsys.readouterr().out)
    txt = pathlib.Path(meta["report_path"]).read_text(encoding="utf-8")
    assert "## 1. 上一轮 Loop 完成摘要" in txt
    assert "## 2. 遗留缺口与阻塞归因" in txt
    assert "## 3. 下一轮 Loop 建议方案" in txt
    assert f"--parent-run {run_id}" in txt
    assert "--embodiment t1" in txt

    notice_file = tmp_path / "NPU_SYNC_NOTICE.md"
    assert cli.main(["sync-notice", "--output", str(notice_file)]) == 0
    capsys.readouterr()
    notice = notice_file.read_text(encoding="utf-8")
    assert "qyro-ascend.git" in notice
    assert "qyro-env.git" in notice
    assert "qyro-ascend-loop.git" in notice
    assert "0.1.0" in notice
