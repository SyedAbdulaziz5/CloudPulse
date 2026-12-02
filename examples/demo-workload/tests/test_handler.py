import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "demo_handler", Path(__file__).parents[1] / "handler.py"
)
assert _spec and _spec.loader
handler = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(handler)


def test_success_emits_log_and_valid_emf(capsys: pytest.CaptureFixture[str]) -> None:
    assert handler.lambda_handler({"order_id": "o1"})["status"] == "processed"
    log, metrics = (json.loads(line) for line in capsys.readouterr().out.splitlines())
    assert log == {"level": "INFO", "message": "order processed", "order_id": "o1"}
    directive = metrics["_aws"]["CloudWatchMetrics"][0]
    assert all(m["Name"] in metrics for m in directive["Metrics"])
    assert metrics["OrdersProcessed"] == 1


def test_failure_raises_after_logging(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(handler.OrderRejectedError):
        handler.lambda_handler({"order_id": "o2", "fail": True})
    log, metrics = (json.loads(line) for line in capsys.readouterr().out.splitlines())
    assert log["level"] == "ERROR"
    assert metrics["OrdersFailed"] == 1
