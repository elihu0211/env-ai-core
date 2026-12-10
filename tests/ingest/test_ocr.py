"""通用 OCR 契約、限定解碼、行過濾與工廠測試（全合成測資，不依賴 rapidocr 與 numpy）。"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from rag_ocr_core.ingest import ocr
from rag_ocr_core.ingest.ocr import (
    BanCharsDecoder,
    OcrEngine,
    OcrPage,
    RapidOcrConfig,
    RapidOcrEngine,
    banned_indices,
    create_ocr_engine,
    has_han,
    keep_line,
    load_banned_chars,
    register_ocr_engine,
    registered_ocr_engines,
)


class _FakePreds:
    """不依賴 numpy 的 3D 機率陣列替身，驗證 BanCharsDecoder 不修改原陣列。"""

    def __init__(self, data: list[list[list[float]]]) -> None:
        self.data = [[list(step) for step in batch] for batch in data]

    def copy(self) -> _FakePreds:
        return _FakePreds(self.data)

    def __setitem__(self, key: tuple[slice, slice, list[int]], value: float) -> None:
        _, _, indices = key
        for batch in self.data:
            for step in batch:
                for idx in indices:
                    step[idx] = value

    def argmax_first_batch(self) -> list[int]:
        return [max(range(len(step)), key=step.__getitem__) for step in self.data[0]]


def test_load_banned_chars_skips_comments_and_blank_lines(tmp_path: Path) -> None:
    f1 = tmp_path / "a.txt"
    f1.write_text("# comment\n\n甲乙\n  丙  \n", encoding="utf-8")
    f2 = tmp_path / "b.txt"
    f2.write_text("# another\n丁\n", encoding="utf-8")
    assert load_banned_chars(f1, f2) == "甲乙丙丁"


def test_banned_indices_maps_matching_chars_only() -> None:
    assert banned_indices({"甲": 3, "乙": 4, "丙": 7, "a": 1}, "甲丙戊") == [3, 7]
    assert banned_indices({"a": 1}, "") == []


def test_banned_indices_raises_when_nonempty_chars_match_nothing() -> None:
    with pytest.raises(RuntimeError, match="no banned characters"):
        banned_indices({"a": 1, "b": 2}, "甲乙")


def test_ban_chars_decoder_zeros_banned_probs_without_mutating_input() -> None:
    def decoder(preds: _FakePreds) -> list[int]:
        return preds.argmax_first_batch()

    preds = _FakePreds([[[0.0, 0.0, 0.0, 0.9, 0.1], [0.0, 0.0, 0.8, 0.0, 0.0]]])
    out = BanCharsDecoder(decoder, [3])(preds)
    assert out == [4, 2]
    assert preds.data[0][0][3] == 0.9


def test_has_han_and_keep_line_filter_low_score_non_han_only() -> None:
    assert has_han("測試")
    assert not has_han("ABC-123")
    assert not keep_line("OMG", 0.55)
    assert keep_line("ISO 14001", 0.95)
    assert keep_line("測試", 0.12)
    assert not keep_line("", 0.99)
    assert keep_line("OMG", 0.55, non_han_min_score=0.5)


def test_create_ocr_engine_returns_rapidocr_by_default() -> None:
    cfg = RapidOcrConfig(threads=2, banned_chars="甲")
    engine = create_ocr_engine(config=cfg)
    assert isinstance(engine, RapidOcrEngine)
    assert isinstance(engine, OcrEngine)
    assert engine.config == cfg
    assert "rapidocr" in registered_ocr_engines()


def test_register_custom_ocr_engine_and_unknown_kind_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr, "_FACTORIES", dict(ocr._FACTORIES))

    class _FakeEngine:
        def recognize(self, image_bgr: Any) -> OcrPage:
            return OcrPage((10, 10), ("ok",), (0.99,), ((),), ((),))

    register_ocr_engine("fake_vlm", lambda **_: _FakeEngine())
    engine = create_ocr_engine("FAKE_VLM")
    assert isinstance(engine, OcrEngine)
    assert engine.recognize(None).texts == ("ok",)

    with pytest.raises(ValueError, match="must not be empty"):
        register_ocr_engine("   ", lambda: _FakeEngine())

    with pytest.raises(ValueError, match="unknown ocr engine kind"):
        create_ocr_engine("nonexistent")


def test_ocr_module_respects_layer_boundary_and_lazy_import() -> None:
    """ingest.ocr 不得 import rag，且頂層不得 import rapidocr／docling。"""
    tree = ast.parse(Path(ocr.__file__).read_text(encoding="utf-8"))
    top_imports: list[str] = []
    all_imports: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            top_imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            top_imports.append(node.module)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            all_imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            all_imports.append(node.module)

    assert not any(m.startswith("rag_ocr_core.rag") for m in all_imports)
    assert not any(m.startswith(("rapidocr", "docling")) for m in top_imports)


class _FakeRapidOcrModule:
    """假的 rapidocr 模組：記下建構參數與載入了哪些模型，不載入任何推論套件。"""

    class ModelType:
        MOBILE = "mobile"
        SMALL = "small"

    class OCRVersion:
        PPOCRV5 = "v5"
        PPOCRV6 = "v6"

    def __init__(self) -> None:
        self.instances: list[Any] = []
        module = self

        class _Decoder:
            def __init__(self) -> None:
                self.dict = {"甲": 1, "乙": 2}

        class _Rec:
            postprocess_op: Any = _Decoder()

        class RapidOCR:
            def __init__(self, params: dict[str, Any]) -> None:
                self.params = params
                self.loaded: list[str] = []
                self.rec = _Rec()
                module.instances.append(self)

            def _load_det_model(self) -> None:
                self.loaded.append("det")

            def _load_rec_model(self) -> _Rec:
                self.loaded.append("rec")
                return self.rec

        self.RapidOCR = RapidOCR


@pytest.mark.parametrize("banned", ["", "甲"])
def test_rapidocr_settings_go_through_native_params(monkeypatch: pytest.MonkeyPatch, banned: str) -> None:
    """輸入形狀、批次與長邊上限走 RapidOCR 的 params；只有限定解碼需要先建辨識模型（沒有公開的解碼掛鉤）。"""
    import sys

    fake = _FakeRapidOcrModule()
    monkeypatch.setitem(sys.modules, "rapidocr", fake)
    engine = RapidOcrEngine(
        RapidOcrConfig(threads=1, banned_chars=banned, max_side_len=3000, rec_min_width=256, rec_batch_num=4)
    )
    engine._load()
    (inner,) = fake.instances
    assert inner.params["Global.max_side_len"] == 3000
    assert inner.params["Rec.rec_img_shape"] == [3, 48, 256]
    assert inner.params["Rec.rec_batch_num"] == 4
    assert "det" not in inner.loaded
    if banned:
        assert inner.loaded == ["rec"]
        assert isinstance(inner.rec.postprocess_op, BanCharsDecoder)
    else:
        assert inner.loaded == []


@pytest.mark.parametrize(
    ("det_model", "expected"),
    [(None, ("v6", "small")), ("ppocrv5_mobile", ("v5", "mobile")), ("ppocrv6_small", ("v6", "small"))],
)
def test_det_model_selects_the_detector_only(
    monkeypatch: pytest.MonkeyPatch, det_model: str | None, expected: tuple[str, str]
) -> None:
    import sys

    fake = _FakeRapidOcrModule()
    monkeypatch.setitem(sys.modules, "rapidocr", fake)
    config = RapidOcrConfig(threads=1) if det_model is None else RapidOcrConfig(threads=1, det_model=det_model)
    RapidOcrEngine(config)._load()
    (inner,) = fake.instances
    assert (inner.params["Det.ocr_version"], inner.params["Det.model_type"]) == expected
    assert (inner.params["Rec.ocr_version"], inner.params["Rec.model_type"]) == ("v6", "small")


def test_unknown_det_model_is_rejected_before_loading() -> None:
    with pytest.raises(ValueError, match="unknown det_model"):
        RapidOcrConfig(det_model="ppocrv9")


def _line(left: float, top: float, right: float, bottom: float) -> list[list[float]]:
    return [[left, top], [right, top], [right, bottom], [left, bottom]]


class _Image:
    shape = (1000, 1000, 3)


def _recognize(*lines: tuple[str, list[list[float]]]) -> OcrPage:
    """用替身引擎回傳指定順序的行；分數用位置區分，核對各序列有沒有一起換位。"""
    from types import SimpleNamespace

    out = SimpleNamespace(
        txts=[text for text, _ in lines],
        scores=[0.9 + i / 100 for i in range(len(lines))],
        word_results=[((text, 0.9, box),) for text, box in lines],
        boxes=[box for _, box in lines],
    )
    engine = RapidOcrEngine()
    engine._engine = lambda *_args, **_kwargs: out
    return engine.recognize(_Image())


def test_overlapping_boxes_on_one_row_are_read_left_to_right() -> None:
    page = _recognize(("乙", _line(35, 0, 170, 70)), ("甲", _line(20, 22, 52, 60)), ("丙", _line(0, 200, 90, 240)))

    assert page.texts == ("甲", "乙", "丙")
    assert page.scores == (0.91, 0.9, 0.92)
    assert [words[0][0] for words in page.word_results] == ["甲", "乙", "丙"]
    assert [box[0][0] for box in page.line_boxes] == [20, 35, 0]


@pytest.mark.parametrize(
    "second",
    [_line(0, 5, 90, 45), _line(0, 60, 150, 100)],
    ids=["同一列但不重疊", "重疊但在下一列"],
)
def test_other_lines_keep_the_detector_order(second: list[list[float]]) -> None:
    assert _recognize(("先", _line(100, 0, 200, 40)), ("後", second)).texts == ("先", "後")


@pytest.mark.parametrize(
    ("config", "expected"), [(RapidOcrConfig(threads=1), 0.3), (RapidOcrConfig(det_box_thresh=0.5), 0.5)]
)
def test_det_box_thresh_reaches_the_detector(
    monkeypatch: pytest.MonkeyPatch, config: RapidOcrConfig, expected: float
) -> None:
    import sys

    fake = _FakeRapidOcrModule()
    monkeypatch.setitem(sys.modules, "rapidocr", fake)
    RapidOcrEngine(config)._load()
    (inner,) = fake.instances
    assert inner.params["Det.box_thresh"] == expected
