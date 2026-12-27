from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import qloop
from qloop import cli
from qloop.capabilities import NodeProfile
from qloop.contract import build_default_contract, save_contract
from qloop.gates import run_gate
from qloop.receipt import file_sha256, make_receipt, save_receipt

ROOT = pathlib.Path(__file__).resolve().parents[1]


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


def test_version_remains_0_1_0() -> None:
    assert qloop.__version__ == "0.1.0"
    assert 'version = "0.1.0"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    plugin = json.loads((ROOT / "adapters" / "claude-code" / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert plugin["version"] == "0.1.0"


def test_playbooks_bundled_inside_skill_dir_and_no_broken_refs() -> None:
    pb_dir = ROOT / "skills" / "qloop" / "playbooks"
    assert pb_dir.is_dir()
    assert len(list(pb_dir.glob("*.md"))) == 7
    assert not (ROOT / "skills" / "playbooks").exists()
    for md in [ROOT / "skills" / "qloop" / "SKILL.md", *(ROOT / "agents").glob("*.md")]:
        txt = md.read_text(encoding="utf-8")
        assert "skills/playbooks/" not in txt, f"Broken playbook ref in {md}"


def test_installer_project_hooks_idempotent(tmp_path: pathlib.Path) -> None:
    claude_dir = tmp_path / ".claude-home"
    proj_dir = tmp_path / "my-repo"
    proj_dir.mkdir()
    settings = proj_dir / ".claude" / "settings.local.json"
    settings.parent.mkdir(parents=True)
    # Seed an existing unrelated hook to verify non-destructive merge
    settings.write_text(
        json.dumps({"hooks": {"PreToolUse": [{"matcher": "Glob", "hooks": [{"type": "command", "command": "echo hi"}]}]}}),
        encoding="utf-8",
    )

    installer = ROOT / "adapters" / "claude-code" / "install_claude_code.py"
    p1 = subprocess.run(
        [sys.executable, str(installer), "--target", str(claude_dir), "--project", str(proj_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p1.returncode == 0, p1.stderr
    assert (claude_dir / "skills" / "qloop" / "playbooks" / "redteam-attack-playbook.md").exists()

    data1 = json.loads(settings.read_text(encoding="utf-8"))
    assert len(data1["hooks"]["PreToolUse"]) == 3  # 1 existing + 2 Q-Loop
    assert len(data1["hooks"]["SubagentStop"]) == 1
    assert len(data1["hooks"]["Stop"]) == 1

    # Re-run to verify idempotency (no duplicates added)
    p2 = subprocess.run(
        [sys.executable, str(installer), "--target", str(claude_dir), "--project", str(proj_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p2.returncode == 0, p2.stderr
    assert "merged 0 hook entry(s)" in p2.stdout
    data2 = json.loads(settings.read_text(encoding="utf-8"))
    assert len(data2["hooks"]["PreToolUse"]) == 3


def test_g4_executes_parity_commands_and_writes_npu_evidence(tmp_path: pathlib.Path) -> None:
    _git_init(tmp_path)
    rdir = tmp_path / ".qloop" / "runs" / "p1"
    rdir.mkdir(parents=True)
    art = tmp_path / "golden.npz"
    art.write_bytes(b"golden")
    (rdir / "artifact_manifest.json").write_text(
        json.dumps({"artifacts": [{"path": "golden.npz", "sha256": file_sha256(art)}]}),
        encoding="utf-8",
    )
    c = build_default_contract(run_id="p1", title="ParityCmd", target_repo="qyro_rl_mjlab", tier=2)
    c["parity_commands"] = [f"{sys.executable} -c 'print(123)'"]
    save_contract(rdir, c)

    npu_node = _node(has_npu=True, npu_soc="Ascend910_9382", npu_family="910B")
    res_ok = run_gate("g4", repo_root=tmp_path, run_dir=rdir, node=npu_node)
    assert res_ok.status == "PASS", res_ok.errors
    ev = json.loads((rdir / "npu_parity_evidence.json").read_text(encoding="utf-8"))
    assert ev["status"] == "PASS" and ev["soc"] == "Ascend910_9382"

    # Failing parity command fails G4
    c["parity_commands"] = [f"{sys.executable} -c 'raise SystemExit(3)'"]
    save_contract(rdir, c)
    res_fail = run_gate("g4", repo_root=tmp_path, run_dir=rdir, node=npu_node)
    assert res_fail.status == "FAIL" and "rc=3" in res_fail.errors[0]


def test_bundle_pr_generates_manifest_and_passes_g6(tmp_path: pathlib.Path, capsys) -> None:
    _git_init(tmp_path)
    up = tmp_path / "upstream" / "primebot_rl_mjlab" / "src"
    up.mkdir(parents=True)
    (up / "device_plan.py").write_text("VALUE = 1\n", encoding="utf-8")

    assert cli.main(["init", "--repo", str(tmp_path), "--target-repo", "qyro_rl_mjlab", "--tier", "1", "--title", "Neutral Bundle"]) == 0
    run_id = json.loads(capsys.readouterr().out)["run_id"]
    rdir = tmp_path / ".qloop" / "runs" / run_id

    n = _node()
    for gid in ("g1", "g2", "g3"):
        save_receipt(rdir, make_receipt(gate_id=gid, status="PASS", trust_level="ci_verified", repo_root=tmp_path, node=n, checks=[]))

    assert cli.main(["bundle-pr", "--repo", str(tmp_path), "--run-id", run_id, "--upstream-dir", "upstream/primebot_rl_mjlab"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["files_hashed"] == 1
    assert pathlib.Path(out["manifest_path"]).exists()
    draft = pathlib.Path(out["pr_draft_path"]).read_text(encoding="utf-8")
    assert "## Scope and Non-Claims" in draft
    assert "upstream/primebot_rl_mjlab/src/device_plan.py" in draft

    g6 = run_gate("g6", repo_root=tmp_path, run_dir=rdir, node=n, trust_level="ci_verified")
    assert g6.status == "PASS", g6.errors
