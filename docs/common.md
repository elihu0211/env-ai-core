# common

呼叫端查寫入端與讀取端共用的格式。表格切塊被 [檢索](rag.md) 的收斂使用。套件邊界見 [架構](architecture.md)。

| 模組 | 進入點 | 行為 |
|---|---|---|
| `table_chunk_format` | `table_chunk_text`、`pack_table_rows`、`is_table_chunk` | `【表格】` 切塊的標題、列與原文對照 |
