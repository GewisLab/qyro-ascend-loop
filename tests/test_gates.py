from __future__ import annotations

import json
import pathlib
import subprocess

from qloop.capabilities import NodeProfile
from qloop.contract import build_default_contract, save_contract
from qloop.gates import run_gate
from qloop.receipt import file_sha256, make_receipt, save_receipt, verify_receipt


def _git_init(repo: pathlib.Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    (repo / "README.md").write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def _node(**overrides) -> NodeProfile:
    base = dict(
        os_name="Darwin",
        arch="arm64",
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
        forge_role="contributor_atomgit_only",
    )
    base.update(overrides)
    return NodeProfile(**base)


def test_g1_contract_pass_and_fail(tmp_path: pathlib.Path) -> None:
    _git_init(tmp_path)
    rdir = tmp_path / ".qloop" / "runs" / "r1"
    rdir.mkdir(parents=True)
    c = build_default_contract(run_id="r1", title="Valid", target_repo="qyro_rl_mjlab", tier=1)
    save_contract(rdir, c)
    assert run_gate("g1", repo_root=tmp_path, run_dir=rdir, node=_node()).status == "PASS"

    c["non_claims"] = []
    c["device_plan"]["forbid_silent_fallback"] = False
    save_contract(rdir, c)
    res = run_gate("g1", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert res.status == "FAIL"
    assert any("non_claims" in e for e in res.errors)
    assert any("forbid_silent_fallback" in e for e in res.errors)


def test_g2_blocks_vendor_import_stale_name_and_unlfs_binary(tmp_path: pathlib.Path) -> None:
    _git_init(tmp_path)
    rdir = tmp_path / ".qloop" / "runs" / "r2"
    rdir.mkdir(parents=True)
    c = build_default_contract(run_id="r2", title="T", target_repo="qyro_rl_mjlab", tier=1)
    c["allowed_globs"] = ["upstream/**", "docs/**", "reports/**", ".qloop/**"]
    save_contract(rdir, c)

    # 1. Leak torch_npu into upstream/
    up = tmp_path / "upstream" / "bad.py"
    up.parent.mkdir(parents=True)
    up.write_text("import torch_npu\n", encoding="utf-8")

    # 2. Stale PrimebotTech reference
    doc = tmp_path / "docs" / "note.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("https://atomgit.com/PrimebotTech/mjlab.git\n", encoding="utf-8")

    # 3. Large >2MB binary without LFS
    big = tmp_path / "reports" / "big.npz"
    big.parent.mkdir(parents=True)
    big.write_bytes(b"0" * (2 * 1024 * 1024 + 1024))

    res = run_gate("g2", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert res.status == "FAIL"
    joined = "\n".join(res.errors)
    assert "torch_npu" in joined
    assert "PrimebotTech" in joined
    assert "Git LFS" in joined

    # Now fix all three (enable LFS attribute for *.npz, remove vendor import, fix URL)
    # Include `from dataclasses import dataclass` to regression-test against `acl` substring false positives.
    up.write_text("from dataclasses import dataclass\n\ndef add(a, b):\n    return a + b\n", encoding="utf-8")
    doc.write_text("https://atomgit.com/QyroTech/mjlab.git\n", encoding="utf-8")
    (tmp_path / ".gitattributes").write_text("*.npz filter=lfs diff=lfs merge=lfs -text\n", encoding="utf-8")
    c["allowed_globs"].append(".gitattributes")
    save_contract(rdir, c)

    res2 = run_gate("g2", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert res2.status == "PASS", res2.errors


def test_g4_honest_deferral_lfs_pointer_and_backend_confusion(tmp_path: pathlib.Path) -> None:
    _git_init(tmp_path)
    rdir = tmp_path / ".qloop" / "runs" / "r4"
    rdir.mkdir(parents=True)
    c = build_default_contract(run_id="r4", title="Oracle", target_repo="qyro_rl_mjlab", tier=2)
    save_contract(rdir, c)

    # Without GPU or manifest -> DEFERRED_NEED_GPU
    r_gpu = run_gate("g4", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert r_gpu.status == "DEFERRED_NEED_GPU"

    # Un-pulled Git LFS pointer -> FAIL
    art = tmp_path / "golden.npz"
    art.write_text(
        "version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 12345\n",
        encoding="utf-8",
    )
    (rdir / "artifact_manifest.json").write_text(
        json.dumps({"artifacts": [{"path": "golden.npz", "sha256": "abc"}]}),
        encoding="utf-8",
    )
    r_ptr = run_gate("g4", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert r_ptr.status == "FAIL" and "LFS pointer" in r_ptr.errors[0]

    # Real artifact + valid SHA256 + no NPU -> DEFERRED_NEED_NPU
    art.write_bytes(b"real-npz-content")
    (rdir / "artifact_manifest.json").write_text(
        json.dumps({"artifacts": [{"path": "golden.npz", "sha256": file_sha256(art)}]}),
        encoding="utf-8",
    )
    r_npu = run_gate("g4", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert r_npu.status == "DEFERRED_NEED_NPU"

    # Backend attribution conflation -> FAIL
    (rdir / "parity_report.json").write_text(
        json.dumps({"overall_pass": True, "reference_backend": "warp_cpu", "candidate_backend": "native_mujoco"}),
        encoding="utf-8",
    )
    r_conf = run_gate("g4", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert r_conf.status == "FAIL" and "Invalid attribution" in r_conf.errors[0]

    # Forbidden 310P -> FAIL
    (rdir / "parity_report.json").unlink()
    r_310 = run_gate(
        "g4",
        repo_root=tmp_path,
        run_dir=rdir,
        node=_node(has_npu=True, npu_soc="Ascend310P3", npu_family="310P", npu_allowed=False),
    )
    assert r_310.status == "FAIL" and "Forbidden NPU" in r_310.errors[0]


def test_g5_sync_scanner_and_soc_cert_guard(tmp_path: pathlib.Path) -> None:
    _git_init(tmp_path)
    rdir = tmp_path / ".qloop" / "runs" / "r5"
    rdir.mkdir(parents=True)
    c = build_default_contract(run_id="r5", title="Perf", target_repo="qyro_rl_mjlab", tier=2)
    save_contract(rdir, c)

    hot = tmp_path / "ascend" / "src" / "buf.py"
    hot.parent.mkdir(parents=True)
    hot.write_text("import torch\ndef append(x):\n    if torch.any(x == 0):\n        return x.item()\n", encoding="utf-8")

    res = run_gate("g5", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert res.status == "FAIL" and "torch.any()" in res.errors[0]

    # Explicit annotation + uncertified 910C rejected if claiming certified
    hot.write_text(
        "import torch\ndef append(x):\n    if torch.any(x == 0):  # qloop: allow-sync(explicit boundary)\n        return x\n",
        encoding="utf-8",
    )
    (rdir / "perf_report.json").write_text(
        json.dumps(
            {
                "pure_kernel_ms": 0.1,
                "api_launch_ms": 0.05,
                "transfer_ms": 0.02,
                "e2e_metric": 1000,
                "soc": "Ascend910C",
                "certification_status": "certified",
            }
        ),
        encoding="utf-8",
    )
    res2 = run_gate("g5", repo_root=tmp_path, run_dir=rdir, node=_node())
    assert res2.status == "FAIL" and "uncertified" in res2.errors[0]

    # Properly marked uncertified -> PASS
    perf = json.loads((rdir / "perf_report.json").read_text(encoding="utf-8"))
    perf["certification_status"] = "uncertified"
    (rdir / "perf_report.json").write_text(json.dumps(perf), encoding="utf-8")
    assert run_gate("g5", repo_root=tmp_path, run_dir=rdir, node=_node()).status == "PASS"


def test_g6_trust_model_non_claims_and_secret_scan(tmp_path: pathlib.Path) -> None:
    _git_init(tmp_path)
    rdir = tmp_path / ".qloop" / "runs" / "r6"
    rdir.mkdir(parents=True)
    c = build_default_contract(run_id="r6", title="PR", target_repo="qyro_rl_mjlab", tier=1)
    save_contract(rdir, c)
    n = _node(forge_role="maintainer_dual_forge")
    for gid in ("g1", "g2", "g3"):
        rec = make_receipt(
            gate_id=gid, status="PASS", trust_level="contributor_hw_reported", repo_root=tmp_path, node=n, checks=[]
        )
        save_receipt(rdir, rec)
    (rdir / "pr_draft.md").write_text("just a PR with gho_1234567890abcdefghij123456\n", encoding="utf-8")

    res = run_gate("g6", repo_root=tmp_path, run_dir=rdir, node=n)
    assert res.status == "FAIL"
    joined = "\n".join(res.errors)
    assert "contributor_hw_reported" in joined
    assert "Non-Claims" in joined
    assert "secret" in joined.lower()

    # Upgrade to ci_verified + clean PR draft with Non-Claims -> PASS
    for gid in ("g1", "g2", "g3"):
        rec = make_receipt(gate_id=gid, status="PASS", trust_level="ci_verified", repo_root=tmp_path, node=n, checks=[])
        save_receipt(rdir, rec)
        ok, _ = verify_receipt(json.loads((rdir / "receipts" / f"{gid}.json").read_text(encoding="utf-8")))
        assert ok
    (rdir / "pr_draft.md").write_text("## Scope and Non-Claims\n- Does not claim full NPU physics.\n", encoding="utf-8")
    assert run_gate("g6", repo_root=tmp_path, run_dir=rdir, node=n).status == "PASS"
