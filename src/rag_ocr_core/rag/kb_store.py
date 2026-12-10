"""知識庫儲存層契約：資料集、文件、切片與原檔的值型別、例外與 Port。

只有契約，沒有實作：消費端自己實作 Port（Postgres、記憶體或別的），由 composition root 注入。本模組不碰 I/O、
不依賴任何資料庫或物件儲存套件，也不依賴 `rag_ocr_core.pdf`——切片要帶 PDF 座標這類版面資訊時，由消費端以
`KbChunk` 的子類別擴充，不進這裡。

- 知識庫一律以邏輯名稱指定，名稱到儲存層識別碼的解析是實作的事。
- 文件與切片 id 是穩定的 `doc_id`／`chunk_id`，既有對話的引用與來源預覽才不會斷。
- 文件與它的全部切片在同一個交易內寫入（`upsert_document`）；讀者只會看到整份舊版或整份新版。
- 分段寫入走 `stage_chunks` → `publish_staged`：暫存世代的切片 ``available`` 為 false，發佈前不會被檢索到。
- 檢索不在本模組。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

__all__ = [
    "KbChunk",
    "KbChunkAdminPort",
    "KbChunkEncoderPort",
    "KbChunkLevel",
    "KbChunkRecord",
    "KbDataset",
    "KbDatasetNotFoundError",
    "KbDatasetProgress",
    "KbDatasetStats",
    "KbDatasetStorePort",
    "KbDocument",
    "KbDocumentExistsError",
    "KbDocumentNotFoundError",
    "KbDocumentQuery",
    "KbDocumentStatus",
    "KbDocumentStorePort",
    "KbEncodedText",
    "KbSourceObject",
    "KbSourceRangeError",
    "KbSourceSizeMismatchError",
    "KbSourceStorePort",
    "KbSourceStream",
    "KbStatsPort",
    "KbStorePort",
    "KbStoreUnavailableError",
    "kb_source_key",
]

KbDocumentStatus = Literal["queued", "parsing", "deferred", "succeeded", "failed", "cancelled"]
"""文件解析狀態。"""

KbChunkLevel = Literal["chunk", "parent", "child", "table"]
"""`chunk`：平切（不分層的一般切片）；`parent`／`child`／`table`：父子檢索與整表切片。"""


class KbDatasetNotFoundError(Exception):
    """該名稱的知識庫還沒建立。"""


class KbDocumentNotFoundError(Exception):
    """該文件不存在，或不屬於指定的知識庫。"""


class KbDocumentExistsError(Exception):
    """要新增的 doc_id 已存在（重新解析請改設狀態，不要再插一次）。"""


class KbStoreUnavailableError(Exception):
    """知識庫儲存層暫時無法服務（連線、逾時、上游錯誤）；呼叫端應回 503，不當成查無資料。"""


class KbSourceRangeError(Exception):
    """要求的 Range 起點超出原檔大小（或區間顛倒）；呼叫端可回 416，並以 ``size_bytes`` 填
    ``Content-Range: bytes */N``。"""

    def __init__(self, message: str, *, size_bytes: int) -> None:
        super().__init__(message)
        self.size_bytes = size_bytes


class KbSourceSizeMismatchError(Exception):
    """上傳串流的實際位元組數與宣告的 ``size_bytes`` 不符；原檔不會被寫入（或已被移除）。"""


@dataclass(frozen=True, slots=True)
class KbDataset:
    name: str
    display_name: str
    embedding_model: str
    embedding_max_tokens: int
    chunk_profile: Mapping[str, Any]
    """切塊與解析參數；鍵由解析端定義。"""
    created_at: datetime


@dataclass(frozen=True, slots=True)
class KbDocument:
    doc_id: str
    dataset_name: str
    name: str
    storage_key: str
    """原檔在 `KbSourceStorePort` 的 key。"""
    size_bytes: int | None
    content_type: str | None
    source_sha256: str | None
    status: KbDocumentStatus
    status_message: str | None
    progress: float | None
    """0–1；只有 `parsing` 時有意義。"""
    parser: str | None
    parser_version: str | None
    generation: int
    """整份重寫一次加一。"""
    available: bool
    metadata: Mapping[str, Any]
    """文件層 metadata（類別、年度…），鍵由消費端定義。"""
    chunk_count: int
    """即時計數，不是反正規化計數器（計數器會漂移）。"""
    created_at: datetime
    updated_at: datetime
    parsed_at: datetime | None
    error_code: str | None = None
    """失敗或延後的分類碼（如 ``storage_missing``、``parse_empty``），字彙由消費端定義；
    管理介面據此分辨「原檔已不在」「解析結果為空」等情況，`status_message` 只是給人看的文字。"""
    source_version: str | None = None
    """來源端的版本字串（由解析端寫入）；同步比對它決定是否重寫整份。自己入庫的文件不填。"""


@dataclass(frozen=True, slots=True)
class KbChunk:
    """完整切片：寫入（`upsert_document`）與內部讀取用。讀取時向量預設不帶。

    帶版面座標等額外資訊的切片，由消費端繼承本類別加欄位；Port 以本類別為型別，子類別照收。
    """

    chunk_id: str
    ordinal: int
    """文件內順序。"""
    content: str
    """原文：顯示、引用、句子定位用。"""
    level: KbChunkLevel = "chunk"
    parent_id: str | None = None
    page_from: int | None = None
    page_to: int | None = None
    positions: tuple[tuple[int, int, int, int, int], ...] = ()
    """`(頁, left, bottom, right, top)`，PDF 使用者空間。閱讀順序用上緣。"""
    section_path: tuple[str, ...] = ()
    char_span: tuple[int, int] | None = None
    context_header: str = ""
    """嵌入時接在內文前的脈絡標頭；空字串＝只嵌內文。"""
    important_keywords: tuple[str, ...] = ()
    available: bool = True
    embedding: Sequence[float] | None = None
    """dense 向量（已 L2 正規化）。寫入時必填。"""
    sparse: Mapping[int, float] | None = None
    """sparse 詞彙權重（token id → 權重）。寫入時必填。"""
    modality: str = ""
    """``visual``＝視覺轉寫；``text``＝文字層；空字串＝舊列，讀取端退回內容前綴。"""
    visual_kind: str = ""
    """``flowchart``／``chart``／``table``；不是視覺切片就空字串。"""
    image_sha: str = ""
    """裁圖 SHA-256。空字串＝沒有留下像素。"""


@dataclass(frozen=True, slots=True)
class KbChunkRecord:
    """管理頁看到的切片。"""

    chunk_id: str
    content: str
    important_keywords: tuple[str, ...]
    available: bool
    ordinal: int = 0
    level: KbChunkLevel = "chunk"
    page_from: int | None = None
    page_to: int | None = None
    section_path: tuple[str, ...] = ()
    context_header: str = ""
    positions: tuple[tuple[int, int, int, int, int], ...] = ()


@dataclass(frozen=True, slots=True)
class KbDocumentQuery:
    dataset_names: Sequence[str]
    metadata_equals: Mapping[str, str | Sequence[str]] = field(default_factory=dict)
    """鍵必須存在且值相等（或屬於清單）；缺鍵的文件不放行；語意是等於（is）或屬於清單（in）。"""
    keywords: str | None = None
    """文件名稱子字串。"""
    statuses: Sequence[KbDocumentStatus] = ()
    content_type_missing: bool = False
    """只要還沒記錄文件型別（`content_type` 為 NULL）的文件；回填用。"""
    page: int = 1
    page_size: int = 30
    order_by: Literal["created_at", "updated_at", "name"] = "created_at"
    descending: bool = True


@dataclass(frozen=True, slots=True)
class KbDatasetProgress:
    """只看文件處理進度、不算切塊：不必掃全部切片，總覽類端點用這個。"""

    dataset_name: str
    document_count: int
    status_counts: Mapping[KbDocumentStatus, int]
    updated_at: datetime | None = None
    """知識庫最後一次變動的時間；不知道時為 ``None``。"""
    oldest_pending_at: datetime | None = None
    """`queued`／`parsing` 文件中最久沒有進展的那份的最後更新時間（解析延遲告警用）；沒有待解析文件時為 ``None``。"""


@dataclass(frozen=True, slots=True)
class KbDatasetStats:
    dataset_name: str
    document_count: int
    status_counts: Mapping[KbDocumentStatus, int]
    chunk_count: int
    token_count: int | None = None
    """已索引的 token 總數；儲存層不記錄時為 ``None``。"""
    updated_at: datetime | None = None
    """知識庫最後一次變動的時間；不知道時為 ``None``。"""
    oldest_pending_at: datetime | None = None
    """`queued`／`parsing` 文件中最久沒有進展的那份的最後更新時間（解析延遲告警用）；沒有待解析文件時為 ``None``。"""


class KbDatasetStorePort(Protocol):
    """知識庫本身。"""

    async def list_datasets(self) -> list[KbDataset]: ...

    async def get_dataset(self, name: str) -> KbDataset | None: ...

    async def ensure_dataset(
        self,
        name: str,
        *,
        display_name: str,
        chunk_profile: Mapping[str, Any],
    ) -> KbDataset:
        """已存在就原樣回傳（不覆寫參數）；不存在則建立，連同它的切片分割與索引。"""
        ...

    async def update_dataset(
        self, name: str, *, display_name: str | None = None, chunk_profile: Mapping[str, Any] | None = None
    ) -> KbDataset:
        """``None`` 的欄位維持原值；查無丟 `KbDatasetNotFoundError`。"""
        ...


class KbDocumentStorePort(Protocol):
    """文件、整份切片與 metadata。"""

    async def upsert_document(self, document: KbDocument, chunks: Sequence[KbChunk]) -> None:
        """文件與全部切片在同一個交易內寫入；同一文件已存在時以這一版完整取代舊切片，`generation` 加一。

        切片的 `embedding`、`sparse` 必須在呼叫前算好（交易內不做外部呼叫）。
        """
        ...

    async def stage_chunks(self, dataset_name: str, doc_id: str, generation: int, chunks: Sequence[KbChunk]) -> None:
        """把這一批切片寫進指定 generation，``available`` 為 false。同一 ``chunk_id`` 再寫一次不改內容。

        不刪既有切片、不改文件列。檢索只看 ``available``，所以這一批在發佈前不會被搜到。
        """
        ...

    async def discard_staged(self, dataset_name: str, doc_id: str, generation: int, *, from_ordinal: int) -> None:
        """刪掉暫存世代裡 ``ordinal >= from_ordinal`` 的切片。

        只刪尚未發佈的世代：``generation`` 不大於文件列的現行值時不做事。
        """
        ...

    async def publish_staged(self, document: KbDocument, generation: int) -> None:
        """同一個交易：刪掉其他 generation、把這一代改成可檢索，文件列改成 ``document``。

        ``generation`` 用參數，不再加一。
        """
        ...

    async def set_document_status(
        self,
        doc_id: str,
        status: KbDocumentStatus,
        *,
        message: str | None = None,
        progress: float | None = None,
    ) -> None:
        """只改解析狀態（排隊、解析中、失敗、取消），不動切片。查無丟 `KbDocumentNotFoundError`。"""
        ...

    async def delete_document(self, doc_id: str) -> None:
        """連同切片刪除；不存在時不報錯。原檔另由 `KbSourceStorePort.delete` 處理。"""
        ...

    async def get_document(self, doc_id: str) -> KbDocument | None: ...

    async def list_documents(self, query: KbDocumentQuery) -> tuple[list[KbDocument], int]:
        """一頁文件與符合條件的總數。"""
        ...

    async def list_document_chunks(self, doc_id: str, *, include_vectors: bool = False) -> list[KbChunk]:
        """該文件全部切片，依 `ordinal`。"""
        ...

    async def update_document_metadata(self, doc_id: str, patch: Mapping[str, Any]) -> None:
        """合併進文件 metadata；值為 ``None`` 的鍵刪除。查無丟 `KbDocumentNotFoundError`。"""
        ...

    async def update_documents_metadata(self, patches: Mapping[str, Mapping[str, Any]]) -> None:
        """批次版 `update_document_metadata`（doc_id → patch），同一交易。"""
        ...

    async def fill_missing_content_type(self, doc_id: str, content_type: str) -> bool:
        """只在文件列還沒記錄 `content_type`（NULL）時寫入，絕不覆蓋已有的值；回傳是否真的寫了。

        不動 `generation` 與 `updated_at`：型別是入庫時就確定的事實，補記它不是文件內容有變。
        文件不存在也回 ``False``（回填列出與寫入之間可能被刪除）。
        """
        ...

    async def metadata_summary(self, dataset_name: str) -> dict[str, dict[str, int]]:
        """每個 metadata 鍵的各值與文件數；值是清單時逐項計數。"""
        ...


class KbChunkAdminPort(Protocol):
    """管理介面的單一切片增改刪。"""

    async def list_chunks(
        self,
        dataset_name: str,
        document_id: str,
        *,
        page: int,
        page_size: int,
        keywords: str | None,
        level: str | None = None,
    ) -> tuple[list[KbChunkRecord], int]:
        """一頁切片與該文件（套用 ``keywords``／``level`` 後）的切片總數，依文件內順序。"""
        ...

    async def add_chunk(
        self,
        dataset_name: str,
        document_id: str,
        *,
        content: str,
        important_keywords: list[str],
        context_header: str = "",
        chunk_id: str | None = None,
    ) -> KbChunkRecord:
        """實作應在交易外重算該片的 dense＋sparse。

        ``chunk_id`` 給定時沿用它（同一個 id 重複執行不會多出切片）：呼叫端需要指定切片 id 時用。
        ``None`` 由實作產生。
        """
        ...

    async def update_chunk(
        self,
        dataset_name: str,
        document_id: str,
        chunk_id: str,
        *,
        content: str | None,
        important_keywords: list[str] | None,
        available: bool | None,
        context_header: str | None = None,
    ) -> None:
        """``None`` 的欄位維持原值；內文或脈絡標頭有變時重嵌。"""
        ...

    async def delete_chunks(self, dataset_name: str, document_id: str, chunk_ids: list[str]) -> None: ...


class KbStatsPort(Protocol):
    """一條聚合查詢回所有指定知識庫的計數。

    要切塊數（單一知識庫的統計、資料集資訊）用 `dataset_stats`；只要文件數與解析進度（總覽）用
    `dataset_progress`——切塊數得掃全部切片，跨很多知識庫時是這類端點裡最慢的一步，而總覽用不到。
    """

    async def dataset_stats(self, dataset_names: Sequence[str]) -> list[KbDatasetStats]:
        """每個名稱一筆；尚未建立的知識庫回全 0，不丟例外。"""
        ...

    async def dataset_progress(self, dataset_names: Sequence[str]) -> list[KbDatasetProgress]:
        """每個名稱一筆；尚未建立的知識庫回全 0，不丟例外。"""
        ...


@dataclass(frozen=True, slots=True)
class KbEncodedText:
    dense: list[float]
    """L2 正規化後的 dense 向量。"""
    sparse: dict[int, float]
    """token id（0 起算）→ 權重；只含正值。"""


class KbChunkEncoderPort(Protocol):
    """切片與查詢的 dense＋sparse 編碼：同一次推論取兩者。

    `KbStorePort` 的切片編修與檢索 adapter 都經這裡，入庫與查詢才保證出自同一個模型、同一個截斷長度。
    """

    async def encode(self, texts: Sequence[str], *, batch: bool) -> list[KbEncodedText]:
        """``batch=True`` 走服務的低優先層（入庫、回填）；查詢用 ``False``。"""
        ...


class KbStorePort(KbDatasetStorePort, KbDocumentStorePort, KbChunkAdminPort, KbStatsPort, Protocol):
    """同一個儲存層的完整契約；消費端只依賴它用得到的那一個子 port。"""


@dataclass(frozen=True, slots=True)
class KbSourceObject:
    key: str
    size_bytes: int
    content_type: str | None
    etag: str | None


@dataclass(frozen=True, slots=True)
class KbSourceStream:
    """原檔（或其中一段）的串流。``byte_range`` 為實際送出的閉區間，整份時為 ``None``。"""

    object: KbSourceObject
    byte_range: tuple[int, int] | None
    body: AsyncIterator[bytes]


def kb_source_key(dataset_name: str, doc_id: str) -> str:
    """原檔 key 的唯一產生處：一份文件一個物件，換版時覆寫同一個 key。"""
    return f"{dataset_name}/{doc_id}"


class KbSourceStorePort(Protocol):
    """原檔儲存（上傳、預覽與下載、刪除），物件儲存實作。解析端也從這裡讀原檔。"""

    async def put(
        self, key: str, body: AsyncIterator[bytes], *, size_bytes: int, content_type: str | None
    ) -> KbSourceObject:
        """覆寫同 key。``size_bytes`` 與實際位元組數不符時丟 `KbSourceSizeMismatchError`，不留半份物件；
        儲存層無法服務時丟 `KbStoreUnavailableError`。"""
        ...

    async def stat(self, key: str) -> KbSourceObject | None: ...

    async def open(self, key: str, *, byte_range: tuple[int, int | None] | None = None) -> KbSourceStream:
        """``byte_range`` 為 HTTP Range 的 (start, end)，end 為 ``None`` 表示到檔尾。

        查無丟 `KbDocumentNotFoundError`；``start`` 超出檔案大小丟 `KbSourceRangeError`。
        ``end`` 超出檔尾時收斂到檔尾，回傳串流的 ``byte_range`` 是實際送出的閉區間。
        """
        ...

    async def delete(self, key: str) -> None:
        """不存在時不報錯。"""
        ...
