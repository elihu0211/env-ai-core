# common

呼叫端查與子套件無關的契約工具。表格切塊被 [檢索](rag.md) 的收斂使用。套件邊界見 [架構](architecture.md)。

| 模組 | 進入點 | 行為 |
|---|---|---|
| `contract_model` | `ContractModel` | 回應契約用的 Pydantic 基底 |
| `cancellation` | `is_external_cancellation`、`cancel_and_wait` | 分辨外部取消，並取消後等待 |
| `schema_cache` | `memoize_model_json_schema` | 記住 `model_json_schema` |
| `omittable` | `omitted` | 可省略欄位的缺席值 |
| `exc_text` | `describe_exc` | 例外轉成有長度上限的文字 |
| `table_chunk_format` | `table_chunk_text`、`pack_table_rows`、`is_table_chunk` | `【表格】` 切塊的標題、列與原文對照 |
