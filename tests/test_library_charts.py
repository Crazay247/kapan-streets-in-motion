import io
from pathlib import Path
from library.charts import charts_payload, quake_chart, scenario_chart, unlit_chart
from library.service import Library
from library.storage import LocalStorage

REPO = Path(__file__).resolve().parents[1]

def read(rel):
    return (REPO / rel).read_text(encoding="utf-8")

def test_scenario_chart_reads_the_real_export():
    import csv
    rows = list(csv.DictReader(io.StringIO(read("outputs/demo/full/scenario_summary.csv"))))
    chart = scenario_chart(rows)
    assert chart["available"] is True
    assert chart["labels"][0] == "reference"
    assert abs(chart["series"][0]["values"][0] - 6.953) < 0.01

def test_unlit_chart_uses_mean_median_p90():
    import csv
    rows = list(csv.DictReader(io.StringIO(read(
        "outputs/analysis_extras/final_night/B_unlit_exposure.csv"))))
    chart = unlit_chart(rows)
    assert chart["labels"][0] == "P0_male"
    assert abs(chart["series"][0]["values"][0] - 0.7583) < 0.001
    assert {s["name"] for s in chart["series"]} >= {"mean", "median", "p90"}

def test_quake_chart_states_zero_stranded():
    import csv
    rows = list(csv.DictReader(io.StringIO(read(
        "outputs/analysis_extras/final_quake/quake_by_profile.csv"))))
    chart = quake_chart(rows)
    assert sum(int(r["stranded"]) for r in rows) == 0
    assert abs(chart["series"][0]["values"][0] - 3.9) < 0.01
    assert any("0" in note and "stranded" in note.lower() for note in chart["notes"])

def test_missing_source_is_an_honest_empty_state(tmp_path):
    payload = charts_payload(Library(LocalStorage(tmp_path)))
    assert [c["id"] for c in payload] == ["scenario", "unlit", "quake"]
    assert all(c["available"] is False for c in payload)
    assert all(c["reason"] for c in payload)


def test_blank_cells_are_none_never_zero():
    rows = [
        {"scenario": "a", "mean_travel_min": "", "share_unlit": "", "arrived": "10", "stranded": "0"},
        {"scenario": "b", "mean_travel_min": "7.5", "share_unlit": "0.5", "arrived": "10", "stranded": "1"},
    ]
    chart = scenario_chart(rows)
    assert chart["available"] is True
    assert chart["labels"] == ["a", "b"]
    assert chart["series"][0]["values"] == [None, 7.5]


def test_missing_columns_are_an_honest_empty_state():
    scenario = scenario_chart([{"scenario": "reference", "share_unlit": "0.1"}])
    assert scenario["available"] is False
    assert "mean_travel_min" in scenario["reason"]
    unlit = unlit_chart([{"profile": "P0_male"}])
    assert unlit["available"] is False
    assert "mean" in unlit["reason"]
    quake = quake_chart([{"profile": "P0_male"}])
    assert quake["available"] is False
    assert "mean_travel_min" in quake["reason"]


def test_empty_rows_are_an_honest_empty_state():
    for chart in (scenario_chart([]), unlit_chart([]), quake_chart([])):
        assert chart["available"] is False
        assert chart["reason"]
        assert chart["labels"] == [] and chart["series"] == []


def test_listed_item_without_stored_bytes_is_unavailable(tmp_path):
    import json
    meta = tmp_path / "thesis" / "meta" / "library.json"
    meta.parent.mkdir(parents=True)
    meta.write_text(json.dumps({
        "v": 1,
        "items": {
            "itm_1": {
                "id": "itm_1",
                "filename": "scenario_summary.csv",
                "key": "thesis/files/deadbeef/scenario_summary.csv",
                "source": "outputs/demo/full/scenario_summary.csv",
            }
        },
    }), encoding="utf-8")
    payload = {c["id"]: c for c in charts_payload(Library(LocalStorage(tmp_path)))}
    assert payload["scenario"]["available"] is False
    assert "missing" in payload["scenario"]["reason"]
    assert payload["unlit"]["reason"] == "B_unlit_exposure.csv has not been imported yet."


def test_unreadable_storage_is_an_honest_empty_state(tmp_path):
    import json

    class BrokenObjectStorage(LocalStorage):
        def get(self, key, start=None, end=None):
            if key.endswith("library.json"):
                return super().get(key, start, end)
            raise RuntimeError(f"backend offline: invalid storage key: {key!r}")

    meta = tmp_path / "thesis" / "meta" / "library.json"
    meta.parent.mkdir(parents=True)
    meta.write_text(json.dumps({
        "v": 1,
        "items": {
            "itm_1": {
                "id": "itm_1",
                "filename": "scenario_summary.csv",
                "key": "thesis/files/deadbeef/scenario_summary.csv",
                "source": "outputs/demo/full/scenario_summary.csv",
            }
        },
    }), encoding="utf-8")
    payload = {c["id"]: c for c in charts_payload(Library(BrokenObjectStorage(tmp_path)))}
    assert payload["scenario"]["available"] is False
    assert payload["scenario"]["reason"] == (
        "scenario_summary.csv could not be read from storage."
    )
    assert "backend offline" not in payload["scenario"]["reason"]
    assert "thesis/files" not in payload["scenario"]["reason"]


def test_charts_payload_reads_the_real_exports_through_storage(tmp_path):
    import json
    sources = [
        ("outputs/demo/full/scenario_summary.csv", "scenario_summary.csv",
         "outputs/demo/full/scenario_summary.csv"),
        ("outputs/analysis_extras/final_night/B_unlit_exposure.csv", "B_unlit_exposure.csv",
         "outputs/analysis_extras/final_night/B_unlit_exposure.csv"),
        ("outputs/analysis_extras/final_quake/quake_by_profile.csv", "quake_by_profile.csv",
         "outputs/analysis_extras/final_quake/quake_by_profile.csv"),
    ]
    items = {}
    for index, (rel, filename, source) in enumerate(sources):
        key = f"thesis/files/sha{index}/{filename}"
        target = tmp_path / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((REPO / rel).read_bytes())
        items[f"itm_{index}"] = {
            "id": f"itm_{index}", "filename": filename, "key": key, "source": source,
        }
    meta = tmp_path / "thesis" / "meta" / "library.json"
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(json.dumps({"v": 1, "items": items}), encoding="utf-8")
    payload = charts_payload(Library(LocalStorage(tmp_path)))
    assert [c["available"] for c in payload] == [True, True, True]
    assert payload[0]["labels"][0] == "reference"
    assert abs(payload[1]["series"][0]["values"][0] - 0.7583) < 0.001
    assert any("stranded" in note.lower() for note in payload[2]["notes"])
