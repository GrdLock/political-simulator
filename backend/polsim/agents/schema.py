"""Strict JSON schemas for small models and tolerant parsing of their output."""

import json
import re
from typing import Any

from pydantic import BaseModel

_DROP = {
    "title", "default", "description", "examples", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "minLength", "maxLength", "minItems", "maxItems", "pattern", "format", "multipleOf",
}
_FENCE = re.compile(r"^\s*```(?:json|JSON)?\s*\n?(.*?)\n?```\s*$", re.DOTALL)
_NUM = re.compile(r"[-+]?\d[\d,]*\.?\d*|[-+]?\.\d+")


def _inline(node: Any, defs: dict[str, Any], stack: tuple[str, ...] = ()) -> Any:
    if isinstance(node, list):
        return [_inline(x, defs, stack) for x in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        name = node["$ref"].rsplit("/", 1)[-1]
        if name in stack:
            raise ValueError(f"recursive schema {name} is not supported")
        return _inline(defs[name], defs, (*stack, name))
    out: dict[str, Any] = {}
    for k, v in node.items():
        if k == "$defs":
            continue
        if k in _DROP:
            continue
        out[k] = _inline(v, defs, stack) if k != "properties" else {pk: _inline(pv, defs, stack) for pk, pv in v.items()}
    if out.get("type") == "object" or "properties" in out:
        props = out.get("properties", {})
        out["type"] = "object"
        out["properties"] = props
        out["required"] = list(props)
        out["additionalProperties"] = False
    return out


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Self-contained schema: $refs inlined, every object closed (additionalProperties false) with all properties
    required, bound/format keywords dropped (providers reject some; pydantic still enforces them afterwards)."""
    raw = model.model_json_schema()
    return _inline(raw, raw.get("$defs", {}))


def _num(s: str) -> float | None:
    m = _NUM.search(s.replace("−", "-"))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _coerce(v: Any, sch: dict[str, Any]) -> Any:
    if "anyOf" in sch:
        opts = [o for o in sch["anyOf"] if o.get("type") != "null"]
        if v is None or len(opts) != 1:
            return v
        return _coerce(v, opts[0])
    t = sch.get("type")
    if t in ("integer", "number"):
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, str):
            n = _num(v)
            if n is not None:
                v = n
        if isinstance(v, float) and t == "integer" and v == int(v):
            return int(v)
        if isinstance(v, float) and t == "integer":
            return int(round(v))
        return v
    if t == "boolean" and isinstance(v, str):
        low = v.strip().lower()
        if low in ("true", "yes", "y", "1"):
            return True
        if low in ("false", "no", "n", "0"):
            return False
        return v
    if t == "string":
        if isinstance(v, bool):
            return str(v).lower()
        if isinstance(v, int | float):
            return str(v)
        return v
    if t == "array":
        item = sch.get("items", {})
        if v is None:
            return []
        if not isinstance(v, list):
            v = [v]
        return [_coerce(x, item) for x in v]
    if t == "object" and isinstance(v, dict):
        props = sch.get("properties", {})
        return {k: (_coerce(x, props[k]) if k in props else x) for k, x in v.items()}
    return v


def extract_json(text: str) -> Any:
    """Parse a JSON value out of model text: strips code fences and surrounding prose."""
    s = text.strip()
    m = _FENCE.match(s)
    if m:
        s = m.group(1).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    starts = [i for i in (s.find("{"), s.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no JSON found in the reply")
    i = min(starts)
    close = "}" if s[i] == "{" else "]"
    j = s.rfind(close)
    if j <= i:
        raise ValueError("unterminated JSON in the reply")
    return json.loads(s[i : j + 1])


def parse_output[T: BaseModel](raw: Any, model: type[T], schema: dict[str, Any]) -> T:
    """Text or already-decoded JSON -> validated `model`, coercing common small-model slips
    ('21%' -> 21, 'true' -> true, a lone item for a list, numbers for strings)."""
    data = extract_json(raw) if isinstance(raw, str) else raw
    return model.model_validate(_coerce(data, schema))
