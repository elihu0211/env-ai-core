# 辨字

呼叫端查整份 PDF 讀取、整頁辨字、固定版面表單與評分。字框換算見 [PDF](pdf.md)，接到 Docling 見 [Docling 外掛](docling-ocr.md)。extra 見 [依賴](packaging.md)。

`OcrEngine.recognize` 吃 BGR 影像，回 `OcrPage`（`texts`、`scores`、`word_results`、`line_boxes` 逐行對齊）。`OcrEngine`、`OcrPage`、`create_ocr_engine` 不載入 `rapidocr`；`RapidOcrEngine.recognize` 才載入模型。整頁偵測預設 `ppocrv6_small`，框的信心門檻 `det_box_thresh` 是 0.3，外擴倍率 `unclip_ratio` 是 1.6。同一列重疊而左右排反的相鄰兩行由 `reading_order` 對調。裁下單格的 `cell_engine` 用 `ppocrv5_mobile`。辨識是 PP-OCRv6 small，推論是 ONNX Runtime。`register_ocr_engine` 在程序內替換 `kind`。

| 進入點 | 行為 | extra |
|---|---|---|
| `create_ocr_engine` | 預設 `kind="rapidocr"` | `ocr`（呼叫 `recognize` 時） |
| `RapidOcrConfig.banned_chars` | 限定解碼：呼叫端傳入的禁字在辨識模型的計算圖裡歸零 | `ocr` |
| `keep_line` | 含漢字的行保留；非漢字行要達到信心門檻（預設 0.6） | 無 |
| `align` | 掃描頁對空白表；相符特徵點少於 30 拋 `AlignmentError` | `form` |
| `read_cells` | 一格一格辨；格子置中墊到 736 px | `form` |
| `render_pages` | PDF 逐頁渲染成 BGR 影像，供 `read_cells` | `form` |
| `DocumentReader.read` | 整份 PDF 逐頁回 `PageReading` | `docling`，另裝完整的 `docling` |
| `PageLayout` 與其框 | 一頁的閱讀順序、區塊框、表格格子框、辨字結果 | 無 |
| `TableStructure` | 表格結構。預設 `ACCURATE`（TableFormer accurate）；`HIGH` 是只認表的 granite-vision，生成長度沒有上限 | 無 |
| `build_converter` | 一段頁用的 Docling converter：外部外掛、預設 TableFormer accurate、CPU | `docling` |
| `parse_page_range` | 轉第 *first*～*last* 頁，只交框；沒傳引擎就用 `create_ocr_engine()` | `docling`，另裝完整的 `docling`；預設引擎的 `recognize` 另要 `ocr` |
| `char_accuracy` | 字元正確率；答案逐行比對，不受讀序影響 | 無 |
| `field_outcome` | 欄位值分成對、會攔下、未攔下 | 無 |

`Cell.name` 的語意與值的清洗在呼叫端。`form` 直接 import `cv2`。

## 一段頁的版面

`layout` 只有框，不 import Docling。`parse_page_range` 一次轉一段頁，回 `PageLayout`；文字不取 `item.text`，呼叫端用逐字序列填內文。表名是例外，取 `caption_text`。沒傳引擎就用 `create_ocr_engine()`，不含禁字。

```python
from pathlib import Path

from rag_ocr_core.ingest.docling_layout import build_converter, parse_page_range

converter = build_converter()
pages = parse_page_range(converter, Path("scan.pdf"), 1, 8, frozenset({3, 4}), ocr_engine=engine)
```

## 整份 PDF

```python
from pathlib import Path

from rag_ocr_core.ingest.document import DocumentReader

reader = DocumentReader(min_score=0.8)
for page in reader.read(Path("scan.pdf"), pages=range(1, 4)):
    print(page.markdown)
    print(page.low_confidence, page.unread, page.failure)  # 交人工覆核
```

`DocumentReader` 逐頁用 `page_has_usable_text` 決定要不要辨字，文字層超量的頁先點陣化。載一次模型、讀多份檔，不可並行呼叫。表格與 `build_converter` 相同，預設 `TableStructure.ACCURATE`；要只認表的 granite-vision 就傳 `table=TableStructure.HIGH`。
