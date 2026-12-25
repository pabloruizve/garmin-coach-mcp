"""Offline regression tests for the four advanced read-only tools."""
from datetime import date
import pytest
import running_analysis as ra
import stryd
from test_running_analysis import srv, fn


def synthetic():
    messages = []
    for t in range(361):
        if 125 <= t <= 160:
            continue
        messages.append(("record", {"timestamp":1000+t,"heart_rate":170 if t<120 else 140,
                                     "enhanced_speed":3.6,"Power":310}))
    for start, duration, step, kind in [(0,60,1,"active"),(60,60,1,"active"),
            (120,120,2,"recovery"),(240,60,1,"active"),(300,60,2,"recovery")]:
        messages.append(("lap",{"start_time":1000+start,"total_elapsed_time":duration,
            "total_timer_time":duration,"total_distance":duration*3.6,"wkt_step_index":step,"intensity":kind}))
    messages += [("workout_step",{"message_index":1,"intensity":"active","target_type":"speed",
                   "custom_target_speed_low":3.4,"custom_target_speed_high":3.8,"duration_distance":432}),
                 ("workout_step",{"message_index":2,"intensity":4,"duration_type":"time","duration_time":120}),
                 ("session",{"sport":"running"})]
    return stryd.parse_messages(messages)


def test_intervals_merge_and_missing_hr():
    p = synthetic()
    result = ra.interval_analysis(p,300)
    assert result["status"]=="ok"
    a,b = result["repetitions"]
    assert a["lap_indices"]==[1,2]
    assert a["pace_compliance"]=="in_range"
    assert a["recovery"]["hr_drop"]["30"] is None
    assert a["recovery"]["hr_drop"]["60"] is not None
    assert b["recovery"]["hr_drop"]["90"] is None
    assert result["groups"][0]["count"]==2
    assert ra.interval_analysis({**p,"laps":[p["laps"][0]]})["status"]=="intervals_not_identified"
    with pytest.raises(ValueError):
        ra.interval_analysis(p,work_lap_indices=[99])


def test_plan_matching_no_double_count():
    plan = {"date":"2026-12-22","title":"Series","workout_id":1}
    row = {"id":"1","name":"Series","date":"2026-12-22","workout_id":1,"distance_m":1000}
    out,unused = ra.match_plan([plan,dict(plan)],[row],"2026-12-25")
    assert [r["status"] for r in out]==["ambiguous","ambiguous"]
    assert unused==["1"]
    out,unused = ra.match_plan([plan],[{**row,"date":"2026-12-23"}],"2026-12-25")
    assert out[0]["status"]=="matched_other_day" and not unused
    out,_ = ra.match_plan([{**plan,"workout_id":2}],[row],"2026-12-25")
    assert out[0]["status"]=="unmatched"


@pytest.mark.parametrize("dist,days,phase",[(15000,3,"afinamiento"),(15000,10,"taper"),(15000,28,"específica"),(15000,56,"desarrollo"),(15000,57,"base"),(15001,14,"taper"),(30000,35,"específica"),(30001,21,"taper"),(30001,84,"desarrollo")])
def test_phase_boundaries(dist,days,phase):
    from datetime import timedelta
    start=date(2026,1,1)
    event={"is_race":True,"event_uuid":"one","title":"R","date":(start+timedelta(days=days)).isoformat(),"distance_meters":dist,"primary_event":True}
    assert ra.phase_for_events([event],{"one":"A"},start.isoformat())["phase"]==phase
    assert ra.phase_for_events([event],{},start.isoformat())["phase"] is None
    assert ra.phase_for_events([event],{"one":"C"},start.isoformat())["phase"]=="base"


def row(i,d,hr=140):
    return ra.activity_row({"activityId":i,"activityName":"Rodaje","startTimeLocal":d,
                            "distance":10000,"duration":3300,"averageHR":hr,"elevationGain":50},False)


def test_weekly_partial_and_coverage(srv,monkeypatch):
    monkeypatch.setattr(srv,"_today_local",lambda:date(2026,12,25))
    monkeypatch.setattr(srv,"_running_rows",lambda *a:[row(1,"2026-12-22"),row(2,"2026-12-15"),row(3,"2026-12-20")])
    monkeypatch.setattr(srv,"get_calendar_range",lambda *a:{"items":[]})
    monkeypatch.setattr(srv,"_stryd_parsed",lambda *a:synthetic())
    out=fn(srv.get_weekly_running_analysis)("2026-12-25",baseline_weeks=1,include_wellness=False)
    assert out["days_compared"]==5 and out["partial_week"]
    assert out["summary"]["count"]==out["baseline"][0]["count"]==1
    assert out["zones"]["activities_with_hr"]==1
    assert out["summary"]["load"] is None


def test_progress_balanced_and_filters(srv,monkeypatch):
    rows=[row(i,f"2026-12-{i:02}") for i in range(1,21)]
    monkeypatch.setattr(srv,"_running_rows",lambda *a:rows)
    monkeypatch.setattr(srv,"_stryd_parsed",lambda *a:synthetic())
    monkeypatch.setattr(srv._stryd,"trend_row",lambda *a:{"potencia_media_w":250,"segundos_con_potencia":120})
    out=fn(srv.get_running_progress)("2026-12-01","2026-12-20","2026-12-11",max_fit_activities=4,max_gain_m_km=5)
    assert out["fit_sample_ids"]==["1","10","11","20"]
    assert out["before"]["stryd_activity_count"]==out["after"]["stryd_activity_count"]==2
    assert out["changes"]["stryd_means"]["potencia_media_w"]["absolute"]==0


def test_context_calendar_failure(srv,monkeypatch):
    monkeypatch.setattr(srv,"_today_local",lambda:date(2026,12,25))
    def fail(*a,**kw):
        raise RuntimeError("no calendar")
    monkeypatch.setattr(srv,"get_calendar_events",fail)
    monkeypatch.setattr(srv,"get_calendar_range",lambda *a:{"items":[]})
    monkeypatch.setattr(srv,"_running_rows",lambda *a:[])
    monkeypatch.setattr(srv,"_collect_day_snapshot",lambda *a,**kw:{"metrics":{"acute_load_ratio":1.1}})
    out=fn(srv.get_training_context)("2026-12-25")
    assert out["phase_context"]["phase"] is None and "events" in out["source_errors"]
    assert out["daily_metrics"]["acute_load_ratio"]==1.1


def fake_recovery_api(srv, monkeypatch, values):
    calls = []
    def call(api, method, aid, **kw):
        assert method == "get_activity"
        calls.append(aid)
        value = values.get(aid)
        if isinstance(value, Exception):
            return None, str(value)
        return {"summaryDTO": {"recoveryHeartRate": value}}, None
    monkeypatch.setattr(srv, "_get_api", lambda: None)
    monkeypatch.setattr(srv, "_call_with_retries", call)
    monkeypatch.setattr(srv, "_RUNNING_RECOVERY_CACHE", {})
    return calls


def test_recovery_fill_cache_and_errors(srv, monkeypatch):
    calls = fake_recovery_api(srv, monkeypatch, {"1": 34, "2": None, "3": RuntimeError("timeout")})
    rows, errors = [row(i, "2026-12-22") for i in (1, 2, 3)], {}
    srv._running_fill_recovery(rows, errors)
    assert [r["recovery_hr_2min"] for r in rows] == [34, None, None]
    assert errors == {"recovery_hr:3": "timeout"}
    again = [row(i, "2026-12-22") for i in (1, 2)]
    srv._running_fill_recovery(again, {})
    assert again[0]["recovery_hr_2min"] == 34
    assert calls == ["1", "2", "3", "2"]  # solo se cachean los valores presentes


def test_recovery_fill_limit(srv, monkeypatch):
    calls = fake_recovery_api(srv, monkeypatch, {str(i): 30 for i in range(1, 11)})
    srv._running_fill_recovery([row(i, "2026-12-22") for i in range(1, 11)], {}, 3)
    assert len(calls) == 3 and calls[0] == "1" and calls[-1] == "10"


def test_recovery_reaches_week_progress_and_context(srv, monkeypatch):
    fake_recovery_api(srv, monkeypatch, {"1": 30, "2": 40})
    monkeypatch.setattr(srv, "_today_local", lambda: date(2026, 12, 25))
    monkeypatch.setattr(srv, "_running_rows", lambda *a: [row(1, "2026-12-15"), row(2, "2026-12-22")])
    monkeypatch.setattr(srv, "get_calendar_range", lambda *a: {"items": []})
    monkeypatch.setattr(srv, "get_calendar_events", lambda *a: {"events": []})
    monkeypatch.setattr(srv, "_collect_day_snapshot", lambda *a, **kw: {"metrics": {}})
    monkeypatch.setattr(srv, "_stryd_parsed", lambda *a: synthetic())
    week = fn(srv.get_weekly_running_analysis)("2026-12-25", baseline_weeks=1, include_wellness=False)
    assert week["days"][1]["running"][0]["recovery_hr_2min"] == 40
    progress = fn(srv.get_running_progress)("2026-12-10", "2026-12-25", "2026-12-20", include_stryd=False)
    assert progress["changes"]["summary_means"]["recovery_hr_2min"]["absolute"] == 10
    context = fn(srv.get_training_context)("2026-12-25")
    assert [r["recovery_hr_2min"] for r in context["recent_running"]] == [30, 40]
