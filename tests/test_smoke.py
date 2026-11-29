import engine


def test_package_imports() -> None:
    assert engine.__version__ == "0.1.0"
