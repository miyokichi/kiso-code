"""Small fail-closed JSON Schema subset for tools and structured answers."""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

from .util import KisoError

TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "number": (int, float),
    "integer": int,
    "null": type(None),
}
KEYS = {
    "$schema",
    "$id",
    "$defs",
    "definitions",
    "$ref",
    "$comment",
    "title",
    "description",
    "default",
    "examples",
    "deprecated",
    "readOnly",
    "writeOnly",
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "minItems",
    "maxItems",
    "uniqueItems",
    "minProperties",
    "maxProperties",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "enum",
    "const",
    "pattern",
    "anyOf",
    "allOf",
    "oneOf",
    "not",
    "multipleOf",
}


class Invalid(KisoError):
    pass


def _uses_patterns(spec):
    if isinstance(spec, dict):
        return isinstance(spec.get("pattern"), str) or any(_uses_patterns(v) for v in spec.values())
    if isinstance(spec, list):
        return any(_uses_patterns(v) for v in spec)
    return False


# A model may propose a result schema for a subagent. Keep arbitrary regex
# backtracking out of the process which owns the session and handles interrupts.
_CHECK = r"""
import json,sys
sys.path.insert(0,sys.argv[1])
from kiso.schema import validate,Invalid,KisoError
obj,schema=json.load(sys.stdin.buffer)
try:
    validate(obj,schema,_state=[0])
except Invalid as exc:
    print(json.dumps(["invalid",str(exc)[:2048]]))
except KisoError as exc:
    print(json.dumps(["error",str(exc)[:2048]]))
else:
    print("null")
"""


def _bounded_validate(obj, schema):
    path = Path(__file__).absolute().parents[1]
    data = json.dumps([obj, schema], allow_nan=False).encode()
    if len(data) > 16_000_000:
        raise KisoError("Schema input too large")
    try:
        process = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-c", _CHECK, str(path)],
            check=False,
            input=data,
            capture_output=True,
            timeout=2,
        )
    except subprocess.TimeoutExpired as e:
        raise KisoError("Schema pattern check exceeded the time limit") from e
    if process.returncode:
        raise KisoError("Schema pattern checker failed")
    result = json.loads(process.stdout)
    if result is not None:
        raise (Invalid if result[0] == "invalid" else KisoError)(result[1])


def check_schema(s, depth=0):
    if depth > 64:
        raise KisoError("Schema is too deep")
    if isinstance(s, bool):
        return
    if not isinstance(s, dict):
        raise KisoError("Expected a JSON schema object")
    if extra := set(s) - KEYS:
        raise KisoError("Unsupported JSON schema keywords: " + ", ".join(sorted(extra)))
    if "type" in s:
        items = s["type"] if isinstance(s["type"], list) else [s["type"]]
        if not items or any(not isinstance(t, str) or t not in TYPES for t in items):
            raise KisoError(f"Unknown schema type {s['type']!r}")
    if "$ref" in s:
        ref = s["$ref"]
        if not isinstance(ref, str) or (ref != "#" and not ref.startswith("#/")):
            raise KisoError("Only local schema references are supported")
    for k in ("required", "enum", "allOf", "oneOf", "anyOf"):
        if k in s and (not isinstance(s[k], list) or (k != "required" and not s[k])):
            raise KisoError(f"Invalid schema array {k}")
    if "required" in s and not all(isinstance(k, str) for k in s["required"]):
        raise KisoError("Required properties must be strings")
    if "uniqueItems" in s and not isinstance(s["uniqueItems"], bool):
        raise KisoError("uniqueItems must be a boolean")
    for k in ("minLength", "maxLength", "minItems", "maxItems", "minProperties", "maxProperties"):
        if k in s and (type(s[k]) is not int or s[k] < 0):
            raise KisoError(f"{k} must be a nonnegative integer")
    for k in ("maximum", "minimum", "exclusiveMaximum", "exclusiveMinimum", "multipleOf"):
        if k in s and (
            type(s[k]) not in (int, float)
            or (isinstance(s[k], float) and not math.isfinite(s[k]))
            or (k == "multipleOf" and s[k] <= 0)
        ):
            raise KisoError(f"Invalid numeric schema constraint {k}")
    for key in ("properties", "$defs", "definitions"):
        if not isinstance(s.get(key, {}), dict):
            raise KisoError(f"{key} must be an object")
        for v in s.get(key, {}).values():
            check_schema(v, depth + 1)
    for key in ("additionalProperties", "items", "not"):
        if key in s:
            check_schema(s[key], depth + 1)
    for key in ("anyOf", "oneOf", "allOf"):
        for v in s.get(key, []):
            check_schema(v, depth + 1)
    if "pattern" in s:
        if not isinstance(s["pattern"], str):
            raise KisoError("Expected a pattern string")
        try:
            re.compile(s["pattern"])
        except (re.error, RecursionError, OverflowError) as e:
            raise KisoError(f"Invalid pattern in schema: {e}") from e


def validate(obj, schema, path="$", root=None, depth=0, _state=None):
    if _state is None:
        if path == "$" and root is None and depth == 0 and _uses_patterns(schema):
            return _bounded_validate(obj, schema)
        _state = [0]
    _state[0] += 1
    if _state[0] > 250000:
        raise KisoError("Schema validation limit exceeded")
    if depth > 64:
        raise Invalid("Nested too deeply")
    if schema is True:
        return
    if schema is False:
        raise Invalid(f"{path} is forbidden")
    if not isinstance(schema, dict):
        raise KisoError("Invalid schema reference target")
    if root is None:
        root = schema

    def sub(value, spec, key=""):
        validate(value, spec, path + key, root, depth + 1, _state)

    if "$ref" in schema:
        ref = schema["$ref"]
        if ref != "#" and not ref.startswith("#/"):
            raise Invalid("Only local schema references are supported")
        target = root
        try:
            for part in ref.split("/")[1:]:
                idx = (
                    int(part)
                    if isinstance(target, list) and part.isdigit()
                    else part.replace("~1", "/").replace("~0", "~")
                )
                target = target[idx]
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise Invalid(f"Cannot resolve {ref}") from e
        check_schema(target)
        sub(obj, target)
    if "type" in schema:
        names = schema["type"]
        if isinstance(names, str):
            names = [names]
        if not any(
            isinstance(obj, TYPES[t]) and not (isinstance(obj, bool) and t in ("integer", "number"))
            for t in names
        ):
            raise Invalid(f"{path} must be {' or '.join(names)}")
    if "enum" in schema and not any(_equal(obj, x) for x in schema["enum"]):
        raise Invalid(f"{path} must be one of {schema['enum']}")
    if "const" in schema and not _equal(obj, schema["const"]):
        raise Invalid(f"{path} must be {schema['const']!r}")
    for mode in ("oneOf", "anyOf", "allOf", "not"):
        if mode not in schema:
            continue
        choices = [schema[mode]] if mode == "not" else schema[mode]
        matches = 0
        for v in choices:
            try:
                sub(obj, v)
                matches += 1
            except Invalid:
                pass
        ok = {
            "oneOf": matches == 1,
            "anyOf": matches > 0,
            "allOf": matches == len(choices),
            "not": matches == 0,
        }
        if not ok[mode]:
            raise Invalid(f"{path} fails {mode}")
    if isinstance(obj, (list, str, dict)):
        name = {list: "Items", str: "Length", dict: "Properties"}[type(obj)]
        if len(obj) < schema.get("min" + name, 0) or len(obj) > schema.get("max" + name, math.inf):
            raise Invalid(f"{path} has invalid size")
    if isinstance(obj, dict):
        for k in schema.get("required", []):
            if k not in obj:
                raise Invalid(f"Missing {path}.{k}")
        for k, v in obj.items():
            spec = schema.get("properties", {}).get(k, schema.get("additionalProperties", True))
            sub(v, spec, "." + k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            sub(v, schema.get("items", True), f"[{i}]")
        if schema.get("uniqueItems") and len({json.dumps(x, sort_keys=True) for x in obj}) < len(
            obj
        ):
            raise Invalid(f"{path} must contain unique items")
    elif isinstance(obj, str) and "pattern" in schema:
        if not re.search(schema["pattern"], obj):
            raise Invalid(f"{path} does not match the required pattern")
    elif type(obj) in (int, float):
        if (
            (isinstance(obj, float) and not math.isfinite(obj))
            or obj < schema.get("minimum", -math.inf)
            or obj > schema.get("maximum", math.inf)
        ):
            raise Invalid(f"{path} outside allowed range")
        if obj <= schema.get("exclusiveMinimum", -math.inf) or obj >= schema.get(
            "exclusiveMaximum", math.inf
        ):
            raise Invalid(f"{path} outside allowed range")
        if "multipleOf" in schema:
            step = Fraction(str(schema["multipleOf"]))
            if step <= 0 or Fraction(str(obj)) % step:
                raise Invalid(f"{path} is not an allowed multiple")


def _equal(a, b):
    return a == b and (type(a) is type(b) or (type(a) in (float, int) and type(b) in (float, int)))
