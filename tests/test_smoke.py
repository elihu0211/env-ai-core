from importlib.metadata import version

import envai_core


def test_package_version_matches_installed_metadata() -> None:
    assert envai_core.__version__ == version("envai-core")
