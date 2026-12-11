import importlib


def test_package_importable() -> None:
    module = importlib.import_module("adp_core")
    assert module.__version__ == "0.1.0"
