"""Zero-dependency YAML/JSON loader and dumper.

Uses PyYAML when installed; otherwise falls back to a clean stdlib subset parser
supporting mappings, sequences, comments, quoted/plain scalars, booleans, nulls,
and ints/floats. Always writes deterministic JSON-compatible YAML or standard YAML.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

try:
    import yaml as _pyyaml  # type: ignore
except ImportError:  # pragma: no cover - exercised when PyYAML is absent
    _pyyaml = None


def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if val == "" or val in ("null", "Null", "NULL", "~"):
        return None
    if val in ("true", "True", "TRUE"):
        return True
    if val in ("false", "False", "FALSE"):
        return False
    if (val.startswith('"') and val.endswith('"')) or (
        val.startswith("'") and val.endswith("'")
    ):
        quote = val[0]
        inner = val[1:-1]
        if quote == '"':
            return (
                inner.replace(r'\"', '"')
                .replace(r"\n", "\n")
                .replace(r"\t", "\t")
                .replace(r"\\", "\\")
            )
        return inner.replace("''", "'")
    if (val.startswith("[") and val.endswith("]")) or (
        val.startswith("{") and val.endswith("}")
    ):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            if val.startswith("[") and val.endswith("]"):
                inner = val[1:-1].strip()
                if not inner:
                    return []
                return [_parse_scalar(x) for x in inner.split(",")]
            return val
    try:
        if val.startswith("0") and len(val) > 1 and val.isdigit():
            return val
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        return val


def _strip_inline_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for i, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if i == 0 or line[i - 1].isspace():
                return line[:i].rstrip()
    return line.rstrip()


def _split_kv(text: str) -> tuple[str, str] | None:
    in_single = False
    in_double = False
    for i, ch in enumerate(text):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ":" and not in_single and not in_double:
            if i + 1 == len(text) or text[i + 1].isspace():
                key = text[:i].strip().strip('"').strip("'")
                rest = text[i + 1 :].strip()
                return key, rest
    return None


def _parse_block(lines: list[tuple[int, str]], idx: int, indent: int) -> tuple[Any, int]:
    if idx >= len(lines):
        return None, idx
    cur_indent, cur_text = lines[idx]
    if cur_indent < indent:
        return None, idx

    if cur_text.startswith("- ") or cur_text == "-":
        items: list[Any] = []
        while idx < len(lines):
            ln_indent, ln_text = lines[idx]
            if ln_indent < cur_indent or not (
                ln_text.startswith("- ") or ln_text == "-"
            ):
                break
            if ln_indent > cur_indent:
                raise ValueError(f"Unexpected indentation near: {ln_text!r}")
            after = ln_text[1:].strip() if ln_text == "-" else ln_text[2:].strip()
            idx += 1
            if not after:
                child, idx = _parse_block(lines, idx, cur_indent + 1)
                items.append(child)
            else:
                kv = _split_kv(after)
                if kv is not None:
                    k, v = kv
                    item: dict[str, Any] = {}
                    if v == "":
                        child, idx = _parse_block(lines, idx, cur_indent + 2)
                        item[k] = child
                    else:
                        item[k] = _parse_scalar(v)
                    while idx < len(lines) and lines[idx][0] > cur_indent:
                        sub_indent, sub_text = lines[idx]
                        sub_kv = _split_kv(sub_text)
                        if sub_kv is None:
                            break
                        sk, sv = sub_kv
                        idx += 1
                        if sv == "":
                            sub_child, idx = _parse_block(lines, idx, sub_indent + 1)
                            item[sk] = sub_child
                        else:
                            item[sk] = _parse_scalar(sv)
                    items.append(item)
                else:
                    items.append(_parse_scalar(after))
        return items, idx

    mapping: dict[str, Any] = {}
    while idx < len(lines):
        ln_indent, ln_text = lines[idx]
        if ln_indent < cur_indent:
            break
        if ln_indent > cur_indent:
            raise ValueError(f"Unexpected indentation near: {ln_text!r}")
        if ln_text.startswith("- ") or ln_text == "-":
            break
        kv = _split_kv(ln_text)
        if kv is None:
            raise ValueError(f"Invalid YAML mapping line: {ln_text!r}")
        k, v = kv
        idx += 1
        if v == "":
            if idx < len(lines) and lines[idx][0] > cur_indent:
                child, idx = _parse_block(lines, idx, cur_indent + 1)
                mapping[k] = child
            elif idx < len(lines) and lines[idx][0] == cur_indent and lines[idx][1].startswith("- "):
                child, idx = _parse_block(lines, idx, cur_indent)
                mapping[k] = child
            else:
                mapping[k] = None
        else:
            mapping[k] = _parse_scalar(v)
    return mapping, idx


def loads(text: str) -> Any:
    stripped = text.strip()
    if not stripped:
        return {}
    if stripped[0] in ("{", "["):
        return json.loads(stripped)
    if _pyyaml is not None:
        return _pyyaml.safe_load(text) or {}
    parsed_lines: list[tuple[int, str]] = []
    for raw_line in text.splitlines():
        no_comment = _strip_inline_comment(raw_line)
        if not no_comment.strip():
            continue
        if no_comment.strip() in ("---", "..."):
            continue
        indent = len(no_comment) - len(no_comment.lstrip(" "))
        parsed_lines.append((indent, no_comment.lstrip(" ")))
    if not parsed_lines:
        return {}
    result, _ = _parse_block(parsed_lines, 0, parsed_lines[0][0])
    return result


def _format_scalar(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    s = str(val)
    if (
        s == ""
        or any(ch in s for ch in (":", "#", "[", "]", "{", "}", "\n", '"', "'"))
        or s.strip() != s
        or s in ("true", "false", "null", "True", "False", "NULL", "~")
    ):
        return json.dumps(s, ensure_ascii=False)
    try:
        float(s)
        return json.dumps(s, ensure_ascii=False)
    except ValueError:
        return s


def dumps(data: Any, indent: int = 0) -> str:
    if _pyyaml is not None and indent == 0:
        return _pyyaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    pad = " " * indent
    if isinstance(data, dict):
        if not data:
            return "{}"
        out: list[str] = []
        for k, v in data.items():
            ks = _format_scalar(k)
            if isinstance(v, dict) and v:
                out.append(f"{pad}{ks}:")
                out.append(dumps(v, indent + 2))
            elif isinstance(v, list) and v:
                out.append(f"{pad}{ks}:")
                out.append(dumps(v, indent + 2))
            else:
                out.append(f"{pad}{ks}: {dumps(v, 0) if isinstance(v, (dict, list)) else _format_scalar(v)}")
        return "\n".join(out) + ("\n" if indent == 0 else "")
    if isinstance(data, list):
        if not data:
            return "[]"
        out = []
        for item in data:
            if isinstance(item, dict) and item:
                sub = dumps(item, indent + 2).splitlines()
                first = sub[0].lstrip()
                out.append(f"{pad}- {first}")
                out.extend(sub[1:])
            elif isinstance(item, list) and item:
                out.append(f"{pad}-")
                out.append(dumps(item, indent + 2))
            else:
                out.append(f"{pad}- {_format_scalar(item)}")
        return "\n".join(out) + ("\n" if indent == 0 else "")
    return _format_scalar(data) + ("\n" if indent == 0 else "")


def load_file(path: str | pathlib.Path) -> Any:
    p = pathlib.Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        return json.loads(text)
    return loads(text)


def dump_file(path: str | pathlib.Path, data: Any) -> None:
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.suffix.lower() == ".json":
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        p.write_text(dumps(data), encoding="utf-8")
