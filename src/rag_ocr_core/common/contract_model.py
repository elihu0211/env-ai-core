"""回應 model 的基底：OpenAPI 的回應 schema 如實描述線上的形狀。

Pydantic 把有預設值的欄位在回應 schema 標成選填，但序列化時這些欄位一定送出；由 schema 生成的客戶端型別
因此多出不存在的 ``undefined``，逼呼叫端再寫一份補預設值的契約。
"""

from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    """有預設值的欄位在序列化 schema 也標成必有；驗證與建構行為不變。只給回應 model 用，請求本體不要繼承。"""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
