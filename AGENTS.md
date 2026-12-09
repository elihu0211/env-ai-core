# env-ai-core — agent guidance

跨專案共用的資料清洗與 RAG 核心函式庫，消費端以 git tag 鎖版引用。本倉**公開**，內容與客戶、法規領域無關。

## 依賴方向（沒有工具守門，靠 review）

- `common` 不 import 其他子套件。
- `rag`、`pdf` 可 import `common`；兩者不互相 import，也不 import `ingest`。
- `ingest` 可 import `common`、`pdf`。
- 碰 I/O 的實作（HTTP client、Postgres 字面格式化等）放 `rag/adapters/`；`rag/` 其餘模組是純函式與值型別。

## 範圍

- 收「任何 RAG／文件清洗專案都需要」的東西；法規、裁罰、台灣地址與人名這類業務或地區知識留在消費端。
- 測試只用合成測資；綁客戶資料的 golden eval 與業務門檻留在消費端。

## 不變量：篩選只看分數與重疊率

`rag/` 的篩選、排序、去重函式只接受分數與文字重疊率（及其推導值）作訊號。id 白名單或黑名單、同義詞表、LLM 判定結果這類比對身分的排除，是消費端在呼叫前後做的策略：它綁著特定資料集，放進這裡會隨 tag 傳給所有消費端。

## 版本與發布

semver tag（`vX.Y.Z`）；不上 PyPI／GitHub Packages，除非出現需要 `pip install` 的外部消費者。

## 從消費端搬程式進來

逐檔搬，每支在消費端跑完整測試才算完成。直接改呼叫端 import，不留轉發殼：facade 會讓消費端的 import-linter 看不到真實依賴。

搬入前去客戶化，搬完 `grep -rn -i` 掃專案代號、客戶與領域詞：

- 註解只留門檻取值的道理與量級；實測出處（文件名稱與類型、份數、頁數、日期、環境名稱）刪掉。
- 取自真實文件的內文、表格列、案號、地址與亂碼頁，換成同字元類別的合成字串。
