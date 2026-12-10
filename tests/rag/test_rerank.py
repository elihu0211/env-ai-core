import asyncio

import pytest

from rag_ocr_core.rag.rerank import RerankResult, RerankUnavailableError, filter_by_rerank_score, rerank_fail_open

# ── filter_by_rerank_score ──


def test_sorts_by_score_descending():
    items = ["a", "b", "c"]
    ranked = [RerankResult(index=0, score=0.2), RerankResult(index=1, score=0.9), RerankResult(index=2, score=0.5)]
    result = filter_by_rerank_score(items, ranked, tau=0.0, tiebreak_key=lambda i: i)
    assert [item for item, _score in result] == ["b", "c", "a"]


def test_filters_below_tau():
    items = ["a", "b"]
    ranked = [RerankResult(index=0, score=0.9), RerankResult(index=1, score=0.1)]
    result = filter_by_rerank_score(items, ranked, tau=0.5, tiebreak_key=lambda i: i)
    assert [item for item, _score in result] == ["a"]


def test_keeps_score_equal_to_tau():
    items = ["a"]
    ranked = [RerankResult(index=0, score=0.3)]
    result = filter_by_rerank_score(items, ranked, tau=0.3, tiebreak_key=lambda i: i)
    assert [item for item, _score in result] == ["a"]


def test_tiebreak_by_key_when_scores_equal():
    items = ["b", "a"]
    ranked = [RerankResult(index=0, score=0.5), RerankResult(index=1, score=0.5)]
    result = filter_by_rerank_score(items, ranked, tau=0.0, tiebreak_key=lambda i: i)
    # 同分 → 依 tiebreak_key（字母序）排，不依 ranked 輸入順序
    assert [item for item, _score in result] == ["a", "b"]


def test_returns_scores_alongside_items():
    items = ["a"]
    ranked = [RerankResult(index=0, score=0.77)]
    result = filter_by_rerank_score(items, ranked, tau=0.0, tiebreak_key=lambda i: i)
    assert result == [("a", 0.77)]


def test_empty_ranked_returns_empty_list():
    result = filter_by_rerank_score(["a"], [], tau=0.0, tiebreak_key=lambda i: i)
    assert result == []


def test_all_below_tau_returns_empty_list():
    items = ["a", "b"]
    ranked = [RerankResult(index=0, score=0.1), RerankResult(index=1, score=0.2)]
    result = filter_by_rerank_score(items, ranked, tau=0.5, tiebreak_key=lambda i: i)
    assert result == []


# ── rerank_fail_open ──


class _Rerank:
    def __init__(self, *, raises: BaseException | None = None, delay_s: float = 0.0) -> None:
        self.raises, self.delay_s, self.calls = raises, delay_s, []

    async def rerank(self, query: str, documents: list[str]) -> list[RerankResult]:
        self.calls.append((query, documents))
        await asyncio.sleep(self.delay_s)
        if self.raises is not None:
            raise self.raises
        return [RerankResult(index=i, score=1.0 - i / 10) for i in range(len(documents))]


async def test_fail_open_returns_scores_when_service_answers() -> None:
    seen: list[BaseException] = []
    port = _Rerank()
    ranked = await rerank_fail_open(port.rerank, "q", ("a", "b"), timeout_s=1.0, on_unavailable=seen.append)
    assert ranked == [RerankResult(0, 1.0), RerankResult(1, 0.9)]
    assert port.calls == [("q", ["a", "b"])]
    assert seen == []


async def test_unavailable_service_returns_none_and_reports_the_cause() -> None:
    seen: list[BaseException] = []
    err = RerankUnavailableError("503")
    assert (
        await rerank_fail_open(_Rerank(raises=err).rerank, "q", ["a"], timeout_s=1.0, on_unavailable=seen.append)
        is None
    )
    assert seen == [err]


async def test_timeout_returns_none() -> None:
    seen: list[BaseException] = []
    port = _Rerank(delay_s=1.0)
    assert await rerank_fail_open(port.rerank, "q", ["a"], timeout_s=0.01, on_unavailable=seen.append) is None
    assert isinstance(seen[0], TimeoutError)


async def test_programming_errors_are_not_swallowed() -> None:
    with pytest.raises(ValueError, match="bug"):
        await rerank_fail_open(
            _Rerank(raises=ValueError("bug")).rerank, "q", ["a"], timeout_s=1.0, on_unavailable=print
        )
