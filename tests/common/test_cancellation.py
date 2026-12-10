"""is_external_cancellation：外部 cancel() 與內層自發 CancelledError 的區分。"""

from __future__ import annotations

import asyncio

import pytest

from rag_ocr_core.common.cancellation import cancel_and_wait, is_external_cancellation


async def test_external_cancel_is_detected() -> None:
    entered = asyncio.Event()
    seen: dict[str, bool] = {}

    async def _body() -> None:
        try:
            entered.set()
            await asyncio.Event().wait()
        except asyncio.CancelledError as exc:
            seen["external"] = is_external_cancellation(exc)
            raise

    task = asyncio.create_task(_body())
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert seen["external"] is True


async def test_self_raised_cancel_is_not_external() -> None:
    async def _body() -> bool:
        try:
            raise asyncio.CancelledError
        except asyncio.CancelledError as exc:
            return is_external_cancellation(exc)

    assert await asyncio.create_task(_body()) is False


def test_other_exceptions_are_not_cancellation() -> None:
    assert is_external_cancellation(TimeoutError()) is False


async def _slow_to_die(started: asyncio.Event, release: asyncio.Event) -> None:
    """收到取消後還要一段時間才結束的子 task（模擬清理中的背景 task）。"""
    try:
        started.set()
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        await release.wait()
        raise


async def test_cancel_and_wait_swallows_only_the_childs_own_cancellation() -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    release.set()  # 取消後立刻收尾
    child = asyncio.create_task(_slow_to_die(started, release))
    await started.wait()

    await cancel_and_wait(None, child)

    assert child.cancelled()


async def test_cancel_and_wait_propagates_callers_own_cancellation() -> None:
    """等子 task 收尾期間呼叫端被外部取消：不得被當成子 task 的取消吞掉（舊寫法 suppress 會吞）。"""
    started = asyncio.Event()
    release = asyncio.Event()
    child = asyncio.create_task(_slow_to_die(started, release))
    await started.wait()

    waiter = asyncio.create_task(cancel_and_wait(child))
    await asyncio.sleep(0)  # 讓 waiter 進入等待、子 task 進入收尾
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    release.set()
    await asyncio.wait({child})


async def test_cancel_and_wait_reraises_non_cancel_failure_of_child() -> None:
    async def _fails_on_cancel() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise RuntimeError("cleanup failed") from None

    child = asyncio.create_task(_fails_on_cancel())
    await asyncio.sleep(0)

    with pytest.raises(RuntimeError, match="cleanup failed"):
        await cancel_and_wait(child)


async def test_cancel_and_wait_without_tasks_is_noop() -> None:
    await cancel_and_wait()
    await cancel_and_wait(None)
