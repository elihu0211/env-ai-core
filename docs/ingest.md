# 辨字

呼叫端查整份 PDF 讀取、整頁辨字、固定版面表單與評分。字框換算見 [PDF](pdf.md)，接到 Docling 見 [Docling 外掛](docling-ocr.md)。extra 見 [依賴](packaging.md)。

`OcrEngine.recognize` 吃 BGR 影像，回 `OcrPage`（`texts`、`scores`、`word_results`、`line_boxes` 逐行對齊）。`OcrEngine`、`OcrPage`、`create_ocr_engine` 不載入 `rapidocr`；`RapidOcrEngine.recognize` 才載入模型。整頁偵測預設 `ppocrv6_small`，框的信心門檻 `det_box_thresh` 是 0.3。同一列重疊而左右排反的相鄰兩行由 `reading_order` 對調。裁下單格的 `cell_engine` 用 `ppocrv5_mobile`。辨識是 PP-OCRv6 small，推論是 ONNX Runtime。`register_ocr_engine` 在程序內替換 `kind`。

| 進入點 | 行為 | extra |
|---|---|---|
| `create_ocr_engine` | 預設 `kind="rapidocr"` | `ocr`（呼叫 `recognize` 時） |
| `RapidOcrConfig.banned_chars` | 限定解碼：呼叫端傳入的禁字在辨識模型的計算圖裡歸零 | `ocr` |
| `keep_line` | 含漢字的行保留；非漢字行要達到信心門檻（預設 0.6） | 無 |
| `align` | 掃描頁對空白表；相符特徵點少於 30 拋 `AlignmentError` | `form` |
| `read_cells` | 一格一格辨；格子置中墊到 736 px | `form` |
| `render_pages` | PDF 逐頁渲染成 BGR 影像，供 `read_cells` | `form` |
| `DocumentReader.read` | 整份 PDF 逐頁回 `PageReading` | `docling`，另裝完整的 `docling` |
| `char_accuracy` | 字元正確率；答案逐行比對，不受讀序影響 | 無 |
| `field_outcome` | 欄位值分成對、會攔下、未攔下 | 無 |

`Cell.name` 的語意與值的清洗在呼叫端。`form` 直接 import `cv2`。

## 整份 PDF

```python
from pathlib import Path

from rag_ocr_core.ingest.document import DocumentReader

reader = DocumentReader(min_score=0.8)
for page in reader.read(Path("scan.pdf"), pages=range(1, 4)):
    print(page.markdown)
    print(page.low_confidence, page.unread, page.failure)  # 交人工覆核
```

`DocumentReader` 逐頁用 `page_has_usable_text` 決定要不要辨字，文字層超量的頁先點陣化。載一次模型、讀多份檔，不可並行呼叫。
