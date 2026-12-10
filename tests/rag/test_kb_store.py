"""知識庫儲存契約：值型別的預設與不可變、例外攜帶的欄位、原檔 key，以及 `rag` 不得依賴 `pdf`／`ingest` 的分層。"""

import ast
import dataclasses
from datetime import UTC, datetime
from pathlib import Path

import pytest

import rag_ocr_core.rag
from rag_ocr_core.rag.kb_store import (
    KbChunk,
    KbChunkLevel,
    KbDatasetNotFoundError,
    KbDocument,
    KbDocumentExistsError,
    KbDocumentNotFoundError,
    KbDocumentQuery,
    KbSourceRangeError,
    KbSourceSizeMismatchError,
    KbStoreUnavailableError,
    kb_source_key,
)

_NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _document(**overrides: object) -> KbDocument:
    fields: dict[str, object] = {
        "doc_id": "d1",
        "dataset_name": "kb-a",
        "name": "範例.pdf",
        "storage_key": "kb-a/d1",
        "size_bytes": 10,
        "content_type": "application/pdf",
        "source_sha256": None,
        "status": "queued",
        "status_message": None,
        "progress": None,
        "parser": None,
        "parser_version": None,
        "generation": 0,
        "available": False,
        "metadata": {},
        "chunk_count": 0,
        "created_at": _NOW,
        "updated_at": _NOW,
        "parsed_at": None,
    }
    fields.update(overrides)
    return KbDocument(**fields)  # type: ignore[arg-type]


def test_source_key_is_dataset_slash_doc_id() -> None:
    assert kb_source_key("kb-a", "d1") == "kb-a/d1"


def test_range_error_carries_the_size_for_content_range() -> None:
    error = KbSourceRangeError("start beyond end of file", size_bytes=1234)
    assert error.size_bytes == 1234
    assert str(error) == "start beyond end of file"


def test_store_errors_are_distinct_types() -> None:
    errors = [
        KbDatasetNotFoundError,
        KbDocumentNotFoundError,
        KbDocumentExistsError,
        KbStoreUnavailableError,
        KbSourceRangeError,
        KbSourceSizeMismatchError,
    ]
    assert len(set(errors)) == len(errors)
    assert all(issubclass(error, Exception) for error in errors)
    assert not any(issubclass(a, b) for a in errors for b in errors if a is not b)


def test_chunk_defaults_describe_a_plain_available_chunk() -> None:
    chunk = KbChunk(chunk_id="c1", ordinal=0, content="內文")
    level: KbChunkLevel = chunk.level
    assert level == "chunk"
    assert chunk.available is True
    assert (chunk.positions, chunk.section_path, chunk.important_keywords) == ((), (), ())
    assert (chunk.embedding, chunk.sparse, chunk.parent_id, chunk.char_span) == (None, None, None, None)
    assert (chunk.context_header, chunk.modality, chunk.visual_kind, chunk.image_sha) == ("", "", "", "")


def test_chunk_is_frozen() -> None:
    chunk = KbChunk(chunk_id="c1", ordinal=0, content="內文")
    with pytest.raises(dataclasses.FrozenInstanceError):
        chunk.content = "改掉"  # type: ignore[misc]


def test_chunk_subclass_adds_fields_without_touching_the_contract() -> None:
    """消費端以子類別帶版面座標等額外資訊；Port 以 `KbChunk` 為型別，子類別照收。"""

    @dataclasses.dataclass(frozen=True, slots=True)
    class LocatedChunk(KbChunk):
        boxes: tuple[tuple[float, float, float, float], ...] = ()

    chunk = LocatedChunk(chunk_id="c1", ordinal=2, content="內文", boxes=((0.0, 0.0, 1.0, 1.0),))
    assert isinstance(chunk, KbChunk)
    assert (chunk.chunk_id, chunk.ordinal, chunk.boxes) == ("c1", 2, ((0.0, 0.0, 1.0, 1.0),))
    assert dataclasses.replace(chunk, content="新內文").boxes == chunk.boxes


def test_document_optional_fields_default_to_none() -> None:
    document = _document()
    assert (document.error_code, document.source_version) == (None, None)
    assert dataclasses.replace(document, generation=1).generation == 1


def test_document_query_defaults_page_the_newest_first() -> None:
    query = KbDocumentQuery(dataset_names=["kb-a"])
    assert (query.page, query.page_size, query.order_by, query.descending) == (1, 30, "created_at", True)
    assert (query.keywords, query.content_type_missing) == (None, False)
    assert (dict(query.metadata_equals), tuple(query.statuses)) == ({}, ())


def test_default_collections_are_not_shared_between_instances() -> None:
    first = KbDocumentQuery(dataset_names=["a"])
    second = KbDocumentQuery(dataset_names=["b"])
    assert first.metadata_equals is not second.metadata_equals


def test_rag_package_does_not_import_pdf_or_ingest() -> None:
    """分層：`rag` 只能依賴 `common`，不得 import `pdf`／`ingest`（切片的版面座標因此留在消費端）。"""
    rag_dir = Path(rag_ocr_core.rag.__file__).parent
    offenders: list[str] = []
    for path in sorted(rag_dir.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            offenders += [
                f"{path.name}: {name}" for name in names if name.startswith(("rag_ocr_core.pdf", "rag_ocr_core.ingest"))
            ]
    assert offenders == []
