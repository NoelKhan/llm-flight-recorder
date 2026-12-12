import json

import pytest
from conftest import GATEWAY, LRA
from fastapi.testclient import TestClient

from flight_recorder.app import create_app
from flight_recorder.store import Store


@pytest.fixture
def client(tmp_path):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<html>ui</html>")
    store = Store()
    app = create_app(store, str(tmp_path / "cases.jsonl"), str(ui))
    with TestClient(app) as c:
        c.cases = tmp_path / "cases.jsonl"
        yield c


def test_receiver_accepts_json_and_protobuf(client):
    for line in LRA.read_text().splitlines():
        r = client.post("/v1/traces", content=line, headers={"Content-Type": "application/json"})
        assert r.status_code == 200 and r.json() == {}
    r = client.post("/v1/traces", content=GATEWAY[0].read_bytes(), headers={"Content-Type": "application/x-protobuf"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/x-protobuf"
    traces = client.get("/api/traces").json()["traces"]
    assert len(traces) == 4
    assert len(client.get("/api/traces", params={"q": "gateway"}).json()["traces"]) == 1


def test_bad_export_is_400(client):
    r = client.post("/v1/traces", content=b"{not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_detail_flag_and_cases(client):
    first = json.loads(LRA.read_text().splitlines()[0])
    tid = first["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["traceId"]
    client.post("/v1/traces", content=json.dumps(first), headers={"Content-Type": "application/json"})
    detail = client.get("/api/traces/" + tid).json()
    assert detail["flag"] is None and len(detail["spans"]) >= 3
    r = client.post("/api/traces/%s/flag" % tid, json={"note": "vent answer"})
    assert r.status_code == 200
    case = r.json()["case"]
    assert case["note"] == "vent answer" and case["documents"] and case["request"]["messages"]
    assert client.get("/api/traces/" + tid).json()["flag"]["case_id"] == case["case_id"]
    assert [c["case_id"] for c in client.get("/api/cases").json()["cases"]] == [case["case_id"]]
    assert client.get("/api/traces").json()["traces"][0]["flagged"] is True
    # Flagging twice replaces the case instead of duplicating it.
    client.post("/api/traces/%s/flag" % tid, json={"note": "again"})
    assert len(client.cases.read_text().splitlines()) == 1


def test_gateway_trace_cannot_become_a_case(client):
    client.post("/v1/traces", content=GATEWAY[0].read_bytes(), headers={"Content-Type": "application/x-protobuf"})
    tid = client.get("/api/traces").json()["traces"][0]["trace_id"]
    r = client.post("/api/traces/%s/flag" % tid, json={})
    assert r.status_code == 422 and "input messages" in r.json()["detail"]
    assert client.get("/api/traces/" + "0" * 32).status_code == 404


def test_serves_built_ui(client):
    assert "ui" in client.get("/").text
    assert client.get("/api/health").json() == {"ok": True}
