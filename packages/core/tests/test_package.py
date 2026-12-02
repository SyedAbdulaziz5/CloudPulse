import cloudpulse_core


def test_version_is_exposed() -> None:
    assert cloudpulse_core.__version__ == "0.1.0"
