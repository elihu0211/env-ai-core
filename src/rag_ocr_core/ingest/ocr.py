"""通用整頁辨字契約、RapidOCR 實作與薄工廠。

分層定位：
- ``OcrPage``、``OcrWord``、``OcrEngine`` 為純型別與 Protocol，不依賴 ``rapidocr``，
  消費端與測試可直接用於依賴注入而不必安裝重型推論套件。
- ``RapidOcrEngine`` 封裝 PP-OCR 偵測（預設 v6 small，可選 v5 mobile）與 PP-OCRv6 small 辨識（ONNX Runtime），
  延遲到第一次辨字時載入模型；任何一步載入失敗直接拋錯，不靜默降級。
- 限定解碼（``BanCharsDecoder``）為可選策略：由消費端依目標語系傳入 ``banned_chars``，
  本模組不內建特定地區或客戶字表。
- ``create_ocr_engine`` / ``register_ocr_engine`` 提供輕量工廠，消費端可在啟動點
  替換實作（例如 VLM 辨字或測試替身），不引入額外 DI 框架。
"""

from __future__ import annotations

import contextlib
import math
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, get_args, runtime_checkable

type OcrWord = tuple[str, float, Sequence[Sequence[float]]]
type OcrEngineFactory = Callable[..., OcrEngine]
type DetModel = Literal["ppocrv5_mobile", "ppocrv6_small"]

# 偵測模型 → rapidocr 的 (OCRVersion, ModelType) 成員名稱。
_DET_MODELS = {"ppocrv5_mobile": ("PPOCRV5", "MOBILE"), "ppocrv6_small": ("PPOCRV6", "SMALL")}


@dataclass(frozen=True, slots=True)
class OcrPage:
    """一張影像的辨字結果；四個行級序列逐行對齊。

    ``word_results`` 為影像像素、左上原點（對齊 ``rag_ocr_core.pdf.glyphs.OcrWord``）。
    """

    image_size: tuple[int, int]
    """(寬, 高) 像素。"""
    texts: tuple[str, ...]
    scores: tuple[float, ...]
    word_results: tuple[tuple[OcrWord, ...], ...]
    line_boxes: tuple[tuple[tuple[float, float], ...], ...]
    """每行的四點框（影像像素），供版面分群或座標回溯使用。"""


@runtime_checkable
class OcrEngine(Protocol):
    """整頁辨字引擎契約。輸入 BGR 影像陣列，回傳逐行與逐字座標結果。"""

    def recognize(self, image_bgr: Any) -> OcrPage: ...


def load_banned_chars(*paths: Path) -> str:
    """從一或多個文字檔讀取禁字清單（略過空行與 ``#`` 開頭註解行）。"""
    chunks: list[str] = []
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                chunks.append(stripped)
    return "".join(chunks)


def banned_indices(char_to_index: dict[str, int], chars: str) -> list[int]:
    """回傳 ``chars`` 在辨識字表中的排序索引。``chars`` 非空卻完全未命中字表時拋錯。"""
    if not chars:
        return []
    indices = sorted({char_to_index[c] for c in chars if c in char_to_index})
    if not indices:
        raise RuntimeError("no banned characters found in the recognition dictionary")
    return indices


def has_han(text: str) -> bool:
    """文字是否含漢字（CJK 統一表意文字與相容表意文字）。"""
    return any("\u3400" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" for ch in text)


def keep_line(text: str, score: float, *, non_han_min_score: float = 0.6) -> bool:
    """決定是否保留辨識行。

    含漢字的行不設分數門檻（避免低分但辨對的繁體字被清掉）；
    不含漢字且分數低於 ``non_han_min_score`` 的行丟棄（濾除裝訂線或空白框的英數雜訊）。
    """
    return bool(text) and (has_han(text) or score >= non_han_min_score)


def onnx_threads() -> int:
    """回傳對齊容器 cgroup CPU 配額的 ONNX Runtime 執行緒數，避免超額排程。"""
    cores = os.cpu_count() or 1
    with contextlib.suppress(OSError, ValueError):
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text(encoding="utf-8").split()
        if quota != "max":
            cores = min(cores, math.ceil(int(quota) / int(period)))
    return max(cores, 1)


def reading_order(boxes: Sequence[Sequence[Sequence[float]]]) -> list[int]:
    """回傳行框的閱讀順序（索引）：只對調相鄰、同一列、水平重疊而左右排反的兩框。

    RapidOCR 依框頂排序，同一列兩框的框頂差得多時左右會排反（寬字距的標題常見）。
    整頁按列重排會把多欄表格的儲存格打散，所以不做。
    """

    def extent(box: Sequence[Sequence[float]]) -> tuple[float, float, float, float]:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        return min(xs), max(xs), (min(ys) + max(ys)) / 2, max(ys) - min(ys)

    order = list(range(len(boxes)))
    for i in range(len(order) - 1):
        left, _, middle, height = extent(boxes[order[i]])
        next_left, next_right, next_middle, next_height = extent(boxes[order[i + 1]])
        if abs(middle - next_middle) <= min(height, next_height) / 2 and next_left < left < next_right:
            order[i], order[i + 1] = order[i + 1], order[i]
    return order


class BanCharsDecoder:
    """包裝 CTC 解碼器：取最大機率前把禁用字索引的機率歸零，不改動呼叫端陣列。"""

    def __init__(self, inner: Any, indices: Sequence[int]) -> None:
        self._inner = inner
        self._indices = list(indices)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def __call__(self, preds: Any, *args: Any, **kwargs: Any) -> Any:
        masked = preds.copy()
        masked[:, :, self._indices] = 0.0
        return self._inner(masked, *args, **kwargs)


@dataclass(frozen=True, slots=True)
class RapidOcrConfig:
    """``RapidOcrEngine`` 參數。預設值給整頁辨字用；辨識固定用 PP-OCRv6 small。"""

    threads: int | None = None
    banned_chars: str = ""
    """限定解碼要排除的字元集合；空字串表示不限制。"""
    max_side_len: int = 2000
    """整頁影像長邊上限（RapidOCR ``Global.max_side_len``）：超過就整張縮小，偵測與辨識都用縮小後的影像。
    放寬到讓約 216 dpi 的 A4 不縮小，字元錯誤率差不到 0.3 個百分點、反而慢約 6%，所以維持 RapidOCR 預設。"""
    rec_min_width: int = 320
    rec_batch_num: int = 6
    non_han_min_score: float = 0.6
    use_cls: bool = False
    det_model: DetModel = "ppocrv6_small"
    """偵測模型。整頁用 v6 small 的字元正確率略高於 v5 mobile（差不到 1 個百分點）；裁下的單格相反，
    v6 small 信心高的錯值較多，所以 ``form.cell_engine`` 用 ``ppocrv5_mobile``。"""
    det_box_thresh: float = 0.3
    """偵測框的信心門檻（RapidOCR ``Det.box_thresh``）。比 RapidOCR 預設的 0.5 低：能框到較多單獨一個數字
    與表格裡的佔位符號，多讀的雜訊增加很少。"""

    def __post_init__(self) -> None:
        if self.det_model not in _DET_MODELS:
            known = ", ".join(get_args(DetModel.__value__))
            raise ValueError(f"unknown det_model {self.det_model!r}; expected one of: {known}")


class RapidOcrEngine:
    """以 RapidOCR（ONNX Runtime）執行整頁辨字。

    執行緒安全地延遲載入模型；``recognize`` 本身共用 ONNX session，不可同時並行呼叫。
    """

    def __init__(self, config: RapidOcrConfig | None = None) -> None:
        self._config = config or RapidOcrConfig()
        self._engine: Any = None
        self._lock = threading.Lock()

    @property
    def config(self) -> RapidOcrConfig:
        return self._config

    def _load(self) -> Any:
        with self._lock:
            if self._engine is None:
                from rapidocr import ModelType, OCRVersion, RapidOCR

                cfg = self._config
                det_version, det_size = _DET_MODELS[cfg.det_model]
                engine = RapidOCR(
                    params={
                        "Det.ocr_version": getattr(OCRVersion, det_version),
                        "Det.model_type": getattr(ModelType, det_size),
                        "Det.box_thresh": cfg.det_box_thresh,
                        "Rec.ocr_version": OCRVersion.PPOCRV6,
                        "Rec.model_type": ModelType.SMALL,
                        "Global.use_cls": cfg.use_cls,
                        "Global.max_side_len": cfg.max_side_len,
                        "Rec.rec_img_shape": [3, 48, cfg.rec_min_width],
                        "Rec.rec_batch_num": cfg.rec_batch_num,
                        "EngineConfig.onnxruntime.intra_op_num_threads": cfg.threads or onnx_threads(),
                        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                    }
                )
                if cfg.banned_chars:
                    # RapidOCR 沒有公開的解碼掛鉤：限定解碼要包住辨識模型的 postprocess_op，
                    # 而 3.10 起模型延遲到第一次辨字才建，只能先用它的載入方法建出辨識模型。
                    rec = engine._load_rec_model()
                    indices = banned_indices(rec.postprocess_op.dict, cfg.banned_chars)
                    rec.postprocess_op = BanCharsDecoder(rec.postprocess_op, indices)
                self._engine = engine
            return self._engine

    def recognize(self, image_bgr: Any) -> OcrPage:
        engine = self._load()
        height, width = int(image_bgr.shape[0]), int(image_bgr.shape[1])
        out = engine(image_bgr, return_word_box=True, return_single_char_box=True, text_score=0.0)
        texts: list[str] = []
        scores: list[float] = []
        words: list[tuple[OcrWord, ...]] = []
        boxes: list[tuple[tuple[float, float], ...]] = []
        min_score = self._config.non_han_min_score
        for index, text in enumerate(out.txts or ()):
            score = float(out.scores[index])
            if not keep_line(text, score, non_han_min_score=min_score):
                continue
            texts.append(text)
            scores.append(score)
            words.append(tuple((str(w[0]), float(w[1]), w[2]) for w in out.word_results[index]))
            boxes.append(tuple((float(p[0]), float(p[1])) for p in out.boxes[index]))
        order = reading_order(boxes)
        return OcrPage(
            (width, height),
            tuple(texts[i] for i in order),
            tuple(scores[i] for i in order),
            tuple(words[i] for i in order),
            tuple(boxes[i] for i in order),
        )


_FACTORIES: dict[str, OcrEngineFactory] = {
    "rapidocr": RapidOcrEngine,
}


def register_ocr_engine(kind: str, factory: OcrEngineFactory) -> None:
    """註冊自訂辨字引擎工廠（例如 VLM 辨字實作）。"""
    key = kind.strip().lower()
    if not key:
        raise ValueError("ocr engine kind must not be empty")
    _FACTORIES[key] = factory


def registered_ocr_engines() -> tuple[str, ...]:
    """回傳目前已註冊的辨字引擎名稱（排序後）。"""
    return tuple(sorted(_FACTORIES))


def create_ocr_engine(kind: str = "rapidocr", **kwargs: Any) -> OcrEngine:
    """依 ``kind`` 建立辨字引擎實例。未知類型直接拋 ``ValueError``。"""
    key = kind.strip().lower()
    factory = _FACTORIES.get(key)
    if factory is None:
        known = ", ".join(registered_ocr_engines())
        raise ValueError(f"unknown ocr engine kind {kind!r}; registered: {known}")
    return factory(**kwargs)
