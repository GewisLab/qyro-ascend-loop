"""Shared cross-platform helpers for mechanical gates."""

from __future__ import annotations

import fnmatch
import pathlib
import subprocess


def norm_rel(path: str) -> str:
    return path.replace("\\", "/").lstrip("./")


def match_any_glob(rel_path: str, patterns: list[str]) -> bool:
    p = norm_rel(rel_path)
    for pat in patterns:
        np = norm_rel(pat)
        if np.endswith("/**"):
            prefix = np[:-3]
            if p == prefix or p.startswith(prefix + "/"):
                return True
        if fnmatch.fnmatch(p, np):
            return True
    return False


def git_changed_files(repo_root: pathlib.Path) -> list[str]:
    """Return union of staged, unstaged, and untracked files (normalized POSIX paths)."""
    files: set[str] = set()
    cmds = [
        ["git", "-C", str(repo_root), "diff", "--name-only", "--diff-filter=ACMRT"],
        ["git", "-C", str(repo_root), "diff", "--cached", "--name-only", "--diff-filter=ACMRT"],
        ["git", "-C", str(repo_root), "ls-files", "--others", "--exclude-standard"],
    ]
    for cmd in cmds:
        try:
            out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL)
            for line in out.splitlines():
                line = line.strip()
                if line:
                    files.add(norm_rel(line))
        except (OSError, subprocess.SubprocessError):
            continue
    return sorted(files)


def git_tracked_files(repo_root: pathlib.Path) -> list[str]:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "ls-files"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return [norm_rel(x.strip()) for x in out.splitlines() if x.strip()]
    except (OSError, subprocess.SubprocessError):
        return []


def is_lfs_tracked(repo_root: pathlib.Path, rel_path: str) -> bool:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "check-attr", "filter", "--", rel_path],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return "filter: lfs" in out
    except (OSError, subprocess.SubprocessError):
        return False


def is_lfs_pointer_file(path: pathlib.Path) -> bool:
    try:
        if not path.exists() or path.stat().st_size > 1024:
            return False
        head = path.read_text(encoding="utf-8", errors="ignore")
        return head.startswith("version https://git-lfs.github.com/spec/v1")
    except OSError:
        return False
