"""回應模型裡「沒有值就不出現」的欄位宣告。

序列化一律 `exclude_none` 的回應（例如查詢結果、歷史回放訊息）上，None 從不以 null
出現在線上——鍵直接缺席。這類欄位宣告成 `X | SkipJsonSchema[None] = omitted()`：執行期照樣
接受 None，OpenAPI 只描述 X、不帶 `default: null`，前端生成的型別才是「選填」而不是「選填且
可為 null」，不必為一個永遠不會出現的 null 寫分支。

只用在確定以 `exclude_none` 序列化的模型上；其他回應照常宣告 `X | None = None`，
否則 OpenAPI 會少描述一個真的會出現的 null。
"""

from typing import Any

from pydantic import Field

__all__ = ["omitted"]


def _drop_null_default(schema: dict[str, Any]) -> None:
    schema.pop("default", None)


def omitted() -> Any:
    """預設 None、OpenAPI 不宣告預設值的欄位（型別端另以 `SkipJsonSchema[None]` 拿掉 null）。"""
    return Field(default=None, json_schema_extra=_drop_null_default)
