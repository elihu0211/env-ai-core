"""例外轉成人讀字串的唯一入口（日誌 `error=`、錯誤摘要、稽核訊息、回給管理者的失敗原因）。

`str(exc)` 對一大類例外是空字串：HTTP 客戶端的 `ReadTimeout`／`ConnectTimeout`／`PoolTimeout`、
無參數建構的 `TimeoutError()` 等，都是「型別本身就是全部資訊」。直接拼進訊息會得到
「連線失敗：」這種斷尾字串，日誌也查不出是哪一種失敗。這裡一律回「型別名：訊息」，沒有訊息
時只回型別名。

不補請求網址：這類例外常帶著請求，而 API 金鑰可能放在 query string。

本檔只管呈現，刻意只依賴標準函式庫；低基數分類（metric label、重試判準）不在這裡。
"""


def describe_exc(exc: BaseException, *, limit: int | None = None) -> str:
    """回傳 ``型別名: 訊息``；訊息為空時只回型別名。

    ``limit`` 是整串結果的字元上限（日誌欄位的大小界線）。
    """
    name = type(exc).__name__
    message = str(exc).strip()
    text = f"{name}: {message}" if message else name
    return text if limit is None else text[:limit]
