"""快取 Pydantic 的 ``model_json_schema()``。

它每次呼叫都重走整棵巢狀 model；結構化輸出綁定這類用法每個請求會呼叫好幾次。
"""

from typing import Any

from pydantic import BaseModel

_FLAG = "_is_json_schema_memoized"


def memoize_model_json_schema[M: type[BaseModel]](cls: M) -> M:
    """類別裝飾器：預先算好無參數呼叫的結果，每次回傳淺複本（巢狀內容不可原地修改）。

    帶參數的呼叫與子類別走原方法；子類別要快取就自己再套一次。重複套用無作用。
    """
    if _FLAG in cls.__dict__:
        return cls
    original: Any = cls.model_json_schema.__func__  # type: ignore[attr-defined]
    cached: dict[str, Any] = original(cls)

    def model_json_schema(target: type[BaseModel], *args: Any, **kwargs: Any) -> dict[str, Any]:
        if target is cls and not args and not kwargs:
            return dict(cached)
        schema: dict[str, Any] = original(target, *args, **kwargs)
        return schema

    cls.model_json_schema = classmethod(model_json_schema)  # type: ignore[method-assign, assignment]
    setattr(cls, _FLAG, True)
    return cls
