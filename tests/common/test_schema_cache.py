"""memoize_model_json_schema：快取無參數呼叫，其餘行為與原方法一致。"""

from pydantic import BaseModel

from rag_ocr_core.common.schema_cache import memoize_model_json_schema


class _Inner(BaseModel):
    value: int


def _outer() -> type[BaseModel]:
    class Outer(BaseModel):
        inner: _Inner
        tags: list[str] = []

    return Outer


def test_parameterless_call_returns_the_same_schema_as_before() -> None:
    model = _outer()
    expected = model.model_json_schema()
    memoize_model_json_schema(model)
    assert model.model_json_schema() == expected


def test_returned_dict_is_a_copy_so_top_level_edits_do_not_leak() -> None:
    model = memoize_model_json_schema(_outer())
    first = model.model_json_schema()
    first["title"] = "changed"
    assert model.model_json_schema()["title"] != "changed"


def test_call_with_arguments_falls_back_to_the_original_method() -> None:
    model = _outer()
    expected = model.model_json_schema(ref_template="#/custom/{model}")
    memoize_model_json_schema(model)
    custom = model.model_json_schema(ref_template="#/custom/{model}")
    assert custom == expected
    assert custom != model.model_json_schema()


def test_memoizing_twice_is_idempotent() -> None:
    model = _outer()
    memoize_model_json_schema(model)
    method_after_first = model.__dict__["model_json_schema"]
    assert memoize_model_json_schema(model) is model
    assert model.__dict__["model_json_schema"] is method_after_first


def test_subclass_does_not_reuse_the_parents_cached_schema() -> None:
    parent = memoize_model_json_schema(_outer())

    class Child(parent):  # type: ignore[valid-type, misc]
        extra: int

    assert "extra" in Child.model_json_schema()["properties"]
    assert "extra" not in parent.model_json_schema()["properties"]


def test_decorating_a_subclass_of_a_memoized_model_caches_the_subclass_too() -> None:
    parent = memoize_model_json_schema(_outer())

    class Child(parent):  # type: ignore[valid-type, misc]
        extra: int

    memoize_model_json_schema(Child)
    assert "model_json_schema" in Child.__dict__
    assert "extra" in Child.model_json_schema()["properties"]
