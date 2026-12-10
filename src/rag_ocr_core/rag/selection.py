"""RAG 收斂階段：精排後候選的近乎重複判準與收斂流程。

「近乎重複」的判準：去掉空白後的字元 n-gram 重疊係數（交集／較小集合）達門檻，門檻由呼叫端決定。
兩種用法：

- `dedupe_by_text_overlap`：同一段罐頭文字被多個切塊命中時只留名次最前那筆。
- `FlattenedTableTwins`：純文字解析會把表格攤平成沒有表頭的正文切塊，入庫時另補一份保留表頭的
  `【表格】` 切塊（見 `rag_ocr_core.common.table_chunk_format`）；攤平那份與同文件表格切塊（比對它出自
  原文的各列）近乎重複時，它就是那個表格切塊的「攤平分身」。

`converge` 是精排後的收斂：依精排分數排序 → 攤平切塊換成它的表格分身、沿用較前的名次與分數
（`fold_flattened_tables`；在 τ 之前做，表格切塊自己的分數可能低於 τ）→ τ 門檻 → 近乎重複去重 →
截 top-k。精排不可用時走 hybrid 分數與 hybrid 門檻，不去重。特定題型或內容類別的額外過濾（如結構化
個資紀錄）是呼叫端的策略，不在這裡做。

目錄頁（`is_table_of_contents_chunk`）不進精排：它只列章節與頁碼、不陳述事實，用詞卻與正文高度重疊，分數常高過內文。
"""

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from rag_ocr_core.common.table_chunk_format import table_chunk_source_text
from rag_ocr_core.rag.rerank import RerankResult, filter_by_rerank_score

# 目錄項目＝標題＋點線引導符（4 個以上的點／間隔號／刪節號，點間可夾空白）＋頁碼（`2-13`、`15`、`iii`）。
# 判準是版面特徵、不看語意；正文偶爾出現的省略號不會後接頁碼、也不會連續多筆。
_TOC_ENTRY_RE = re.compile(r"(?:[.．·…]\s?){4,}\s*(?:[0-9]+(?:[-–－][0-9]+)?|[ivxIVX]+)(?![0-9A-Za-z])")

#: 低於此筆數視為正文偶發的引導符，不判為目錄；消費端文件若條列密度不同可覆寫。
MIN_TOC_ENTRIES: Final = 3


def is_table_of_contents_chunk(text: str, *, min_entries: int = MIN_TOC_ENTRIES) -> bool:
    """目錄／表目錄／圖目錄類片段：同一片段內有多筆「標題＋點線＋頁碼」。"""
    return len(_TOC_ENTRY_RE.findall(text)) >= min_entries


def dedupe_by_text_overlap[T](
    items: Sequence[T],
    *,
    text_key: Callable[[T], str],
    overlap_threshold: float,
    ngram_size: int = 10,
) -> list[T]:
    """依序保留候選，捨棄跟「已保留」任一筆字元 n-gram 重疊係數（overlap coefficient =
    交集大小 / 兩者中較小集合的大小）達門檻的近乎重複候選——只留排序在前（呼叫端需自行
    先依相關性分數遞減排序）的那筆。

    動機：範本化文件（如逐筆記錄同一類對象的報告）同一段罐頭提示文字會在不同段落各自出現
    （只有對象、日期等細節不同），對查詢主題的相關性分數幾乎相同，純相關性排序＋分數門檻
    （見 `rerank.filter_by_rerank_score`）無法分辨「相關且有新資訊」與「相關但只是同一段話的
    第 N 份複本」，導致這類重複段落一起通過門檻，讓下游生成/忠實度複核對同一段內容反覆處理，
    徒增 token 成本卻不增加資訊量。

    用 overlap coefficient 而非 Jaccard：兩段長度差異大時（如候選 chunk 只是「已保留 chunk
    的內容 + 額外幾句」），Jaccard 會被分母（聯集）稀釋而被誤判為不夠相似，overlap
    coefficient 直接回答「較短者是否幾乎完全被涵蓋在較長者裡」，才是這裡真正要偵測的
    「複本」關係。ngram_size 刻意取 10（比一般短語比對大）：
    這裡要抓的是「同一段罐頭文字」這種長段落級別的重複，字元三連組在中文短語間碰撞率高，
    容易把「單純同主題」誤判為「重複」；純函式，不知道 T 的實際型別，呼叫端自行決定
    text_key 怎麼從候選物件取出可比對的文字。
    """

    kept: list[T] = []
    kept_ngrams: list[set[str]] = []
    for item in items:
        grams = char_ngrams(text_key(item), ngram_size)
        if grams and any(overlap_coefficient(grams, kg) >= overlap_threshold for kg in kept_ngrams):
            continue
        kept.append(item)
        kept_ngrams.append(grams)
    return kept


def char_ngrams(text: str, ngram_size: int = 10) -> set[str]:
    """去掉所有空白後的字元 n-gram 集合；比 n 短的非空字串整串當一個。"""
    s = re.sub(r"\s+", "", text)
    if len(s) < ngram_size:
        return {s} if s else set()
    return {s[i : i + ngram_size] for i in range(len(s) - ngram_size + 1)}


def overlap_coefficient(a: set[str], b: set[str]) -> float:
    """交集大小 / 兩者中較小集合的大小；任一為空回 0。"""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


class FlattenedTableTwins[T]:
    """候選裡的表格切塊索引（依文件分組）：查一個非表格候選是不是某個表格切塊的攤平分身。"""

    def __init__(
        self,
        candidates: Iterable[T],
        *,
        text: Callable[[T], str],
        doc_key: Callable[[T], str],
        is_table: Callable[[T], bool],
        overlap_threshold: float,
    ) -> None:
        self._text = text
        self._doc_key = doc_key
        self._is_table = is_table
        self._threshold = overlap_threshold
        self._tables: dict[str, list[tuple[T, set[str]]]] = {}
        for c in candidates:
            if is_table(c):
                grams = char_ngrams(table_chunk_source_text(text(c)))
                self._tables.setdefault(doc_key(c), []).append((c, grams))

    def __bool__(self) -> bool:
        return bool(self._tables)

    def twin_of(self, candidate: T) -> T | None:
        """`candidate` 若是同文件某個表格切塊的攤平文字，回重疊最高的那個表格切塊（同分取先出現者）；
        表格切塊本身與沒有分身的候選回 None。"""
        if self._is_table(candidate):
            return None
        tables = self._tables.get(self._doc_key(candidate))
        if not tables:
            return None
        grams = char_ngrams(self._text(candidate))
        overlap, table = max(((overlap_coefficient(grams, g), t) for t, g in tables), key=lambda x: x[0])
        return table if overlap >= self._threshold else None


def fold_flattened_tables[T](
    scored: Sequence[tuple[T, float]],
    *,
    text: Callable[[T], str],
    doc_key: Callable[[T], str],
    chunk_id: Callable[[T], str],
    is_table: Callable[[T], bool],
    overlap_threshold: float,
) -> list[tuple[T, float]]:
    """把攤平的表格文字換成同文件的表格切塊，佔它的名次與分數；同一個表格切塊只出現一次。

    `scored` 須依名次排好（精排分數遞減；精排不可用時是 hybrid 的名次）。攤平切塊若還夾著表格以外的段落，
    重疊係數會低於門檻，原樣保留。
    """
    twins = FlattenedTableTwins(
        (c for c, _ in scored), text=text, doc_key=doc_key, is_table=is_table, overlap_threshold=overlap_threshold
    )
    if not twins:
        return list(scored)
    placed: set[str] = set()
    folded: list[tuple[T, float]] = []
    for candidate, score in scored:
        twin = twins.twin_of(candidate)
        target = candidate if twin is None else twin
        if chunk_id(target) in placed:
            continue
        placed.add(chunk_id(target))
        folded.append((target, score))
    return folded


@dataclass(frozen=True, slots=True)
class Convergence[T]:
    """`converge` 的結果：留下的 (候選, 分數) 依名次排列並已截 top-k，加上各步之後的筆數（日誌用）。"""

    kept: list[tuple[T, float]]
    reranked: bool
    scored: int
    folded: int
    above_threshold: int
    deduped: int


def converge[T](
    candidates: Sequence[T],
    ranked: Sequence[RerankResult] | None,
    *,
    hybrid_score: Callable[[T], float],
    text: Callable[[T], str],
    doc_key: Callable[[T], str],
    chunk_id: Callable[[T], str],
    is_table: Callable[[T], bool],
    top_k: int,
    hybrid_min_score: float,
    rerank_min_score: float,
    overlap_threshold: float,
) -> Convergence[T]:
    """精排後的收斂（見模組說明）。`ranked` 的 index 指向 `candidates`；None＝精排不可用，走 hybrid。

    精排排完才截——這一刀在候選池之後落下，hybrid 排在後面、但 cross-encoder 認為更相關的內容才有機會提上來。
    兩條路徑都要經過 top-k，否則整個候選池會原樣進 prompt。同分時 rerank server 回傳序不保證穩定，以 `chunk_id` 定序。
    """
    fold = {"text": text, "doc_key": doc_key, "chunk_id": chunk_id, "is_table": is_table}
    if ranked is None:
        hybrid = [(c, hybrid_score(c)) for c in candidates]
        folded = fold_flattened_tables(hybrid, overlap_threshold=overlap_threshold, **fold)
        above = [(c, s) for c, s in folded if s >= hybrid_min_score]
        return Convergence(above[:top_k], False, len(hybrid), len(folded), len(above), len(above))
    all_scored = filter_by_rerank_score(candidates, ranked, tau=float("-inf"), tiebreak_key=chunk_id)
    folded = fold_flattened_tables(all_scored, overlap_threshold=overlap_threshold, **fold)
    above = [(c, s) for c, s in folded if s >= rerank_min_score]
    # 範本化文件常見同一段罐頭文字被多個切塊各自命中、分數幾乎相同，τ 濾不掉；分數已遞減，同一組只留最高那筆。
    deduped = dedupe_by_text_overlap(above, text_key=lambda pair: text(pair[0]), overlap_threshold=overlap_threshold)
    return Convergence(deduped[:top_k], True, len(all_scored), len(folded), len(above), len(deduped))
