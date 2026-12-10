"""例外轉成人讀字串。

``str(exc)`` 對一大類例外是空字串（逾時類、無參數建構的例外），直接拼進訊息會得到斷尾的「連線失敗：」。
不附請求網址：例外常帶著請求，API 金鑰可能就在 query string。
"""


def describe_exc(exc: BaseException, *, limit: int | None = None) -> str:
    """回傳 ``型別名: 訊息``，沒有訊息時只回型別名。*limit* 是整串的字元上限。"""
    name = type(exc).__name__
    message = str(exc).strip()
    text = f"{name}: {message}" if message else name
    return text if limit is None else text[:limit]
