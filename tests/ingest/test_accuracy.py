"""字元正確率與欄位判定。"""

import pytest

from rag_ocr_core.ingest.accuracy import FieldOutcome, char_accuracy, edit_distance, field_outcome, normalize


def test_normalize_folds_width_and_drops_spaces() -> None:
    assert normalize("代碼： Ｄ－０５９９ ") == "代碼:D-0599"


@pytest.mark.parametrize(("a", "b", "cost"), [("", "", 0), ("abc", "", 3), ("廢木材", "廢材", 1), ("P01", "PO1", 1)])
def test_edit_distance(a: str, b: str, cost: int) -> None:
    assert edit_distance(a, b) == cost


@pytest.mark.parametrize("ocr", ["慶木材", "廢材", "廢木材料"])  # 錯字、漏字、多字
def test_each_wrong_missing_or_extra_character_counts(ocr: str) -> None:
    assert char_accuracy("廢木材", ocr) == pytest.approx(2 / 3)


def test_reading_order_does_not_matter() -> None:  # 表格與多欄的讀序常和答案不同
    assert char_accuracy("物品代碼\nD-0599\n處理方式\n委託清運", "處理方式 委託清運 物品代碼 D-0599") == 1


def test_one_reading_cannot_satisfy_two_answer_lines() -> None:
    assert char_accuracy("D-0599\nD-0599", "D-0599") == 0.5


@pytest.mark.parametrize("truth", ["合計金額一百元整\n一", "一\n合計金額一百元整"])
def test_a_short_line_does_not_cut_a_longer_near_match(truth: str) -> None:
    # 短行「一」也出現在長行裡；長行錯一個字就只算一個錯
    assert char_accuracy(truth, "合計金額一白元整\n一") == pytest.approx(1 - 1 / 9)


def test_table_of_contents_leader_dots_are_not_content() -> None:
    assert char_accuracy("一、總則 ………………3", "一、總則 3") == 1
    assert char_accuracy("一、總則 ................3", "一、總則......3") == 1


def test_dash_placeholders_are_still_content() -> None:
    assert char_accuracy("---------------", "無") == 0


def test_truth_without_scorable_characters_is_rejected() -> None:
    with pytest.raises(ValueError, match="scorable"):
        char_accuracy("........\n  ", "任意")


@pytest.mark.parametrize(
    ("text", "score", "expected"),
    [
        ("R- ０５０３", 0.95, FieldOutcome.RIGHT),
        ("R-O503", 0.8, FieldOutcome.SILENT),  # 信心達門檻的錯值不會交人工
        ("R-O503", 0.79, FieldOutcome.CAUGHT),
        (None, None, FieldOutcome.CAUGHT),  # 沒讀到是缺值，要交人工
    ],
)
def test_wrong_values_are_split_by_confidence(text: str | None, score: float | None, expected: FieldOutcome) -> None:
    assert field_outcome("R-0503", text, score, min_score=0.8) is expected
