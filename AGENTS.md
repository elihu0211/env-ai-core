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

## 設計不變量：篩選只能看分數與重疊率，不看身分

`rag/` 下的篩選、排序、去重函式（`converge`、`dedupe_by_text_overlap`、`filter_by_rerank_score`、`rrf_scores` 等）只接受分數與文字重疊率作為訊號，刻意不留身分比對的參數——`document_id`／`chunk_id` 白名單或黑名單、同義詞表、把某個 LLM 判定結果當檢索判官。這類身分比對式的「減法」必然綁著消費端某個客戶或資料集的特例，放進這裡會透過 git tag 鎖版傳播給所有消費端，波及面比留在消費端自己的 repo 大得多。

這不是漏接的功能，是刻意的邊界：這類排除是消費端在呼叫前後自行過濾的策略（如 `chepb-env-ai` 排除結構化個資紀錄用的 `without_pii_records`），不是本倉的職責。新增或修改這些函式的參數時，先確認它是分數／重疊率的推導值——不是任何形式的 id 集合、名單或外部判官結果；若發現有這種需求，該加在消費端，不要加進這裡。

## 版本與發布

semver tag（`vX.Y.Z`），消費端以 `uv.sources` 的 `git + tag` 鎖版；不上 PyPI／GitHub Packages，除非真的出現需要 `pip install` 體驗的外部消費者。

## 從 chepb-env-ai 搬遷時

逐檔搬（不整批），每支搬完在消費端跑過完整測試即視為一次完成的變更，不留轉發殼／facade 模組掩護尚未搬完的依賴——那會讓 import-linter 看不到真實依賴形狀，之後更難判斷還剩多少要搬。

本倉是公開的，搬入前先去客戶化：

- 註解只留「為什麼取這個門檻」的道理與量級，不留實測出處——文件名稱與類型、份數、頁數、日期、環境名稱（正式區、staging）一律刪；原檔的量測紀錄留在消費端 git 歷史。
- 測試資料一律合成：不貼從真實文件逐字取出的內文、表格列、案號、地址或亂碼頁，用同字元類別的合成字串替代（如 `tests/pdf/test_text_layer.py` 的 `_unrelated_script_text`）。
- 搬完用 `grep -rn -i` 掃專案代號、客戶與領域詞確認沒有殘留。
