"""Three-valued (Kleene) condition evaluation over typed slots.

True / False / None (unknown). A slot that is absent is unknown and askable.
A slot whose value is "unclear" is unknown but NOT askable again: the user
already answered and the answer itself is ambiguous.
"""
from __future__ import annotations

from typing import Any, Iterable

UNCLEAR = "unclear"


def _resolve(val: Any, constants: dict) -> Any:
    if isinstance(val, str) and val.startswith("$"):
        return constants[val[1:]]
    return val


def _op(op: Any) -> str:
    # YAML parses the keys `true:` / `false:` as booleans.
    if op is True:
        return "true"
    if op is False:
        return "false"
    return op


def _norm(v: Any) -> Any:
    return v.lower().strip() if isinstance(v, str) else v


def evaluate(cond: dict, slots: dict, constants: dict | None = None) -> bool | None:
    constants = constants or {}
    if not isinstance(cond, dict) or len(cond) != 1:
        raise ValueError(f"Bad condition: {cond!r}")
    op, arg = next(iter(cond.items()))
    op = _op(op)

    if op == "all":
        vals = [evaluate(c, slots, constants) for c in arg]
        if any(v is False for v in vals):
            return False
        return True if all(v is True for v in vals) else None
    if op == "any":
        vals = [evaluate(c, slots, constants) for c in arg]
        if any(v is True for v in vals):
            return True
        return False if all(v is False for v in vals) else None
    if op == "not":
        v = evaluate(arg, slots, constants)
        return None if v is None else (not v)
    if op in ("true", "false"):
        v = slots.get(arg)
        if v is None or v == UNCLEAR:
            return None
        return bool(v) is (op == "true")

    name, target = arg[0], _resolve(arg[1], constants)
    v = slots.get(name)
    if op == "eq" and target == UNCLEAR:
        if v is None:
            return None
        return v == UNCLEAR
    if v is None or v == UNCLEAR:
        return None
    v = _norm(v)
    if op == "eq":
        return v == _norm(target)
    if op == "ne":
        return v != _norm(target)
    if op == "in":
        return v in [_norm(t) for t in target]
    if op in ("gt", "gte", "lt", "lte"):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        t = float(target)
        return {"gt": v > t, "gte": v >= t, "lt": v < t, "lte": v <= t}[op]
    raise ValueError(f"Unknown operator {op}")


def slots_in(cond: dict) -> list[str]:
    """Slot names referenced by a condition, in reading order, no duplicates."""
    out: list[str] = []

    def walk(c: Any) -> None:
        if not isinstance(c, dict):
            return
        op, arg = next(iter(c.items()))
        op = _op(op)
        if op in ("all", "any"):
            for x in arg:
                walk(x)
        elif op == "not":
            walk(arg)
        elif op in ("true", "false"):
            if arg not in out:
                out.append(arg)
        else:
            if arg[0] not in out:
                out.append(arg[0])

    walk(cond)
    return out


def missing_slots(cond: dict, slots: dict, askable: Iterable[str]) -> list[str]:
    """Absent slots in a condition that could be asked (not unclear, not internal)."""
    ask = set(askable)
    return [s for s in slots_in(cond) if s not in slots and s in ask]


def unclear_slots(cond: dict, slots: dict) -> list[str]:
    return [s for s in slots_in(cond) if slots.get(s) == UNCLEAR]
