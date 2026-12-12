from pathlib import Path

import pytest

from flight_recorder import otlp
from flight_recorder.store import Store

FIXTURES = Path(__file__).parent / "fixtures"
LRA = FIXTURES / "lra_traces.jsonl"
GATEWAY = [FIXTURES / "gateway_export_0.pb", FIXTURES / "gateway_export_1.pb"]


@pytest.fixture
def store():
    s = Store(":memory:")
    s.add_spans(otlp.decode_file(str(LRA)))
    for f in GATEWAY:
        s.add_spans(otlp.decode_file(str(f)))
    yield s
    s.close()


@pytest.fixture
def lra_trace_ids():
    return [s["trace_id"] for s in otlp.decode_file(str(LRA)) if s["parent_id"] is None]
