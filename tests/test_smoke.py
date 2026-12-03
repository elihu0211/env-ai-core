import envai_core


def test_package_importable() -> None:
    assert envai_core.__version__ == "0.1.0"
