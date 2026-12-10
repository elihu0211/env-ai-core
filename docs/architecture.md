# 架構

呼叫端查套件邊界與 import 方向。進入點分別在 [PDF](pdf.md)、[檢索](rag.md)、[辨字](ingest.md)、[Docling 外掛](docling-ocr.md)、[common](common.md)。執行期套件見 [依賴](packaging.md)。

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
        Box["box"]
        GlyphText["glyph_text"]
        Grouping["line_grouping"]
        Runs["line_runs"]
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
| `rag_ocr_core.rag` | `fusion`、`rerank`、`selection`、`metrics`、`kb_store` | `common` | 無 |
| `rag_ocr_core.pdf` | `box`、`glyph_text`、`line_grouping`、`line_runs`、`text_layer`、`glyphs`、`rasterize`、`page_furniture` | `common` | `pdf` extra；前四個模組除外 |
| `rag_ocr_core.ingest` | `ocr`、`form`、`docling_ocr` | `common`、`pdf` | 見 [依賴](packaging.md) |
