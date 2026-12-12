from conftest import GATEWAY, LRA

from flight_recorder import cli


def run(tmp_path, *argv):
    return cli.main(["--db", str(tmp_path / "t.duckdb"), "--cases", str(tmp_path / "cases.jsonl"), *argv])


def test_ingest_flag_replay_end_to_end(tmp_path, capsys, lra_trace_ids):
    assert run(tmp_path, "ingest", str(LRA), *map(str, GATEWAY)) == 0
    assert run(tmp_path, "traces") == 0
    out = capsys.readouterr().out
    assert out.count("lra.ask") == 3 and out.count("gateway.chat") == 2
    assert run(tmp_path, "flag", lra_trace_ids[0][:10], "--note", "vent") == 0
    assert run(tmp_path, "flag", "zzzz") == 1
    assert run(tmp_path, "cases") == 0
    report = tmp_path / "r.html"
    assert run(tmp_path, "replay", "--model", "stub", "-o", str(report)) == 0
    assert report.exists() and report.with_suffix(".json").exists()
    assert "citations changed" in capsys.readouterr().out or "reworded" in report.read_text()
    assert run(tmp_path, "replay", "--model", "stub", "--fail-on-change", "-o", str(report)) in (0, 2)


def test_ingest_of_nothing_fails(tmp_path):
    empty = tmp_path / "e.json"
    empty.write_text('{"resourceSpans": []}')
    assert run(tmp_path, "ingest", str(empty)) == 1


def test_replay_without_cases_fails(tmp_path):
    assert run(tmp_path, "replay", "--model", "stub") == 1
