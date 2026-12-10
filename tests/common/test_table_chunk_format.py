from rag_ocr_core.common.table_chunk_format import pack_table_rows, table_chunk_text, table_row_text


def test_row_text_joins_non_empty_cells_and_keeps_separator_out_of_cells() -> None:
    assert table_row_text(["甲", "", "先做；再做"]) == "甲 先做，再做"
    assert table_row_text(["", ""]) == ""


def test_rows_are_packed_under_the_limit_and_each_group_keeps_at_least_one_row() -> None:
    rows = ["a" * 10, "b" * 10, "c" * 10, "d" * 50]
    groups = pack_table_rows(rows, head_len=5, row_len=len, max_chars=30)
    assert groups == [["a" * 10, "b" * 10], ["c" * 10], ["d" * 50]]


def test_no_data_rows_gives_one_header_only_group() -> None:
    assert pack_table_rows([], head_len=5, row_len=len, max_chars=30) == [[]]


def test_chunk_text_ends_with_the_separator() -> None:
    assert (
        table_chunk_text(["【表格】表（第 1 頁）", "項目 數值"], ["甲 1"]) == "【表格】表（第 1 頁）；項目 數值；甲 1；"
    )
