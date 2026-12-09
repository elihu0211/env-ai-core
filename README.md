# env-ai-core

跨專案共用的資料清洗與 RAG 核心函式庫，自 `chepb-env-ai` backend 抽取成與法規領域無關的通用部分。

## 套件分層

| 子套件 | 內容 | 依賴重量 |
|---|---|---|
| `envai_core.common` | 回應契約基底、取消訊號、schema 快取、可省略欄位宣告、例外轉文字、表格切塊格式等通用工具 | 極輕（只依賴 `pydantic`） |
| `envai_core.rag` | RRF 融合、精排、收斂去重、排序指標、知識庫儲存契約（`kb_store`：值型別、例外與 Port，只有契約、沒有實作）；I/O adapter 另放 `rag/adapters/` | 輕（純函式與值型別，不碰 I/O） |
| `envai_core.pdf` | PDF 結構還原：文字層預檢（`text_layer`）、逐字幾何（`text_geometry`、`glyphs`）、逐行座標（`line_geometry`）、整頁影像化（`rasterize`）、跨頁重複頁首頁尾（`page_furniture`）；表格重建待搬 | 中（`pypdfium2`＋`pillow`；表格重建會再加 `pdfplumber`） |
| `envai_core.ingest` | 文件解析管線：OCR 契約／RapidOCR 引擎／薄工廠（`ocr`）；切塊與 Docling 版面分析待搬 | 中～重（`ocr` 用 `rapidocr`＋`onnxruntime`；未來 `docling`＋`torch`-cpu） |

依賴方向：`common` 不依賴任何人；`rag`／`pdf` 可依賴 `common`；`ingest` 可依賴 `common`＋`pdf`；禁止反向。

## 現況

已搬入：`common`（`table_chunk_format`、取消訊號 `cancellation`、schema 快取 `schema_cache`、回應契約基底 `contract_model`、`omittable`、例外轉文字 `exc_text`）、`rag`（融合、精排、收斂、評估指標、知識庫儲存契約 `kb_store`）、`pdf`（文字層預檢、逐字幾何、逐行座標、整頁影像化、重複頁首頁尾）、`ingest`（OCR 契約／RapidOCR 實作／薄工廠 `ocr`）。`rag/adapters/`、`ingest` 其餘模組與 `pdf` 的表格重建尚未搬。已定案、尚未搬的模組落點見消費端 `chepb-env-ai` 的 `backend/docs/rag.md`「日後搬進核心庫的落點」。

## 如何被消費

正式依賴走 git tag 鎖版（不經 PyPI），`vX.Y.Z` 換成本倉要鎖的 tag：

```toml
[project]
dependencies = ["envai-core"]

[tool.uv.sources]
envai-core = { git = "https://github.com/elihu0211/env-ai-core", tag = "vX.Y.Z" }
```

本機同時開發兩個倉時，用不進版控的本機覆寫指向本機路徑（`path = "../env-ai-core", editable = true`）。

## Extras

- `envai-core[pdf]`：`envai_core.pdf` 所需的 `pypdfium2`、`pillow`。沒裝時除了純 Python 的 `envai_core.pdf.text_geometry`、`envai_core.pdf.line_geometry`，其餘 `pdf` 模組（`glyphs`、`text_layer`、`rasterize`、`page_furniture`）import 都會失敗。
- `envai-core[ocr]`：`envai_core.ingest.ocr` 所需的 `rapidocr`、`onnxruntime`。沒裝時仍可 import 契約（`OcrEngine`、`OcrPage`）與工廠、工具函式，只有呼叫 `RapidOcrEngine.recognize` 才會載入。
- `envai-core[ingest]`：疊加文件解析管線（涵蓋 `ocr`；搬入 Docling 版面分析時再補 `docling`／`torch`-cpu）。
