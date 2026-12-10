from dataclasses import dataclass

from rag_ocr_core.common.table_chunk_format import is_table_chunk, table_title
from rag_ocr_core.rag.selection import FlattenedTableTwins, dedupe_by_text_overlap, is_table_of_contents_chunk

# ── dedupe_by_text_overlap ──


def test_empty_items_returns_empty_list():
    assert dedupe_by_text_overlap([], text_key=lambda s: s, overlap_threshold=0.85) == []


def test_no_overlap_keeps_all():
    items = ["空氣污染防制法相關規定與罰則說明", "水污染防治法相關規定與罰則說明"]
    result = dedupe_by_text_overlap(items, text_key=lambda s: s, overlap_threshold=0.85)
    assert result == items


def test_exact_duplicate_keeps_only_first():
    text = "指定公告事業應於期限前取得核准，屆期未取得者原核准失其效力"
    items = [text, text]
    result = dedupe_by_text_overlap(items, text_key=lambda s: s, overlap_threshold=0.85)
    assert result == [text]


def test_shared_boilerplate_prefix_with_different_tail_is_deduped():
    """實測情境：範本化文件同一段罐頭提示文字，後面接不同對象的細節（名稱、日期），前段逐字相同、
    後段不同——overlap coefficient 以「較短集合」為分母，不會因為兩段長度不同就被稀釋成看似不夠相似。"""
    boilerplate = "指定公告事業應於111年12月31日前取得廢清書之核准期限；屆期未取得者，原核准之廢清書失其效力。"
    item_a = boilerplate + "訪查時，本局以核准之廢清書進行現場核對，業者為正長生化學製藥股份有限公司。"
    item_b = boilerplate + "訪查時，本局以核准之廢清書進行現場核對，業者為文鼎先進有限公司。"
    result = dedupe_by_text_overlap([item_a, item_b], text_key=lambda s: s, overlap_threshold=0.85)
    assert result == [item_a]


def test_similar_topic_but_substantively_different_content_keeps_both():
    """僅同主題（皆提到「廢清書」「核准」）但具體內容不同，不該被誤判成重複。"""
    item_a = "廢清書核准後半年內應再次現場查對，確認設備規格及再利用運作能力是否相符。"
    item_b = "廢清書屆期未重新申請者，應發文通知業者限期辦理，逾期未辦理者移送裁處。"
    result = dedupe_by_text_overlap([item_a, item_b], text_key=lambda s: s, overlap_threshold=0.85)
    assert result == [item_a, item_b]


def test_threshold_boundary_uses_overlap_not_containment():
    """重疊係數只在門檻以上才丟棄；用手算過的精確重疊值驗證邊界行為，而非只靠肉眼
    覺得「看起來像不像」——ngram_size=3，item_a 8 個 3-gram、item_b 8 個 3-gram，
    共同前綴 "abcde" 貢獻 3 個相同 3-gram("abc"/"bcd"/"cde")，其餘因後半段字元不同
    而分岔，重疊係數 = 3/8 = 0.375。注意：若改成「item_b = item_a + 附加內容」這種
    純字首包含關係，被包含的一方所有 n-gram 必然全數出現在較長字串裡，重疊係數恆為
    1.0，不會因為附加內容多寡而下降——這是 overlap coefficient 的定義本身，不是本函式
    的邊角案例，設計新測試前務必牢記這點，避免重蹈本測試最初版本的錯誤假設。"""
    item_a = "abcdefghij"
    item_b = "abcdeXYZWV"
    kept_loose = dedupe_by_text_overlap([item_a, item_b], text_key=lambda s: s, overlap_threshold=0.3, ngram_size=3)
    kept_strict = dedupe_by_text_overlap([item_a, item_b], text_key=lambda s: s, overlap_threshold=0.5, ngram_size=3)
    assert kept_loose == [item_a]
    assert kept_strict == [item_a, item_b]


def test_order_determines_which_duplicate_survives():
    """呼叫端須自行依相關性分數遞減排序——去重只認「先出現的保留」，不比較分數本身。"""
    text = "同一段落被兩個不同切塊各自檢索命中"
    items = [("high", text), ("low", text)]
    result = dedupe_by_text_overlap(items, text_key=lambda pair: pair[1], overlap_threshold=0.85)
    assert result == [("high", text)]


def test_text_shorter_than_ngram_size_handled_without_error():
    items = ["短", "短"]
    result = dedupe_by_text_overlap(items, text_key=lambda s: s, overlap_threshold=0.85, ngram_size=10)
    assert result == ["短"]


def test_empty_text_is_never_deduped_against_anything():
    """空字串（如原文缺失）不該被視為跟任何東西重複，也不該讓後續候選誤判成跟它重複。"""
    result = dedupe_by_text_overlap(["", "有內容的段落"], text_key=lambda s: s, overlap_threshold=0.85)
    assert result == ["", "有內容的段落"]


# ── FlattenedTableTwins ──

_ROWS = ["項目 數值 單位", "粒狀污染物排放量 12.5 公噸", "硫氧化物排放量 3.2 公噸", "氮氧化物排放量 8.9 公噸"]


@dataclass(frozen=True)
class _C:
    cid: str
    doc: str
    text: str


def _table(cid: str, doc: str, rows: list[str] = _ROWS) -> _C:
    return _C(cid, doc, "；".join([table_title("排放量統計表", 3), *rows]))


def _twins(candidates: list[_C], threshold: float = 0.65) -> FlattenedTableTwins[_C]:
    return FlattenedTableTwins(
        candidates,
        text=lambda c: c.text,
        doc_key=lambda c: c.doc,
        is_table=lambda c: is_table_chunk(c.text),
        overlap_threshold=threshold,
    )


def test_flattened_text_of_same_doc_table_is_its_twin():
    table = _table("t", "d1")
    flat = _C("f", "d1", " ".join(_ROWS))
    assert _twins([flat, table]).twin_of(flat) == table


def test_table_itself_and_other_documents_have_no_twin():
    table = _table("t", "d1")
    other_doc_flat = _C("f", "d2", " ".join(_ROWS))
    twins = _twins([table, other_doc_flat])
    assert twins.twin_of(table) is None
    assert twins.twin_of(other_doc_flat) is None


def test_text_with_extra_paragraphs_falls_below_threshold():
    table = _table("t", "d1")
    mixed = _C(
        "m", "d1", " ".join(_ROWS[:1]) + "本廠於年度內完成防制設備汰換並依規定申報，另檢附相關佐證資料備查。" * 3
    )
    assert _twins([table, mixed]).twin_of(mixed) is None


def test_highest_overlap_table_wins_and_ties_keep_first():
    near = _table("near", "d1")
    far = _table("far", "d1", rows=[*_ROWS[:2], "戴奧辛排放量 0.1 奈克"])
    flat = _C("f", "d1", " ".join(_ROWS))
    assert _twins([far, near, flat]).twin_of(flat) == near
    first, second = _table("a", "d1"), _table("b", "d1")
    assert _twins([first, second, flat]).twin_of(flat) == first


def test_no_tables_is_falsy():
    assert not _twins([_C("f", "d1", "一般段落")])


# ── is_table_of_contents_chunk ──


def test_table_of_contents_needs_several_dotted_entries():
    assert is_table_of_contents_chunk("第一章 緒論....1\n第二章 方法 . . . . 5\n附錄…………iii")
    assert not is_table_of_contents_chunk("第一章 緒論....1\n內文提到……但沒有頁碼。")


def test_table_of_contents_min_entries_is_overridable():
    two_entries = "第一章 緒論....1\n第二章 方法 . . . . 5"
    assert not is_table_of_contents_chunk(two_entries)
    assert is_table_of_contents_chunk(two_entries, min_entries=2)
