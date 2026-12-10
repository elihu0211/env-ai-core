"""排序指標：算錯的指標不會報錯，只會安靜地產出看起來合理的數字，再被拿去判斷「調整有沒有變好」。"""

import math

from rag_ocr_core.rag.metrics import (
    dcg,
    first_relevant_rank,
    hit_at,
    hits_at,
    mean_reciprocal_rank,
    ndcg,
    reciprocal_rank,
)


class TestFirstRelevantRank:
    def test_rank_is_one_based(self) -> None:
        assert first_relevant_rank(["a", "b", "c"], {"b"}.__contains__) == 2

    def test_irrelevant_and_repeated_items_still_take_a_rank(self) -> None:
        assert first_relevant_rank(["x", "x", "", "g"], {"g"}.__contains__) == 4

    def test_none_when_nothing_relevant(self) -> None:
        assert first_relevant_rank([0, 0], bool) is None
        assert first_relevant_rank([], bool) is None


class TestHitAndReciprocalRank:
    def test_hit_at_includes_k(self) -> None:
        assert hit_at(5, 5)
        assert not hit_at(6, 5)
        assert not hit_at(None, 5)

    def test_hits_at_counts_items(self) -> None:
        assert hits_at([1, 3, None, 10], 3) == 2

    def test_reciprocal_rank_of_miss_is_zero(self) -> None:
        assert reciprocal_rank(None) == 0.0
        assert reciprocal_rank(4) == 0.25

    def test_mrr_counts_misses_in_denominator(self) -> None:
        assert mean_reciprocal_rank([1, None, 2, None]) == (1.0 + 0.5) / 4
        assert mean_reciprocal_rank([]) is None


class TestNdcg:
    def test_perfect_ordering_scores_one(self) -> None:
        assert ndcg([1, 1, 0, 0]) == 1.0

    def test_worse_ordering_scores_lower(self) -> None:
        worst = ndcg([0, 0, 1, 1])
        best = ndcg([1, 1, 0, 0])
        assert worst is not None
        assert best is not None
        assert worst < best

    def test_order_sensitive_where_hit_ratio_is_not(self) -> None:
        assert ndcg([1, 0, 0, 1]) != ndcg([1, 1, 0, 0])

    def test_no_relevant_candidate_is_undefined_not_zero(self) -> None:
        assert ndcg([0, 0, 0]) is None

    def test_uses_log2_discount(self) -> None:
        # 手算對照，避免公式被改成別的折扣底數而測試仍過。
        assert dcg([0, 1]) == 1 / math.log2(3)
        assert ndcg([0, 1]) == (1 / math.log2(3)) / 1.0

    def test_graded_gains(self) -> None:
        assert ndcg([3, 2, 1]) == 1.0
        assert ndcg([1, 2, 3]) == dcg([1, 2, 3]) / dcg([3, 2, 1])
