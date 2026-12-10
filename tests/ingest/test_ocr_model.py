"""跑真模型的限定解碼：它依賴 RapidOCR 的行為與模型檔，替身測不到上游改版。模型隨 wheel 附帶，不需連網。"""

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from rag_ocr_core.ingest.ocr import RapidOcrConfig, create_ocr_engine


def _page(text: str) -> np.ndarray:
    image = Image.new("RGB", (640, 120), "white")
    ImageDraw.Draw(image).text((20, 30), text, font=ImageFont.load_default(size=48), fill="black")
    return np.asarray(image)[:, :, ::-1].copy()


def _read(page: np.ndarray, banned: str) -> str:
    engine = create_ocr_engine(config=RapidOcrConfig(banned_chars=banned))
    return "".join(engine.recognize(page).texts)


def test_banned_characters_never_appear() -> None:
    page = _page("RAG 2026 OCR")
    assert {"R", "2"} <= set(_read(page, ""))
    restricted = _read(page, "R2")
    assert restricted
    assert not {"R", "2"} & set(restricted)
