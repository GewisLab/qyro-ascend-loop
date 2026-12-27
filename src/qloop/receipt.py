"""Deterministic SHA256-signed gate receipts with two-tier trust levels."""

from __future__ import annotations

import dataclasses
import datetime as _dt
import hashlib
import json
import pathlib
import subprocess
from typing import Any

from .capabilities import NodeProfile

UTC8 = _dt.timezone(_dt.timedelta(hours=8))

VALID_STATUSES = (
    "PASS",
    "FAIL",
    "DEFERRED_NEED_GPU",
    "DEFERRED_NEED_NPU",
    "SKIPPED",
)

VALID_TRUST_LEVELS = (
    "ci_verified",
    "maintainer_hw_verified",
    "contributor_hw_reported",
    "local_self_reported",
)


def now_utc8_iso() -> str:
    return _dt.datetime.now(UTC8).isoformat(timespec="seconds")


def git_head(repo_root: pathlib.Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return out
    except (OSError, subprocess.SubprocessError):
        return "UNKNOWN"


def git_diff_sha256(repo_root: pathlib.Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "diff", "HEAD"],
            stderr=subprocess.DEVNULL,
        )
        return hashlib.sha256(out).hexdigest()
    except (OSError, subprocess.SubprocessError):
        return hashlib.sha256(b"").hexdigest()


def file_sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclasses.dataclass
class Receipt:
    gate_id: str
    status: str
    trust_level: str
    git_head: str
    diff_sha256: str
    node_profile: dict[str, Any]
    checks: list[dict[str, Any]]
    errors: list[str]
    warnings: list[str]
    artifacts: list[dict[str, Any]]
    timestamp_utc8: str
    receipt_sha256: str = ""

    def payload_for_hash(self) -> dict[str, Any]:
        d = dataclasses.asdict(self)
        d.pop("receipt_sha256", None)
        return d

    def sign(self) -> "Receipt":
        canonical = json.dumps(self.payload_for_hash(), ensure_ascii=False, sort_keys=True).encode("utf-8")
        self.receipt_sha256 = hashlib.sha256(canonical).hexdigest()
        return self

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def make_receipt(
    *,
    gate_id: str,
    status: str,
    trust_level: str,
    repo_root: pathlib.Path,
    node: NodeProfile,
    checks: list[dict[str, Any]],
    errors: list[str] | None = None,
    warnings: list[str] | None = None,
    artifacts: list[dict[str, Any]] | None = None,
) -> Receipt:
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid gate status: {status}")
    if trust_level not in VALID_TRUST_LEVELS:
        raise ValueError(f"Invalid trust level: {trust_level}")
    rec = Receipt(
        gate_id=gate_id,
        status=status,
        trust_level=trust_level,
        git_head=git_head(repo_root),
        diff_sha256=git_diff_sha256(repo_root),
        node_profile=node.to_dict(),
        checks=checks,
        errors=list(errors or []),
        warnings=list(warnings or []),
        artifacts=list(artifacts or []),
        timestamp_utc8=now_utc8_iso(),
    )
    return rec.sign()


def save_receipt(run_dir: pathlib.Path, receipt: Receipt) -> pathlib.Path:
    receipts_dir = run_dir / "receipts"
    receipts_dir.mkdir(parents=True, exist_ok=True)
    path = receipts_dir / f"{receipt.gate_id}.json"
    path.write_text(json.dumps(receipt.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def load_receipt(path: pathlib.Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def verify_receipt(data: dict[str, Any]) -> tuple[bool, str]:
    stored = data.get("receipt_sha256")
    if not stored:
        return False, "Missing receipt_sha256"
    payload = {k: v for k, v in data.items() if k != "receipt_sha256"}
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    expected = hashlib.sha256(canonical).hexdigest()
    if stored != expected:
        return False, f"Receipt tampered: expected {expected}, got {stored}"
    return True, "OK"
