"""Pydantic JSON Schema pre-serialization cache.

Provides ``memoize_model_json_schema`` decorator to eliminate redundant AST / model
traversal overhead during LangChain structured output binding (``convert_to_openai_tool``).
"""

from typing import Any, cast

from pydantic import BaseModel


def memoize_model_json_schema[M: type[BaseModel]](cls: M) -> M:
    """Pre-compute and memoize model_json_schema() for a BaseModel class.

    ``model_json_schema()`` re-traverses nested models on every call, and LangChain's
    ``convert_to_openai_tool()`` calls it several times per request. Parameterless calls
    return a shallow copy of the cached dict; calls with custom arguments fall back to
    the original method.

    Idempotent: calling it multiple times on the same class is safe.
    """
    if "_is_json_schema_memoized" in cls.__dict__:  # 只看本類別：父類別快取過，子類別仍要自己快取
        return cls

    orig_fn = cls.model_json_schema
    cached = orig_fn()

    @classmethod
    def _cached_model_json_schema(target_cls: type[BaseModel], *args: Any, **kwargs: Any) -> dict[str, Any]:
        if not args and not kwargs and target_cls is cls:
            return cached.copy()
        if target_cls is not cls:
            return cast(Any, super(cls, target_cls)).model_json_schema(*args, **kwargs)
        return orig_fn(*args, **kwargs)

    cls.model_json_schema = _cached_model_json_schema  # type: ignore[method-assign]
    cast(Any, cls)._is_json_schema_memoized = True
    return cls
