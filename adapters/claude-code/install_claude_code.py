"""Cross-platform installer for Claude Code skill & optional agents (symlinks or copies on Windows)."""

from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import sys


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install Q-Loop skill & agents into Claude Code config dir")
    parser.add_argument("--target", default=str(pathlib.Path.home() / ".claude"))
    parser.add_argument("--copy", action="store_true", help="Copy files instead of symlinking")
    args = parser.parse_args(argv)

    repo_root = pathlib.Path(__file__).resolve().parents[2]
    target = pathlib.Path(args.target).expanduser().resolve()

    actions = []
    # Install skill (contains SKILL.md; playbooks sit beside it under qloop/playbooks via symlink or direct path)
    skill_dst = target / "skills" / "qloop"
    actions.append(_link_or_copy_dir(repo_root / "skills" / "qloop", skill_dst, force_copy=args.copy))

    # Install isolated subagents
    agents_src = repo_root / "agents"
    for agent_file in sorted(agents_src.glob("*.md")):
        actions.append(_link_or_copy_file(agent_file, target / "agents" / agent_file.name, force_copy=args.copy))

    for act in actions:
        print(act)
    print(f"Installed Q-Loop into {target}. Kernel path: {repo_root / 'src'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
