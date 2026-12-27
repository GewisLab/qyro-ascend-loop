from __future__ import annotations

import json
import pathlib

from qloop import cli


def test_cli_end_to_end_and_real_q1_task_bench_dry_run(tmp_path: pathlib.Path, capsys) -> None:
    # 1. Profile
    assert cli.main(["profile"]) == 0
    prof = json.loads(capsys.readouterr().out)
    assert "os_name" in prof and "forge_role" in prof

    # 2. Init + Gate + Relay in temp repo
    assert cli.main(["init", "--repo", str(tmp_path), "--target-repo", "qyro_rl_mjlab", "--title", "Smoke Run"]) == 0
    init_out = json.loads(capsys.readouterr().out)
    run_id = init_out["run_id"]

    assert cli.main(["gate", "--repo", str(tmp_path), "--run-id", run_id, "--gate", "g1", "--gate", "g2"]) == 0
    gates_out = json.loads(capsys.readouterr().out)
    assert all(g["status"] == "PASS" for g in gates_out)

    assert cli.main(["verify-receipts", "--repo", str(tmp_path), "--run-id", run_id]) == 0
    assert json.loads(capsys.readouterr().out)["g1"]["valid"] is True

    assert cli.main(["relay", "--repo", str(tmp_path), "--run-id", run_id]) == 0
    relay_out = json.loads(capsys.readouterr().out)
    assert pathlib.Path(relay_out["ticket_path"]).exists()

    # 3. Live non-mutating G2/G4 dry-run against real q1-task-bench (if present locally)
    q1 = pathlib.Path("/Users/imakemacmini/q1-task-bench")
    if q1.exists():
        rc = cli.main(["gate", "--repo", str(q1), "--gate", "g2", "--gate", "g4"])
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        g2 = next(x for x in out if x["gate_id"] == "g2")
        assert g2["status"] == "PASS", g2["errors"]
