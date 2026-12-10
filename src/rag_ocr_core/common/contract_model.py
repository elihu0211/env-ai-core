"""回應契約 model 的基底——前端的型別與 zod 都從這份 OpenAPI 生成。

Pydantic 預設把「有預設值」的欄位在 OpenAPI 的回應 schema 裡標成**選填**；FastAPI 序列化回應時卻會把整個
model 的欄位都送出去（含預設值），所以對前端來說這些欄位其實永遠在。標成選填的後果是生成的型別變成
`T | undefined`、zod 變成 `.optional()`／`.nullish()`，前端只好手寫一份補預設值的 schema（`[]`、`null`、
`""`）來撐住——那就是第二份契約，兩邊各自維護、悄悄分岔。

繼承這個基底的 model，序列化契約把有預設值的欄位也標成必有（`json_schema_serialization_defaults_required`）：
生成的型別就是線上實際的形狀，前端不必、也不該再補預設值。只影響 OpenAPI 的輸出 schema，驗證行為不變，
建構時仍可省略有預設值的欄位。

只給「後端組好整個物件再送出」的回應 model 用；客戶端送進來的請求本體不要繼承（那些欄位對客戶端確實是選填）。
"""

from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
