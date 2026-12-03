# env-ai-core

跨專案共用的資料清洗與 RAG 核心函式庫，自 `chepb-env-ai` backend 抽取成與法規領域無關的通用部分。

## 套件分層

| 子套件 | 內容 | 依賴重量 |
|---|---|---|
| `envai_core.common` | 例外轉文字、回應契約基底、取消訊號、schema 快取等通用工具 | 極輕 |
| `envai_core.rag` | RRF 融合、精排、收斂去重、排序指標、知識庫儲存抽象與 Port；I/O adapter 另放 `rag/adapters/` | 輕（純函式與值型別，不碰 I/O） |
| `envai_core.pdf` | PDF 結構還原：文字層、字形、幾何、表格重建 | 中（`pypdf`／`pdfplumber`／`pypdfium2`） |
| `envai_core.ingest` | 文件解析管線：切塊、OCR、Docling 版面分析 | 重（`docling`＋`torch`-cpu） |

依賴方向：`common` 不依賴任何人；`rag`／`pdf` 可依賴 `common`；`ingest` 可依賴 `common`＋`pdf`；禁止反向。

## 現況

骨架階段，尚未搬入實際程式碼。搬遷清單與順序見 `chepb-env-ai` backend 的 `docs/rag.md` 階段表與本倉的遷移規劃。

## 如何被消費

正式依賴走 git tag 鎖版（不經 PyPI）：

```toml
[project]
dependencies = ["envai-core"]

[tool.uv.sources]
envai-core = { git = "https://github.com/elihu0211/env-ai-core", tag = "v0.1.0" }
```

本機同時開發兩個倉時，用不進版控的本機覆寫指向本機路徑（`path = "../env-ai-core", editable = true`）。

## Extras

- `envai-core[pdf]`：PDF 結構還原所需的解析套件。
- `envai-core[ingest]`：疊加文件解析管線（含 `docling`／`torch`-cpu），目前為空殼，搬入程式碼時一併補依賴。
