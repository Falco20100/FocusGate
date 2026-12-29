"""Helpers imported by tinyllm tracing."""

from __future__ import annotations

from typing import Any


def stringify_values_recursively(value: Any) -> Any:
    """Convert leaf values to strings, keeping dict and list structure."""
    if isinstance(value, dict):
        return {str(k): stringify_values_recursively(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [stringify_values_recursively(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value if isinstance(value, str) else str(value)
    return str(value)


def get_exception_info(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"
