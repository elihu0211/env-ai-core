"""describe_exc：沒有訊息的例外也要留下型別名，不得回空字串。"""

import pytest

from rag_ocr_core.common.exc_text import describe_exc


class _SilentTimeoutError(Exception):
    """模擬 HTTP 客戶端的逾時例外：型別本身就是全部資訊，`str()` 為空字串。"""


@pytest.mark.parametrize(
    "exc",
    [_SilentTimeoutError(), _SilentTimeoutError(""), TimeoutError()],
)
def test_message_less_exception_keeps_type_name(exc: BaseException) -> None:
    assert str(exc) == ""
    assert describe_exc(exc) == type(exc).__name__


def test_message_follows_type_name() -> None:
    assert describe_exc(ConnectionError("All connection attempts failed")) == (
        "ConnectionError: All connection attempts failed"
    )


def test_whitespace_only_message_counts_as_empty() -> None:
    assert describe_exc(RuntimeError("  \n ")) == "RuntimeError"


def test_surrounding_whitespace_of_message_is_stripped() -> None:
    assert describe_exc(RuntimeError("  boom \n")) == "RuntimeError: boom"


def test_limit_caps_the_whole_string() -> None:
    text = describe_exc(ValueError("x" * 50), limit=20)
    assert text == ("ValueError: " + "x" * 50)[:20]
    assert len(text) == 20


def test_limit_larger_than_the_text_changes_nothing() -> None:
    assert describe_exc(_SilentTimeoutError(), limit=200) == "_SilentTimeoutError"
