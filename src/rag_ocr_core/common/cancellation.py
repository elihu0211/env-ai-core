"""分清「本 task 被外部取消」與「內層自己拋出的 CancelledError」。

逾時、兄弟任務失敗、使用者斷線都是對 task 呼叫 ``cancel()``。把這種 `CancelledError` 當一般失敗吞掉、降級續跑，
結果不會被採用，只會讓被放棄的 task 繼續打下游服務。判準是 `asyncio.Task.cancelling`：大於 0 代表有尚未解除的
外部取消。
"""

import asyncio
from typing import Any


def is_external_cancellation(exc: BaseException) -> bool:
    """*exc* 是本 task 收到的外部取消；是的話呼叫端必須重新拋出。"""
    if not isinstance(exc, asyncio.CancelledError):
        return False
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


async def cancel_and_wait(*tasks: asyncio.Future[Any] | None) -> None:
    """取消自己建立的子 task 並等它們收尾；取消以外的失敗照常拋出。

    不要寫 ``task.cancel(); with suppress(CancelledError): await task``：等待期間呼叫端自己被取消時，那個取消
    會一併被吞掉。`asyncio.wait` 只在等待者自己被取消時拋，兩者因此分得開。
    """
    pending = [t for t in tasks if t is not None]
    for task in pending:
        task.cancel()
    if not pending:
        return
    await asyncio.wait(pending)
    for task in pending:
        if not task.cancelled() and (exc := task.exception()) is not None:
            raise exc
