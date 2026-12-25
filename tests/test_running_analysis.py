"""Offline regression tests for compact running tools."""
import importlib.util
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import running_analysis as ra
import stryd
from test_stryd import make_fit


@pytest.fixture(scope="module")
def srv():
    os.environ.setdefault("GARMIN_EMAIL", "x@x")
    os.environ.setdefault("GARMIN_PASSWORD", "x")
    spec = importlib.util.spec_from_file_location("running_server_under_test", ROOT / "server.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def fn(tool):
    return getattr(tool, "fn", tool)


def test_zones_boundary_pause_and_missing():
    p = {"t": [0, 1, 2, 32, 33], "hr": [139, 140, 165, 166, None],
         "session": {"timer": 5}}
    z = ra.zones(p, 140, 165)
    assert z["seconds"] == {"Z1": 1, "Z2": 2, "Z3": 1}
    assert z["pct"] == {"Z1": 25, "Z2": 50, "Z3": 25}
    assert z["hr_coverage_pct"] == 80
    assert z["difference_vs_timer_seconds"] == -1
    assert ra.zones({"t": [0], "hr": [None]}, 140, 165)["pct"]["Z1"] is None
    with pytest.raises(ValueError):
        ra.zones(p, 165, 140)


def test_compare_missing_zero_and_pp():
    a = {"activity_id": "1", "garmin": {"averageHR": 141}, "stryd": {
        "potencia_media_w": 235.9, "pct_cp_media": 78.4, "desacople_pot_fc_pct": -2.9}}
    b = {"activity_id": "2", "garmin": {"averageHR": 141}, "stryd": {
        "potencia_media_w": 243.4, "pct_cp_media": 80.9, "desacople_pot_fc_pct": 1.7}}
    c = ra.compare(a, b)["metrics"]
    assert c["potencia_media_w"] == {"before": 235.9, "after": 243.4, "absolute": 7.5, "relative_pct": 3.18}
    assert c["pct_cp_media"]["absolute_pp"] == 2.5
    assert c["desacople_pot_fc_pct"]["absolute_pp"] == 4.6
    assert c["distance_m"]["absolute"] is None
    assert ra.delta(0, 4)["relative_pct"] is None


def test_recovery_and_mismatched_laps():
    assert ra.recovery({"recoveryHeartRate": 34}, [{"averageHR": 145, "duration": 4}])["hr_at_2min_estimated"] == 111
    assert ra.recovery({"recoveryHeartRate": 34}, [{"averageHR": 145, "duration": 60}])["hr_at_2min_estimated"] is None
    l = ra.compact_laps([{"distance": 1000, "duration": 300}],
                        [{"vuelta": 1, "km": .5, "duracion_s": 150}])[0]
    assert "stryd" not in l and "stryd_alignment_warning" in l


class FakeApi:
    def __init__(self):
        self.downloads = []
        self.activities = []
    def get_activity(self, aid):
        return {"activityName": "Rodaje", "activityTypeDTO": {"typeKey": "running"},
                "summaryDTO": {"startTimeLocal": "2026-12-25T10:00:00", "distance": 360,
                 "duration": 120, "elapsedDuration": 120, "averageHR": 140,
                 "averageSpeed": 3, "recoveryHeartRate": 34}, "metadataDTO": {}}
    def get_activity_splits(self, aid):
        return {"lapDTOs": [{"lapIndex": i, "distance": 180, "duration": 60,
                              "averageHR": 140} for i in [1, 2]]}
    def get_activity_weather(self, aid):
        return {"temp": 43}
    def download_activity(self, aid, dl_fmt):
        self.downloads.append(aid)
        return make_fit(n=120, with_stryd=aid != 3)


@pytest.fixture
def api(srv, monkeypatch, tmp_path):
    a = FakeApi()
    monkeypatch.setattr(srv, "_get_api", lambda: a)
    monkeypatch.setattr(srv, "_STRYD_CACHE_DIR", tmp_path)
    monkeypatch.setenv("STRYD_CP_W", "301")
    srv._STRYD_MEM.clear()
    srv._CA_RECORDS_CACHE.clear()
    return a


def test_integrated_one_download_and_no_stryd(srv, api):
    out = fn(srv.get_running_analysis)("1", include_training_context=False, include_comparison=False)
    assert out["stryd"]["has_stryd"] is True
    assert out["stryd"]["cp_w"] == 301
    assert out["zones"]["pct"]["Z2"] == 100
    assert out["laps"][0]["stryd"]["potencia_media_w"] == 250
    assert out["garmin"]["pace_s_km"] == pytest.approx(333.33)
    # The existing standalone tools reuse the same decoded FIT.
    assert srv._ca_records(1)
    fn(srv.get_stryd_summary)("1")
    assert api.downloads == [1]
    out = fn(srv.get_running_analysis)("3", include_training_context=False, include_comparison=False)
    assert out["stryd"]["has_stryd"] is False
    assert out["zones"]["pct"]["Z2"] == 100


def test_comparison_and_ambiguous_today(srv, api, monkeypatch):
    comp = fn(srv.get_running_comparison)(["1", "2"])
    assert comp["before_id"] == "1"
    assert comp["metrics"]["potencia_media_w"]["absolute"] == 0
    assert api.downloads == [1, 2]
    monkeypatch.setattr(srv, "_ca_list_activities", lambda *args: [
        {"activityId": 1, "activityType": {"typeKey": "running"}},
        {"activityId": 2, "activityType": {"typeKey": "running"}}])
    out = fn(srv.get_running_analysis)(target_date="2026-12-25")
    assert out["status"] == "select_activity"
    assert len(out["candidates"]) == 2


def test_failed_fit_is_partial(srv, api, monkeypatch):
    def fail(*args):
        raise RuntimeError("timeout")
    monkeypatch.setattr(srv, "_stryd_parsed", fail)
    out = fn(srv.get_running_analysis)("1", include_training_context=False, include_comparison=False)
    assert out["source_errors"]["fit"] == "timeout"
    assert out["garmin"]["distance"] == 360
    assert "has_stryd" not in out["stryd"]  # failure != absence of pod
