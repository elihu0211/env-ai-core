# env-ai-core — agent guidance

跨專案共用的資料清洗與 RAG 核心函式庫，供 `chepb-env-ai` 與未來其他專案以 git tag 鎖版引用。不放任何客戶或法規領域知識——那些留在各自消費端的 repo。

## 分層與依賴方向

`src/envai_core/{common,rag,pdf,ingest}`，依賴只能單向：

- `common` 不 import 其他三者。
- `rag`、`pdf` 可 import `common`，不得互相 import，也不得 import `ingest`。
- `ingest` 可 import `common`、`pdf`。

`rag/adapters/` 放真正碰 I/O 的實作（HTTP client、Postgres 字面格式化等）；`rag/` 其餘模組是純函式與值型別，不開連線、不呼叫外部服務。新增檔案前先判斷屬於哪一類，不要把兩者混進同一個模組。

## 這裡不放什麼

- 不放任何法規／裁罰／台灣地址或人名等業務或地區知識——這些留在消費端（如 `chepb-env-ai` 的 `shared/law_*`、`tw_address.py` 等）。
- 不放 golden-eval、業務門檻這類跟特定客戶資料綁定的測試；本倉測試只用合成測資。
- 新子套件前先確認它是「任何 RAG／文件清洗專案都會需要」，不是「這個客戶需要」。

## 版本與發布

semver tag（`vX.Y.Z`），消費端以 `uv.sources` 的 `git + tag` 鎖版；不上 PyPI／GitHub Packages，除非真的出現需要 `pip install` 體驗的外部消費者。

## 從 chepb-env-ai 搬遷時

逐檔搬（不整批），每支搬完在消費端跑過完整測試即視為一次完成的變更，不留轉發殼／facade 模組掩護尚未搬完的依賴——那會讓 import-linter 看不到真實依賴形狀，之後更難判斷還剩多少要搬。
