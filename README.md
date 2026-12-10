# rag-ocr-core

## 架構

箭頭是 import 方向。`rag` 與 `pdf` 互不 import，`ingest` 不 import `rag`。

```mermaid
---
config:
  look: neo
  flowchart:
    curve: basis
    nodeSpacing: 28
    rankSpacing: 46
---
flowchart LR
    subgraph Host["呼叫端"]
        direction TB
        App["應用"]
        Adapter["I/O adapter"]
    end

    subgraph Ingest["ingest"]
        direction TB
        DoclingOcr["docling_ocr"]
        Form["form"]
        Ocr["ocr"]
    end

    subgraph Pdf["pdf"]
        direction TB
        TextLayer["text_layer"]
        Glyphs["glyphs"]
        Geometry["text_geometry"]
        Lines["line_geometry"]
        Raster["rasterize"]
        Furniture["page_furniture"]
    end

    subgraph Rag["rag"]
        direction TB
        Fusion["fusion"]
        Rerank["rerank"]
        Selection["selection"]
        Metrics["metrics"]
        Store["kb_store"]
    end

    subgraph Common["common"]
        direction TB
        Contract["contract_model"]
        Cancel["cancellation"]
        Schema["schema_cache"]
        Omit["omittable"]
        Exc["exc_text"]
        TableFmt["table_chunk_format"]
    end

    Host --> Ingest
    Host --> Pdf
    Host --> Rag
    Ingest --> Pdf
    Ingest --> Common
    Pdf --> Common
    Rag --> Common

    style Host fill:transparent,stroke:#D97706,stroke-width:1.5px
    style Ingest fill:transparent,stroke:#7C3AED,stroke-width:1.5px
    style Pdf fill:transparent,stroke:#2563EB,stroke-width:1.5px
    style Rag fill:transparent,stroke:#059669,stroke-width:1.5px
    style Common fill:transparent,stroke:#64748B,stroke-width:1.5px
```

| 套件 | 模組 | 可 import | 執行期依賴 |
|---|---|---|---|
| `rag_ocr_core.common` | `contract_model`、`cancellation`、`schema_cache`、`omittable`、`exc_text`、`table_chunk_format` | 無 | `pydantic` |
| `rag_ocr_core.rag` | `fusion`、`rerank`、`selection`、`metrics`、`kb_store`；I/O 放 `rag/adapters/` | `common` | 無 |
| `rag_ocr_core.pdf` | `text_geometry`、`line_geometry`、`text_layer`、`glyphs`、`rasterize`、`page_furniture` | `common` | `pdf` extra；前兩個模組除外 |
| `rag_ocr_core.ingest` | `ocr`、`form`、`docling_ocr` | `common`、`pdf` | 見「依賴」 |

`kb_store` 是資料集、文件、切片與原檔的值型別和 `Protocol`。檢索查詢不在這個模組。`rag/adapters/` 目前沒有實作。

## 頁面分流

文字層預檢與點陣化決定一頁走抽字還是辨字。頁碼 1 起算。

```mermaid
---
config:
  look: neo
  flowchart:
    curve: basis
    nodeSpacing: 28
    rankSpacing: 46
---
flowchart TB
    Page["PdfPage"] --> Usable{"page_has_usable_text"}
    Usable -->|"否"| Raster["rasterize_pages"]
    Usable -->|"是"| Overloaded{"text_layer_overloaded"}
    Overloaded -->|"是"| Raster
    Overloaded -->|"否"| Layer["text_layer_glyphs"]
    Raster --> Engine["OcrEngine.recognize"]
    Engine --> OcrGlyphs["ocr_glyphs"]
    Layer --> Region["glyphs_in_region"]
    OcrGlyphs --> Region
    Region --> Runs["line_runs"]
```

| 函式 | 行為 | extra |
|---|---|---|
| `pdf_has_no_text_layer` | 整份抽不出可用文字 | `pdf` |
| `page_has_usable_text` | 該頁文字層可直接取字；亂碼文字層算不可用 | `pdf` |
| `page_is_pure_text` | 該頁沒有要改走辨字的影像 | `pdf` |
| `text_layer_overloaded` | 內容流塞了整份文件的文字，看得見的字只占其中一部分 | `pdf` |
| `rasterize_pages` | 指定頁換成同尺寸灰階 JPEG 點陣頁，其餘頁原樣寫出 | `pdf` |
| `text_layer_glyphs` | pdfium 逐字 unicode 與緊框，使用者空間，不受 crop box 與 `/Rotate` 影響 | `pdf` |
| `ocr_glyphs` | RapidOCR 單字框由像素換回使用者空間 | `pdf` |
| `glyphs_in_region`、`partition_glyphs` | 依框取字或把字分進多個框 | `pdf` |
| `line_rects`、`line_groups`、`separable_glyphs` | 字框併行；純 Python | 無 |
| `line_runs`、`region_run`、`sentence_rects` | `GlyphText` 到 `LineRun`，再切句子矩形 | 無 |
| `detect_repeated_furniture` | 多頁頁緣帶裡重複的頁首頁尾 | `pdf` |

## 呼叫面

### 檢索

篩選、排序、去重的訊號是分數與字元 n-gram 重疊係數。`RRF_K = 60`。重疊係數是交集大小除以較小集合的大小，n-gram 預設 10。

| 階段 | 進入點 | 行為 |
|---|---|---|
| 融合 | `rrf_scores` | 各通道名次從 1 起，分數 Σ w／(k + rank)；`weights` 省略時每路為 1；回傳依鍵首次出現的順序，未排序 |
| 精排 | `filter_by_rerank_score` | `RerankResult.index` 指回輸入位置；分數低於 `tau` 的捨棄；同分用 `tiebreak_key` |
| 精排 | `rerank_fail_open` | `RerankUnavailableError` 或超過 `timeout_s`（預設 20 秒）時回 `None` |
| 收斂 | `converge` | 精排分數排序 → `fold_flattened_tables` → τ → `dedupe_by_text_overlap` → top-k；`ranked` 為 `None` 時改走 hybrid 分數，不去重 |
| 目錄 | `is_table_of_contents_chunk` | 同一段內點線頁碼至少 `MIN_TOC_ENTRIES`（3）筆 |
| 指標 | `hit_at`、`reciprocal_rank`、`mean_reciprocal_rank`、`ndcg` | 名次或增益序列算成純量 |
| 儲存 | `KbStorePort` | 合成 `KbDatasetStorePort`、`KbDocumentStorePort`、`KbChunkAdminPort`、`KbStatsPort`；另有 `KbSourceStorePort`、`KbChunkEncoderPort` |

`upsert_document` 把文件與全部切片放在同一個寫入。分段寫入是 `stage_chunks` 再 `publish_staged`：暫存世代 `available` 為 false，發佈前不會被檢索到。

### 辨字

`OcrEngine.recognize` 吃 BGR 影像，回 `OcrPage`（`texts`、`scores`、`word_results`、`line_boxes` 逐行對齊）。`OcrEngine`、`OcrPage`、`create_ocr_engine` 不載入 `rapidocr`；`RapidOcrEngine.recognize` 才載入模型。整頁偵測預設 `ppocrv6_small`、框的信心門檻 `det_box_thresh` 0.3；裁下單格的 `cell_engine` 改用 `ppocrv5_mobile`；同一列重疊而左右排反的兩行會對調；辨識是 PP-OCRv6 small，推論是 ONNX Runtime。`register_ocr_engine` 在程序內替換 `kind`。

| 進入點 | 行為 | extra |
|---|---|---|
| `create_ocr_engine` | 預設 `kind="rapidocr"` | `ocr`（呼叫 `recognize` 時） |
| `BanCharsDecoder` | 可選；禁字由呼叫端傳入 | `ocr` |
| `keep_line` | 含漢字的行保留；非漢字行要達到信心門檻（預設 0.6） | 無 |
| `align` | 掃描頁對空白表；相符特徵點少於 `MIN_MATCHES`（30）拋 `AlignmentError` | `form` |
| `read_cell`、`read_cells` | 一格一格辨；格子置中墊到 `CANVAS`（736 px） | `form` |

`Cell.name` 的語意與值的清洗在呼叫端。`form` 直接 import `cv2`。

### common

| 模組 | 進入點 | 行為 |
|---|---|---|
| `contract_model` | `ContractModel` | 回應契約用的 Pydantic 基底 |
| `cancellation` | `is_external_cancellation`、`cancel_and_wait` | 分辨外部取消，並取消後等待 |
| `schema_cache` | `memoize_model_json_schema` | 記住 `model_json_schema` |
| `omittable` | `omitted` | 可省略欄位的缺席值 |
| `exc_text` | `describe_exc` | 例外轉成有長度上限的文字 |
| `table_chunk_format` | `table_chunk_text`、`pack_table_rows`、`is_table_chunk` | `【表格】` 切塊的標題、列與原文對照 |

## Docling OCR 外掛

entry point 群組 `docling`，名稱 `rag_ocr`，目標 `rag_ocr_core.ingest.docling_ocr`。Docling 只在 `allow_external_plugins=True` 時載入它。外掛類別在 `plugin_classes()` 第一次被呼叫時才定義，沒裝 Docling 也能 import 這個模組。

```mermaid
---
config:
  look: neo
---
sequenceDiagram
    autonumber
    participant App as 呼叫端
    participant Docling as Docling
    participant Plugin as rag_ocr
    participant Engine as OcrEngine

    App->>Docling: allow_external_plugins=True
    App->>Docling: ocr_options()
    App->>Plugin: ocr_job(options, OcrJob)
    loop 每一頁
        alt ocr_wanted
            Plugin->>Engine: recognize
            Engine-->>Plugin: OcrPage
            Plugin-->>Docling: 清掉該頁 PDF 文字格後的 TextCell
            Plugin-->>App: OcrJob.results
        else 不辨字
            Docling-->>App: 該頁 PDF 文字格保留
        end
    end
```

| 參數 | 值 |
|---|---|
| `OCR_KIND` | `rag_ocr` |
| `OCR_SCALE` | `3`（216 dpi） |
| `OcrJob.ocr_pages` | 1 起算的頁集合；`None` 表示每一頁 |
| `OcrJob.engine` | 呼叫端注入的 `OcrEngine`，無全域單例 |
| `OcrOptions.mode` | 維持預設。辨字頁由外掛清掉該頁 PDF 文字格。設 `FULL_PAGE` 時 Docling 2.146 起整份都不取 PDF 文字格（docling#4058） |
| `OcrJob.results` | 頁碼 → (`OcrPage`, 每 pt 的像素 `(x, y)`) |
| 任務掛載 | `OcrOptions._job`。OCR 在另一條執行緒，`ContextVar` 到不了。`ocr_job` 禁止巢狀 |

`ocr_options` 要取 converter 實際持有的那一個：`converter.format_to_options[InputFormat.PDF].pipeline_options.ocr_options`。

## 依賴

| | |
|---|---|
| 發行名稱 | `rag-ocr-core` |
| import | `rag_ocr_core` |
| Python | `>=3.14` |
| 發布 | git tag `vX.Y.Z` |

| extra | 解鎖 | 套件 |
|---|---|---|
| （基底） | `common`、`rag`、`pdf.text_geometry`、`pdf.line_geometry`、`ingest.ocr` 的型別與工廠 | `pydantic` |
| `pdf` | 其餘 `pdf` 模組 | `pypdfium2`、`pillow` |
| `ocr` | `RapidOcrEngine.recognize` | `rapidocr`、`onnxruntime` |
| `form` | `ingest.form` | `ocr`、`numpy`、`opencv-python-headless` |
| `docling` | `plugin_classes` 裡的外掛類別 | `ocr`、`docling-slim`（不含 `torch`） |
| `ingest` | `ocr`、`form`、`docling` | 上面三個 extra |

版面與表格模型用的完整 `docling`，以及 `torch` 的 index，由呼叫端宣告。

```toml
[project]
dependencies = ["rag-ocr-core"]

[tool.uv.sources]
rag-ocr-core = { git = "https://github.com/elihu0211/rag-ocr-core", tag = "vX.Y.Z" }
```

本機改這個套件時，path 指到 checkout（這段不進版控）：

```toml
[tool.uv.sources]
rag-ocr-core = { path = "/path/to/local/checkout", editable = true }
```
