"""ContractModel：有預設值的欄位在序列化契約裡標成必有，驗證行為不變。"""

from pydantic import Field

from rag_ocr_core.common.contract_model import ContractModel


class _Response(ContractModel):
    name: str
    items: list[str] = Field(default_factory=list)
    label: str | None = None


def test_defaulted_fields_are_required_in_the_serialization_schema() -> None:
    schema = _Response.model_json_schema(mode="serialization")
    assert set(schema["required"]) == {"name", "items", "label"}


def test_validation_schema_keeps_defaulted_fields_optional() -> None:
    schema = _Response.model_json_schema(mode="validation")
    assert schema["required"] == ["name"]


def test_construction_may_still_omit_defaulted_fields() -> None:
    response = _Response(name="a")
    assert response.items == []
    assert response.label is None
