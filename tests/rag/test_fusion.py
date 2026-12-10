import pytest

from rag_ocr_core.rag.fusion import RRF_K, rrf_scores


def test_rank_starts_at_one_and_sums_across_channels() -> None:
    scores = rrf_scores([["a", "b"], ["b"]])
    assert scores == {"a": 1 / (RRF_K + 1), "b": 1 / (RRF_K + 2) + 1 / (RRF_K + 1)}


def test_weights_scale_each_channel() -> None:
    scores = rrf_scores([["a"], ["a"]], weights=[2.0, 0.5])
    assert scores["a"] == 2.0 / (RRF_K + 1) + 0.5 / (RRF_K + 1)


def test_initial_scores_are_added_before_ranks() -> None:
    scores = rrf_scores([["b", "a"]], initial={"a": 1.0})
    assert list(scores) == ["a", "b"]
    assert scores["a"] == 1.0 + 1 / (RRF_K + 2)


def test_keys_keep_first_seen_order() -> None:
    assert list(rrf_scores([["c", "a"], ["b", "a"]])) == ["c", "a", "b"]


def test_weights_must_match_channels() -> None:
    with pytest.raises(ValueError, match="zip"):
        rrf_scores([["a"], ["b"]], weights=[1.0])


def test_custom_k() -> None:
    assert rrf_scores([["a"]], k=0) == {"a": 1.0}
