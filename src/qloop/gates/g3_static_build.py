"""G3: Python AST syntax verification and CPU-only unit/contract tests."""

from __future__ import annotations

import ast
import pathlib
import shlex
import subprocess
import sys
from typing import Any

from ..capabilities import NodeProfile
from ..receipt import Receipt, make_receipt
from .common import git_changed_files


def run(
    repo_root: pathlib.Path,
    run_dir: pathlib.Path | None,
    contract: dict[str, Any] | None,
    node: NodeProfile,
    trust_level: str,
) -> Receipt:
    checks: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []

    changed_py = [f for f in git_changed_files(repo_root) if f.endswith(".py") and (repo_root / f).exists()]
    syntax_errs: list[str] = []
    for rel in changed_py:
        fp = repo_root / rel
        try:
            ast.parse(fp.read_text(encoding="utf-8"), filename=str(fp))
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            syntax_errs.append(f"{rel}: {exc}")
    checks.append({"name": "python_syntax", "ok": not syntax_errs, "checked": len(changed_py), "errors": syntax_errs})
    if syntax_errs:
        errors.extend(syntax_errs)

    cmds: list[str] = list((contract or {}).get("cpu_test_commands") or [])
    if not cmds and node.has_pytest:
        # Auto-discover vendor-neutral upstream/contract tests if present
        auto_targets = []
        for candidate in ("upstream/primebot_rl_mjlab/tests", "upstream/mjlab/tests", "benchmark/tests/test_upstream_bundle.py"):
            if (repo_root / candidate).exists():
                auto_targets.append(candidate)
        if auto_targets:
            cmds.append(f"{shlex.quote(sys.executable)} -m pytest -q " + " ".join(shlex.quote(t) for t in auto_targets))

    test_results = []
    if not cmds:
        warnings.append("No cpu_test_commands configured or auto-discovered")
    else:
        for cmd in cmds:
            try:
                proc = subprocess.run(
                    shlex.split(cmd),
                    cwd=str(repo_root),
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
                ok = proc.returncode == 0
                test_results.append(
                    {
                        "command": cmd,
                        "returncode": proc.returncode,
                        "ok": ok,
                        "tail": (proc.stdout + "\n" + proc.stderr).strip()[-600:],
                    }
                )
                if not ok:
                    errors.append(f"CPU test command failed (rc={proc.returncode}): {cmd}")
            except (OSError, subprocess.SubprocessError) as exc:
                test_results.append({"command": cmd, "ok": False, "error": str(exc)})
                errors.append(f"Failed executing CPU test command: {cmd} ({exc})")
    checks.append({"name": "cpu_tests", "ok": all(r.get("ok") for r in test_results), "runs": test_results})

    status = "PASS" if not errors else "FAIL"
    return make_receipt(
        gate_id="g3",
        status=status,
        trust_level=trust_level,
        repo_root=repo_root,
        node=node,
        checks=checks,
        errors=errors,
        warnings=warnings,
    )
