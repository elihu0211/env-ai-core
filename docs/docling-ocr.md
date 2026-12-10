# Docling 外掛

呼叫端把本套件的辨字引擎接到 Docling。引擎契約見 [辨字](ingest.md)，哪些頁要辨見 [PDF](pdf.md)。extra 見 [依賴](packaging.md)。

entry point 群組 `docling`，名稱 `envai_ocr`，目標 `rag_ocr_core.ingest.docling_ocr`。Docling 只在 `allow_external_plugins=True` 時載入它。外掛類別在 `plugin_classes()` 第一次被呼叫時才定義，沒裝 Docling 也能 import 這個模組。

```mermaid
---
config:
  look: neo
---
sequenceDiagram
    autonumber
    participant App as 呼叫端
    participant Docling as Docling
    participant Plugin as envai_ocr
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
| `OCR_KIND` | `envai_ocr` |
| `OCR_SCALE` | `3`（216 dpi） |
| `OcrJob.ocr_pages` | 1 起算的頁集合；`None` 表示每一頁 |
| `OcrJob.engine` | 呼叫端注入的 `OcrEngine`，無全域單例 |
| `OcrOptions.mode` | 維持預設。辨字頁由外掛清掉該頁 PDF 文字格。設 `FULL_PAGE` 時 Docling 2.146 起整份都不取 PDF 文字格（docling#4058） |
| `OcrJob.results` | 頁碼 → (`OcrPage`, 每 pt 的像素 `(x, y)`) |
| 任務掛載 | `OcrOptions._job`。OCR 在另一條執行緒，`ContextVar` 到不了。`ocr_job` 禁止巢狀 |

`ocr_options` 要取 converter 實際持有的那一個：`converter.format_to_options[InputFormat.PDF].pipeline_options.ocr_options`。
