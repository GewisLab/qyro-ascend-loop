"""Cross-platform installer for Claude Code skill, isolated agents, and optional project hooks."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shlex
import shutil
import sys
from typing import Any


def _link_or_copy_dir(src: pathlib.Path, dst: pathlib.Path, force_copy: bool = False) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink() or dst.exists():
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        else:
            shutil.rmtree(dst)
    if not force_copy and os.name != "nt":
        dst.symlink_to(src.resolve())
        return f"symlinked {dst} -> {src.resolve()}"
    shutil.copytree(src, dst)
    return f"copied {src} -> {dst}"


def _link_or_copy_file(src: pathlib.Path, dst: pathlib.Path, force_copy: bool = False) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink() or dst.exists():
        dst.unlink()
    if not force_copy and os.name != "nt":
        dst.symlink_to(src.resolve())
        return f"symlinked {dst} -> {src.resolve()}"
    shutil.copy2(src, dst)
    return f"copied {src} -> {dst}"


def _build_qloop_hooks(hooks_dir: pathlib.Path, python_exe: str) -> dict[str, list[dict[str, Any]]]:
    def _cmd(script: str) -> str:
        p = str((hooks_dir / script).resolve())
        if os.name == "nt":
            return f'"{python_exe}" "{p}"'
        return f"{shlex.quote(python_exe)} {shlex.quote(p)}"

    return {
        "PreToolUse": [
            {
                "matcher": "Edit|Write",
                "hooks": [{"type": "command", "command": _cmd("guard_pre_edit.py")}],
            },
            {
                "matcher": "Bash",
                "hooks": [{"type": "command", "command": _cmd("guard_pre_bash.py")}],
            },
        ],
        "SubagentStop": [
            {
                "matcher": ".*",
                "hooks": [{"type": "command", "command": _cmd("guard_subagent_stop.py")}],
            }
        ],
        "Stop": [
            {
                "matcher": ".*",
                "hooks": [{"type": "command", "command": _cmd("guard_stop.py")}],
            }
        ],
    }


def _merge_hooks_into_settings(settings_path: pathlib.Path, new_hooks: dict[str, list[dict[str, Any]]]) -> str:
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    if settings_path.exists():
        data = json.loads(settings_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Settings file is not a JSON object: {settings_path}")
    else:
        data = {}

    hooks_root = data.setdefault("hooks", {})
    if not isinstance(hooks_root, dict):
        raise ValueError(f"Existing 'hooks' key in {settings_path} is not an object")

    added = 0
    for event, entries in new_hooks.items():
        cur_list = hooks_root.setdefault(event, [])
        if not isinstance(cur_list, list):
            raise ValueError(f"Existing hooks.{event} in {settings_path} is not a list")
        existing_cmds = {
            h.get("command")
            for item in cur_list
            if isinstance(item, dict)
            for h in (item.get("hooks") or [])
            if isinstance(h, dict)
        }
        for entry in entries:
            entry_cmds = {h.get("command") for h in entry.get("hooks", [])}
            if entry_cmds and entry_cmds.issubset(existing_cmds):
                continue
            cur_list.append(entry)
            existing_cmds.update(entry_cmds)
            added += 1

    settings_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return f"merged {added} hook entry(s) into {settings_path}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Install Q-Loop skill (with bundled playbooks), isolated agents, and optional project hooks"
    )
    parser.add_argument("--target", default=str(pathlib.Path.home() / ".claude"))
    parser.add_argument("--project", default=None, help="Target repo path to register Q-Loop hooks")
    parser.add_argument(
        "--settings-file",
        default=".claude/settings.local.json",
        help="Settings file relative to --project (default: .claude/settings.local.json)",
    )
    parser.add_argument("--copy", action="store_true", help="Copy files instead of symlinking")
    args = parser.parse_args(argv)

    repo_root = pathlib.Path(__file__).resolve().parents[2]
    target = pathlib.Path(args.target).expanduser().resolve()

    actions = []
    skill_dst = target / "skills" / "qloop"
    actions.append(_link_or_copy_dir(repo_root / "skills" / "qloop", skill_dst, force_copy=args.copy))

    agents_src = repo_root / "agents"
    for agent_file in sorted(agents_src.glob("*.md")):
        actions.append(_link_or_copy_file(agent_file, target / "agents" / agent_file.name, force_copy=args.copy))

    if args.project:
        project_root = pathlib.Path(args.project).expanduser().resolve()
        settings_path = project_root / args.settings_file
        hooks_dir = repo_root / "adapters" / "claude-code" / "hooks"
        qloop_hooks = _build_qloop_hooks(hooks_dir, sys.executable)
        actions.append(_merge_hooks_into_settings(settings_path, qloop_hooks))

    for act in actions:
        print(act)
    print(f"Installed Q-Loop into {target}. Kernel path: {repo_root / 'src'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
