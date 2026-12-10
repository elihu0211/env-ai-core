"""回應 model 裡「沒有值就不出現」的欄位。

以 ``exclude_none`` 序列化的回應，None 的鍵直接缺席、從不是 null。欄位宣告成
``X | SkipJsonSchema[None] = omitted()``，OpenAPI 就只描述 X、不帶 ``default: null``。其他回應照常用
``X | None = None``，否則 schema 會少描述一個真的會出現的 null。
"""

from typing import Any

from pydantic import Field


def _drop_null_default(schema: dict[str, Any]) -> None:
    schema.pop("default", None)


def omitted() -> Any:
    """預設 None、schema 不宣告預設值的欄位。"""
    return Field(default=None, json_schema_extra=_drop_null_default)
