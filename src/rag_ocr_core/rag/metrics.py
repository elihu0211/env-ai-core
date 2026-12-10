"""檢索排序指標：第一個相關名次、Hit@K、MRR、nDCG（名次從 1 起）。

什麼算相關由呼叫端決定。沒有任何相關候選時，`first_relevant_rank` 與 `ndcg` 回 None：nDCG 此時沒有定義，
當成 0 分平均進去會把「排得差」與「量不到」混在一起。MRR 則把 None 當 0、計入分母。
"""

import math
from collections.abc import Callable, Iterable, Sequence


def first_relevant_rank[T](ranked: Iterable[T], is_relevant: Callable[[T], object]) -> int | None:
    """第一個相關候選的名次；名次照原始位置算（不相關或重複的候選也占名次）。"""
    for rank, item in enumerate(ranked, start=1):
        if is_relevant(item):
            return rank
    return None


def hit_at(rank: int | None, k: int) -> bool:
    return rank is not None and rank <= k


def hits_at(ranks: Iterable[int | None], k: int) -> int:
    """前 k 名內有相關候選的題數。"""
    return sum(1 for r in ranks if hit_at(r, k))


def reciprocal_rank(rank: int | None) -> float:
    return 0.0 if rank is None else 1.0 / rank


def mean_reciprocal_rank(ranks: Sequence[int | None]) -> float | None:
    """MRR；沒有題目時為 None。"""
    if not ranks:
        return None
    return sum(reciprocal_rank(r) for r in ranks) / len(ranks)


def dcg(gains: Sequence[float]) -> float:
    return sum(g / math.log2(rank + 1) for rank, g in enumerate(gains, start=1))


def ndcg(gains: Sequence[float]) -> float | None:
    """nDCG（`gains` 依名次排列，長度即 k）；沒有任何相關候選時為 None。"""
    ideal = dcg(sorted(gains, reverse=True))
    if ideal == 0:
        return None
    return dcg(gains) / ideal
