# rag-ocr-core

任何專案都能依賴的 RAG 與 OCR 函式庫。檢索的融合、精排與收斂，PDF 的文字幾何，以及整頁辨字與 Docling 外掛，都在這個套件。領域詞彙、儲存引擎與版面模型由各專案自己接。

發行名稱是 `rag-ocr-core`，import 為 `rag_ocr_core`。

## 套件分層

| 子套件 | 內容 | 依賴重量 |
|---|---|---|
| `rag_ocr_core.common` | 回應契約基底、取消訊號、schema 快取、可省略欄位宣告、例外轉文字、表格切塊格式等通用工具 | 極輕（只依賴 `pydantic`） |
| `rag_ocr_core.rag` | RRF 融合、精排、收斂去重、排序指標、知識庫儲存契約（`kb_store`：值型別、例外與 Port，只有契約、沒有實作）；I/O adapter 另放 `rag/adapters/` | 輕（純函式與值型別，不碰 I/O） |
| `rag_ocr_core.pdf` | PDF 結構還原：文字層預檢（`text_layer`）、逐字幾何（`text_geometry`、`glyphs`）、逐行座標（`line_geometry`）、整頁影像化（`rasterize`）、跨頁重複頁首頁尾（`page_furniture`） | 中（`pypdfium2`＋`pillow`） |
| `rag_ocr_core.ingest` | 文件解析：OCR 契約／RapidOCR 引擎／薄工廠（`ocr`）、固定版面表單逐格辨識（`form`）、Docling OCR 外掛（`docling_ocr`） | 中～重（`rapidocr`＋`onnxruntime`；`form` 加 `opencv`；`docling_ocr` 用不帶 `torch` 的 `docling-slim`） |

依賴方向：`common` 不依賴其他子套件；`rag` 與 `pdf` 可依賴 `common`，兩者不互相依賴，也不依賴 `ingest`；`ingest` 可依賴 `common` 與 `pdf`。禁止反向。

## 如何依賴

正式依賴走 git tag，不上 PyPI。`vX.Y.Z` 換成要鎖的 tag：

```toml
[project]
dependencies = ["rag-ocr-core"]

[tool.uv.sources]
rag-ocr-core = { git = "https://github.com/elihu0211/rag-ocr-core", tag = "vX.Y.Z" }
```

本機改這個套件時，用 path 指到 checkout（這段不進版控）：

```toml
[tool.uv.sources]
rag-ocr-core = { path = "/path/to/local/checkout", editable = true }
```

## Extras

- `rag-ocr-core[pdf]`：`rag_ocr_core.pdf` 所需的 `pypdfium2`、`pillow`。沒裝時除了純 Python 的 `rag_ocr_core.pdf.text_geometry`、`rag_ocr_core.pdf.line_geometry`，其餘 `pdf` 模組（`glyphs`、`text_layer`、`rasterize`、`page_furniture`）import 都會失敗。
- `rag-ocr-core[ocr]`：`rag_ocr_core.ingest.ocr` 所需的 `rapidocr`、`onnxruntime`。沒裝時仍可 import 契約（`OcrEngine`、`OcrPage`）與工廠、工具函式，只有呼叫 `RapidOcrEngine.recognize` 才會載入。
- `rag-ocr-core[form]`：`rag_ocr_core.ingest.form` 所需的 `numpy`、`opencv-python-headless`（涵蓋 `ocr`）。
- `rag-ocr-core[docling]`：`rag_ocr_core.ingest.docling_ocr` 所需的 `docling-slim`（涵蓋 `ocr`）。要做版面與表格分析的專案另裝完整的 `docling`，`torch` 的來源 index 也由該專案指定。
- `rag-ocr-core[ingest]`：整條文件解析（涵蓋 `ocr`、`form`、`docling`）。

## Docling OCR 外掛

本套件以 entry point 群組 `docling` 註冊外掛（`kind` 為 `envai_ocr`），依賴端不必另外宣告。Docling 只在 `allow_external_plugins=True` 時載入它；沒開的話會記一行警告說外掛未載入。用法見 `rag_ocr_core.ingest.docling_ocr` 的模組說明。
