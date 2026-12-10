from importlib.metadata import version

import rag_ocr_core


def test_package_version_matches_installed_metadata() -> None:
    assert rag_ocr_core.__version__ == version("rag-ocr-core")
