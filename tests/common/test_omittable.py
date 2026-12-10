"""omitted：預設 None、OpenAPI 不宣告預設值也不帶 null，執行期仍接受 None。"""

from pydantic import BaseModel
from pydantic.json_schema import SkipJsonSchema

from rag_ocr_core.common.omittable import omitted


class _Response(BaseModel):
    name: str
    note: str | SkipJsonSchema[None] = omitted()


def test_schema_describes_the_type_only_without_default_or_null() -> None:
    prop = _Response.model_json_schema()["properties"]["note"]
    assert "default" not in prop
    assert "null" not in str(prop)


def test_runtime_defaults_to_none_and_accepts_explicit_none() -> None:
    assert _Response(name="a").note is None
    assert _Response(name="a", note=None).note is None


def test_exclude_none_dump_drops_the_key() -> None:
    assert _Response(name="a").model_dump(exclude_none=True) == {"name": "a"}
