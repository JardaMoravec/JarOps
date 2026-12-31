"""Minimal YAML loader for jarops data files. Standard library only."""

from __future__ import annotations


def load_yaml(text: str):
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        stripped = raw.split("#", 1)[0].rstrip()
        if not stripped.strip():
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        if "\t" in raw[:indent]:
            raise ValueError("YAML must use spaces, not tabs")
        lines.append((indent, stripped.strip()))
    if not lines:
        return {}
    value, index = _parse_block(lines, 0, lines[0][0])
    if index != len(lines):
        raise ValueError("Unexpected YAML content")
    return value


def load_yaml_file(path) -> object:
    return load_yaml(path.read_text(encoding="utf-8"))


def _parse_block(lines: list[tuple[int, str]], index: int, indent: int):
    if index >= len(lines):
        return None, index
    current_indent, content = lines[index]
    if current_indent < indent:
        return None, index
    if content.startswith("- "):
        return _parse_list(lines, index, current_indent)
    return _parse_map(lines, index, current_indent)


def _parse_map(lines: list[tuple[int, str]], index: int, indent: int):
    result: dict = {}
    while index < len(lines):
        current_indent, content = lines[index]
        if current_indent < indent:
            break
        if current_indent > indent:
            raise ValueError(f"Invalid YAML indent near: {content}")
        if content.startswith("- "):
            break
        if ":" not in content:
            raise ValueError(f"Invalid YAML mapping: {content}")
        key, rest = content.split(":", 1)
        key = key.strip()
        rest = rest.strip()
        index += 1
        if rest:
            result[key] = _parse_scalar(rest)
            continue
        if index < len(lines) and lines[index][0] > indent:
            child, index = _parse_block(lines, index, lines[index][0])
            result[key] = child
        else:
            result[key] = None
    return result, index


def _parse_list(lines: list[tuple[int, str]], index: int, indent: int):
    result: list = []
    while index < len(lines):
        current_indent, content = lines[index]
        if current_indent < indent:
            break
        if current_indent > indent or not content.startswith("- "):
            break
        item = content[2:].strip()
        index += 1
        if not item:
            if index < len(lines) and lines[index][0] > indent:
                child, index = _parse_block(lines, index, lines[index][0])
                result.append(child)
            else:
                result.append(None)
            continue
        if _is_mapping_item(item):
            key, rest = item.split(":", 1)
            mapping = {key.strip(): _parse_scalar(rest.strip()) if rest.strip() else None}
            if index < len(lines) and lines[index][0] > indent:
                child, index = _parse_map(lines, index, lines[index][0])
                mapping.update(child)
            result.append(mapping)
            continue
        result.append(_parse_scalar(item))
    return result, index


def _is_mapping_item(item: str) -> bool:
    if item.startswith(("'", '"')) or ":" not in item:
        return False
    key, rest = item.split(":", 1)
    key = key.strip()
    if not key or not key.replace("_", "").replace("-", "").isalnum():
        return False
    return rest == "" or rest.startswith(" ")


def _parse_scalar(text: str):
    if text in {"", "null", "~"}:
        return None
    if text in {"true", "True"}:
        return True
    if text in {"false", "False"}:
        return False
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part.strip()) for part in inner.split(",")]
    if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
        return text[1:-1]
    if text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
        return int(text)
    return text
