import importlib.util
from importlib.metadata import PackageNotFoundError, version

import pytest

import rag_ocr_core


def test_package_version_matches_installed_metadata() -> None:
    assert rag_ocr_core.__version__ == version("rag-ocr-core")


def test_legacy_package_name_is_not_installed() -> None:
    assert importlib.util.find_spec("envai_core") is None
    with pytest.raises(PackageNotFoundError):
        version("envai-core")
