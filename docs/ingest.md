# 辨字

呼叫端查整頁辨字與固定版面表單。字框換算見 [PDF](pdf.md)，接到 Docling 見 [Docling 外掛](docling-ocr.md)。extra 見 [依賴](packaging.md)。

`OcrEngine.recognize` 吃 BGR 影像，回 `OcrPage`（`texts`、`scores`、`word_results`、`line_boxes` 逐行對齊）。`OcrEngine`、`OcrPage`、`create_ocr_engine` 不載入 `rapidocr`；`RapidOcrEngine.recognize` 才載入模型。整頁偵測預設 `ppocrv6_small`，框的信心門檻 `det_box_thresh` 是 0.3。同一列重疊而左右排反的相鄰兩行由 `reading_order` 對調。裁下單格的 `cell_engine` 用 `ppocrv5_mobile`。辨識是 PP-OCRv6 small，推論是 ONNX Runtime。`register_ocr_engine` 在程序內替換 `kind`。

| 進入點 | 行為 | extra |
|---|---|---|
| `create_ocr_engine` | 預設 `kind="rapidocr"` | `ocr`（呼叫 `recognize` 時） |
| `BanCharsDecoder` | 可選；禁字由呼叫端傳入 | `ocr` |
| `keep_line` | 含漢字的行保留；非漢字行要達到信心門檻（預設 0.6） | 無 |
| `align` | 掃描頁對空白表；相符特徵點少於 `MIN_MATCHES`（30）拋 `AlignmentError` | `form` |
| `read_cell`、`read_cells` | 一格一格辨；格子置中墊到 `CANVAS`（736 px） | `form` |

`Cell.name` 的語意與值的清洗在呼叫端。`form` 直接 import `cv2`。
