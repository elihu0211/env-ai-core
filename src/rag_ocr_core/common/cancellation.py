"""區分「本 task 被外部取消」與「內層自發拋出的 CancelledError」。

LangGraph 節點逾時（`TimeoutPolicy`）、兄弟節點失敗、使用者斷線，都是對節點 task 呼叫
`cancel()`；LangGraph 逾時時更是直接拋 `NodeTimeoutError`、不等節點回傳。這些情況下節點
若把 `CancelledError` 當一般失敗吞掉、降級繼續跑，結果不會被採用，只會讓被遺棄的 task
在背景繼續打下游服務。

判準取 `asyncio.Task.cancelling()`：大於 0 代表有外部 `cancel()` 請求尚未解除，必須往上
拋；等於 0 才是內層自己拋出的，可以照降級處理（同 LangGraph `_is_user_raised_cancelled`）。
"""

import asyncio
from typing import Any


def is_external_cancellation(exc: BaseException) -> bool:
    """`exc` 是否為本 task 收到的外部取消——是的話呼叫端必須重新拋出，不得降級吞掉。"""
    if not isinstance(exc, asyncio.CancelledError):
        return False
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


async def cancel_and_wait(*tasks: asyncio.Future[Any] | None) -> None:
    """取消自己建立的子 task 並等它們收尾；子 task 自己的 `CancelledError` 吞掉，呼叫端被取消則照常往上拋。

    取代 `task.cancel(); with suppress(CancelledError): await task`：那個寫法分不清 `CancelledError`
    是子 task 被取消的結果、還是呼叫端在等待期間自己被外部取消，後者會被一併吞掉。
    `asyncio.wait` 不把子 task 的結果或取消丟給等待者，只有等待者自己被取消才會拋，兩者因此分得開。
    子 task 取消之外的失敗仍照原樣拋出。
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
