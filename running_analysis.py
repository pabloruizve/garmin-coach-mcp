"""Pure calculations for the compact running analysis tools (no network or AI)."""
from __future__ import annotations

import math
from typing import Any

import stryd


def number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def ratio(a: Any, b: Any, digits: int = 2) -> float | None:
    a, b = number(a), number(b)
    return round(a / b, digits) if a is not None and b is not None and b > 0 else None


def delta(before: Any, after: Any) -> dict:
    a, b = number(before), number(after)
    if a is None or b is None:
        return {"absolute": None, "relative_pct": None}
    return {"absolute": round(b - a, 3),
            "relative_pct": round((b - a) * 100 / a, 2) if a > 0 else None}


def pace(distance_m: Any, seconds: Any) -> float | None:
    m, s = number(distance_m), number(seconds)
    return round(s * 1000 / m, 2) if m and m > 0 and s and s > 0 else None


def fit_records(parsed: dict) -> list:
    """Same parsed FIT cache used by Stryd, including runs without the pod."""
    t0 = parsed.get("t0", 0)
    return [(t0 + t, int(h), s) for t, h, s in
            zip(parsed["t"], parsed["hr"], parsed["spd"]) if h is not None and h > 0]


def zones(parsed: dict, z1_upper: int, z2_upper: int) -> dict:
    """Observed HR during timer records; large gaps get one second, not paused time.
    Also disclose the denominator: timer events are not available in this cache.
    """
    if not 60 <= z1_upper < z2_upper <= 220:
        raise ValueError("Zonas no válidas: 60 <= z1_upper < z2_upper <= 220.")
    secs = dict.fromkeys(("Z1", "Z2", "Z3"), 0.0)
    weights = stryd._weights(parsed["t"])
    for hr, w in zip(parsed["hr"], weights):
        if number(hr) is not None and hr > 0:
            secs["Z1" if hr < z1_upper else "Z2" if hr <= z2_upper else "Z3"] += w
    total = sum(secs.values())
    observed = sum(weights)
    timer = number((parsed.get("session") or {}).get("timer"))
    return {"limits_ppm": [z1_upper, z2_upper],
            "seconds": {k: round(v, 2) for k, v in secs.items()},
            "pct": {k: round(v * 100 / total, 1) if total else None for k, v in secs.items()},
            "observed_hr_seconds": round(total, 2),
            "observed_record_seconds": round(observed, 2),
            "hr_coverage_pct": round(total * 100 / observed, 1) if observed else None,
            "fit_timer_seconds": timer,
            "difference_vs_timer_seconds": round(total - timer, 2) if timer is not None else None,
            "method": "records FIT ponderados; huecos >3s pesan 1s; no son eventos exactos del temporizador"}


def recovery(summary: dict, laps: list[dict]) -> dict:
    drop = number(summary.get("recoveryHeartRate"))
    end = next((l for l in reversed(laps) if number(l.get("averageHR")) is not None), {})
    h, s = number(end.get("averageHR")), number(end.get("duration"))
    reliable = s is not None and 0 < s <= 30
    return {"recovery_hr_2min": drop, "last_lap_avg_hr": h,
            "last_lap_seconds": s, "end_hr_reliable": reliable,
            "hr_at_2min_estimated": round(h - drop) if reliable and h is not None and drop is not None and 0 <= drop <= h else None}


_LAP_FIELDS = ("distance", "duration", "movingDuration", "elapsedDuration", "averageHR",
               "maxHR", "elevationGain", "elevationLoss", "averageRunCadence",
               "groundContactTime", "verticalOscillation", "verticalRatio", "strideLength",
               "intensityType", "wktStepIndex", "directWorkoutComplianceScore")


def compact_laps(garmin: list[dict], stryd_rows: list[dict]) -> list[dict]:
    # FIT lap indices are 1-based. Do not silently align by order when indices differ.
    sr = {r["vuelta"]: r for r in stryd_rows}
    out = []
    for i, lap in enumerate(garmin, 1):
        idx = lap.get("lapIndex")
        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 1:
            idx = i
        row = {k: lap[k] for k in _LAP_FIELDS if lap.get(k) is not None}
        row["lap"] = idx
        row["pace_s_km"] = pace(lap.get("distance"), lap.get("duration"))
        gain, loss = number(lap.get("elevationGain")), number(lap.get("elevationLoss"))
        row["net_elevation_m"] = gain - loss if gain is not None and loss is not None else None
        row["pause_seconds"] = max(0, round(lap["elapsedDuration"] - lap["duration"], 2)) if number(lap.get("elapsedDuration")) is not None and number(lap.get("duration")) is not None else None
        s = sr.get(idx)
        if s is not None:
            # Rounded FIT km (2 decimals) and Garmin distances can differ slightly.
            km, m = number(s.get("km")), number(lap.get("distance"))
            dur, sd = number(lap.get("duration")), number(s.get("duracion_s"))
            match = km is not None and m is not None and abs(km * 1000 - m) <= max(15, m * 0.03)
            match = match and dur is not None and sd is not None and abs(dur - sd) <= max(3, dur * 0.03)
            if match:
                row["stryd"] = s
            else:
                row["stryd_alignment_warning"] = "La vuelta FIT y Garmin difieren en distancia o tiempo."
        out.append(row)
    return out


def _comparison_values(a: dict) -> dict:
    g, s = a.get("garmin", {}), a.get("stryd", {})
    return {
        "distance_m": g.get("distance"), "duration_s": g.get("duration"),
        "pace_garmin_s_km": g.get("pace_s_km"), "avg_hr_garmin": g.get("averageHR"),
        "max_hr_garmin": g.get("maxHR"), "elevation_gain_m": g.get("elevationGain"),
        "load_garmin": g.get("activityTrainingLoad"), "aerobic_effect": g.get("trainingEffect"),
        "speed_hr_efficiency": g.get("speed_hr_efficiency"),
        "recovery_hr_2min": a.get("recovery", {}).get("recovery_hr_2min"),
        **{k: s.get(k) for k in ("ritmo_s_km", "fc_media", "potencia_media_w", "potencia_normalizada_w",
            "w_kg", "cp_w", "pct_cp_media", "factor_intensidad", "pot_fc", "desacople_pot_fc_pct",
            "form_power_pct", "lss_kn_m", "longitud_paso_m", "ground_time_ms", "osc_vertical_cm",
            "ratio_vertical_pct", "air_power_w")},
    }


def compare(a: dict, b: dict, compare_laps: bool = True) -> dict:
    """Ordered before/after differences; never infer causal adaptation."""
    x, y = _comparison_values(a), _comparison_values(b)
    metrics = {}
    percentage_points = {"pct_cp_media", "desacople_pot_fc_pct", "form_power_pct", "ratio_vertical_pct"}
    for k in x:
        d = delta(x[k], y[k])
        if k in percentage_points:
            d["absolute_pp"] = d.pop("absolute")
            d["relative_pct"] = None
        metrics[k] = {"before": x[k], "after": y[k], **d}
    lap_rows = []
    if compare_laps:
        after = {l["lap"]: l for l in b.get("laps", [])}
        for l in a.get("laps", []):
            r = after.get(l["lap"])
            d1, d2 = number(l.get("distance")), number((r or {}).get("distance"))
            if not r or not d1 or not d2 or min(d1, d2) < 100 or abs(d1-d2) > 0.05 * max(d1, d2):
                continue
            if l.get("intensityType") != r.get("intensityType"):
                continue
            lp, rp = l.get("stryd", {}), r.get("stryd", {})
            lap_rows.append({"lap": l["lap"], "distance_m": [d1, d2],
                "pace_s_km": delta(l.get("pace_s_km"), r.get("pace_s_km")),
                "avg_hr_garmin": delta(l.get("averageHR"), r.get("averageHR")),
                "power_stryd_w": delta(lp.get("potencia_media_w"), rp.get("potencia_media_w")),
                "net_elevation_m": delta(l.get("net_elevation_m"), r.get("net_elevation_m"))})
    sources = {}
    for k in ("ground_time_fuente", "osc_vertical_fuente"):
        sources[k] = [a.get("stryd", {}).get(k), b.get("stryd", {}).get(k)]
    return {"before_id": a["activity_id"], "after_id": b["activity_id"], "metrics": metrics,
            "stryd_sources": sources, "cp_reference": [a.get("cp_reference"), b.get("cp_reference")],
            "matched_laps": lap_rows,
            "cautions": ["Diferencias descriptivas; controlar recorrido, pendiente, clima, intensidad y origen.",
                         "Vueltas: coincidencia por índice, tipo y distancia (±5 %); no garantiza mismo segmento geográfico."]}


def enrich_summary(g: dict, s: dict) -> dict:
    g = dict(g)
    g["pace_s_km"] = pace(g.get("distance"), g.get("duration"))
    sp = number(g.get("averageSpeed"))
    g["speed_hr_efficiency"] = ratio(sp * 60 if sp is not None else None, g.get("averageHR"), 3)
    g["pause_seconds"] = max(0, round(g["elapsedDuration"] - g["duration"], 2)) if number(g.get("elapsedDuration")) is not None and number(g.get("duration")) is not None else None
    s["variability_index"] = ratio(s.get("potencia_normalizada_w"), s.get("potencia_media_w"), 3)
    return g


# Consolidated analysis: deterministic, with explicit sample coverage.
def mean(values):
    nums = [n for v in values if (n := number(v)) is not None]
    return round(sum(nums) / len(nums), 3) if nums else None


def total(values):
    nums = [n for v in values if (n := number(v)) is not None]
    return round(sum(nums), 3) if nums else None


def interval_analysis(p, cp=None, work_lap_indices=None, threshold_hr=165):
    """FIT workout steps take precedence over auto-lap boundaries."""
    from bisect import bisect_left
    steps = {s.get("message_index"): s for s in p.get("workout_steps", [])}
    laps = p.get("laps", [])
    explicit = set(work_lap_indices or [])
    if work_lap_indices is not None and (not explicit or any(i < 1 or i > len(laps) for i in explicit)):
        raise ValueError("work_lap_indices debe contener índices FIT válidos (desde 1).")
    recovery_kinds = {"rest", "recovery"}
    groups = []
    for i, lap in enumerate(laps, 1):
        step = steps.get(lap.get("step_index"), {})
        kind = step.get("intensity") or lap.get("intensity")
        if work_lap_indices is not None:
            role = "work" if i in explicit else "recovery" if kind in recovery_kinds else "other"
        else:
            role = "work" if kind in ("active", "interval") else "recovery" if kind in recovery_kinds else "other"
        # Adjacent auto-laps in the same workout step are one repetition.
        key = (role, lap.get("step_index"), kind)
        if groups and groups[-1]["key"] == key and key[1] is not None and work_lap_indices is None:
            groups[-1]["laps"].append((i, lap))
        else:
            groups.append({"key": key, "laps": [(i, lap)], "step": step})
    works = [g for g in groups if g["key"][0] == "work"]
    structured = work_lap_indices is not None or any(g["key"][2] == "interval" for g in works) or (
        len(works) >= 2 and any(g["key"][0] == "recovery" for g in groups))
    out = {"status": "ok" if structured and works else "intervals_not_identified",
           "identification": "explicit_lap_indices" if work_lap_indices is not None else "fit_step_and_intensity",
           "fit_workout_steps": len(steps), "cp_w": cp, "threshold_hr": threshold_hr,
           "repetitions": [], "groups": []}
    if not structured or not works:
        return out
    t, hr, pw = p["t"], p["hr"], p["power"]
    weights = stryd._weights(t)
    def hr_near(target, lower, upper):
        j = bisect_left(t, target)
        candidates = [i for i in (j-1, j, j+1) if 0 <= i < len(t) and lower <= t[i] <= upper
                      and hr[i] is not None and hr[i] > 0 and abs(t[i]-target) <= 3]
        return hr[min(candidates, key=lambda i: abs(t[i]-target))] if candidates else None
    def segment(g):
        rows = [l for _, l in g["laps"]]
        start = number(rows[0].get("start"))
        last = rows[-1]
        end = number(last.get("start"))
        elapsed = number(last.get("elapsed"))
        end = end + elapsed if end is not None and elapsed is not None else None
        timer = total(l.get("timer") for l in rows)
        distance = total(l.get("dist") for l in rows)
        lo, hi = (bisect_left(t, start), bisect_left(t, end)) if start is not None and end is not None else (0, 0)
        s = stryd.stats(p, lo, hi, w=weights) if hi > lo else {}
        hs = [i for i in range(lo, hi) if hr[i] is not None and hr[i] > 0]
        ps = [i for i in range(lo, hi) if pw[i] is not None]
        step = g["step"]
        fast, slow = number(step.get("custom_target_speed_high")), number(step.get("custom_target_speed_low"))
        pace_actual = pace(distance, timer)
        target = [round(1000/fast, 2), round(1000/slow, 2)] if step.get("target_type") == "speed" and fast and slow and 0 < slow <= fast else None
        power = s.get("potencia_media_w") if p.get("has_stryd") else None
        return {"lap_indices": [i for i, _ in g["laps"]], "step_index": g["key"][1],
                "start_s": start, "end_s": end, "distance_m": distance, "timer_s": timer,
                "elapsed_s": round(end-start, 2) if start is not None and end is not None else None,
                "pace_s_km": pace_actual, "target_pace_s_km": target,
                "pace_compliance": ("in_range" if target[0] <= pace_actual <= target[1] else "faster" if pace_actual < target[0] else "slower") if target and pace_actual is not None else None,
                "target_distance_m": step.get("duration_distance"), "target_timer_s": step.get("duration_time"),
                "avg_hr": s.get("fc_media"), "max_hr": max((hr[i] for i in hs), default=None),
                "end_hr": hr_near(end, start, end) if start is not None and end is not None else None,
                "power_w": power, "pct_cp": ratio(100*power, cp) if power is not None else None,
                "hr_observed_s": total(weights[i] for i in hs),
                "hr_above_threshold_s": round(sum(weights[i] for i in hs if hr[i] > threshold_hr), 2) if hs else None,
                "power_observed_s": total(weights[i] for i in ps) if p.get("has_stryd") else None,
                "power_above_cp_s": round(sum(weights[i] for i in ps if pw[i] > cp), 2) if ps and cp and p.get("has_stryd") else None,
                "stryd": s if p.get("has_stryd") else None}
    for j, g in enumerate(groups):
        if g["key"][0] != "work":
            continue
        row = segment(g)
        row["repetition"] = len(out["repetitions"]) + 1
        if j+1 < len(groups) and groups[j+1]["key"][0] == "recovery":
            rec = segment(groups[j+1])
            a, b = rec["start_s"], rec["end_s"]
            rec["hr_drop"] = {}
            for sec in (30, 60, 90):
                h = hr_near(a+sec, a, b) if a is not None and b is not None and a+sec <= b else None
                rec["hr_drop"][str(sec)] = round(row["end_hr"]-h, 1) if h is not None and row["end_hr"] is not None else None
            rec["hr_drop"]["end"] = round(row["end_hr"]-rec["end_hr"], 1) if row["end_hr"] is not None and rec["end_hr"] is not None else None
            row["recovery"] = rec
        else:
            row["recovery"] = None
        out["repetitions"].append(row)
    buckets = {}
    for r in out["repetitions"]:
        # For manual/unstructured lengths, group only equal rounded distance (50 m).
        key = (r["step_index"], r["target_distance_m"] or (round(r["distance_m"]/50)*50 if r["distance_m"] and not r["target_timer_s"] else None), r["target_timer_s"])
        buckets.setdefault(key, []).append(r)
    for (step, dist, timer), reps in buckets.items():
        fields = ("pace_s_km", "power_w", "avg_hr")
        out["groups"].append({"step_index": step, "nominal_distance_m": dist, "target_timer_s": timer,
            "repetitions": [r["repetition"] for r in reps], "count": len(reps),
            "mean": {k: mean(r[k] for r in reps) for k in fields},
            "first_to_last": {k: delta(reps[0][k], reps[-1][k]) for k in fields} if len(reps)>1 else None,
            "pace_in_range_count": sum(r["pace_compliance"] == "in_range" for r in reps),
            "pace_target_count": sum(r["pace_compliance"] is not None for r in reps)})
    reps = out["repetitions"]
    out["totals"] = {"repetitions": len(reps),
                     **{k: total(r.get(k) for r in reps) for k in ("distance_m", "timer_s",
                         "hr_observed_s", "hr_above_threshold_s", "power_observed_s", "power_above_cp_s")},
                     "recoveries_identified": sum(r["recovery"] is not None for r in reps),
                     "pace_in_range_count": sum(r["pace_compliance"] == "in_range" for r in reps),
                     "pace_target_count": sum(r["pace_compliance"] is not None for r in reps)}
    out["method"] = "FC recuperación por tiempo transcurrido, tolerancia 3s/no interpolación; potencia Stryd en movimiento; medias de repeticiones sin ponderar; huecos FIT >3s no cuentan como esfuerzo."
    return out


def activity_row(a, hard=False):
    m, s, h = number(a.get("distance")), number(a.get("duration")), number(a.get("averageHR"))
    p = pace(m, s)
    gain = number(a.get("elevationGain"))
    return {"id": str(a["activityId"]) if a.get("activityId") is not None else None,
            "date": str(a.get("startTimeLocal") or "")[:10], "name": a.get("activityName"),
            "workout_id": a.get("associatedWorkoutId") or a.get("workoutId"),
            "distance_m": m, "timer_s": s, "pace_s_km": p, "avg_hr": h,
            "speed_per_hr_m_min": ratio(60000/p, h, 4) if p else None,
            "elevation_gain_m": gain, "gain_m_km": ratio(gain*1000, m) if gain is not None else None,
            "load": number(a.get("activityTrainingLoad")), "garmin_hard": hard,
            "recovery_hr_2min": number(a.get("recoveryHeartRate"))}


def aggregate(rows):
    fields = ("distance_m", "timer_s", "load")
    out = {"count": len(rows), "garmin_hard_count": sum(r["garmin_hard"] for r in rows),
           **{k: total(r.get(k) for r in rows) if rows else 0 for k in fields},
           "coverage": {k: sum(number(r.get(k)) is not None for r in rows) for k in fields}}
    out["pace_s_km"] = pace(out["distance_m"], out["timer_s"]) if all(out["coverage"][k] == len(rows) for k in ("distance_m","timer_s")) else None
    return out


def normalized_name(v):
    return " ".join(str(v or "").casefold().split())


def match_plan(plans, rows, today):
    """Unambiguous same-day match, then unambiguous exact match within one day."""
    from datetime import date
    used, out = set(), []
    for plan in plans:
        out.append({"plan": plan, "status": "pending" if plan["date"] > today else "unmatched", "activity_id": None})
    def matches(plan, row):
        if plan.get("workout_id") is not None and row.get("workout_id") is not None:
            return str(plan["workout_id"]) == str(row["workout_id"])
        return bool(normalized_name(plan.get("title"))) and normalized_name(plan.get("title")) == normalized_name(row.get("name"))
    for offset in (0, 1):
        candidates = {}
        for j, entry in enumerate(out):
            if entry["activity_id"] or entry["status"] in ("pending", "ambiguous"):
                continue
            plan = entry["plan"]
            candidates[j] = [i for i, row in enumerate(rows) if i not in used and row.get("id")
                and abs((date.fromisoformat(plan["date"])-date.fromisoformat(row["date"])).days) == offset and matches(plan, row)]
        for j, indices in candidates.items():
            if len(indices) == 1 and sum(indices[0] in v for v in candidates.values()) == 1:
                i = indices[0]
                out[j].update(status="matched" if offset == 0 else "matched_other_day", activity_id=rows[i]["id"],
                              distance_m_delta=delta((out[j]["plan"].get("estimated_distance_km") or 0)*1000 if out[j]["plan"].get("estimated_distance_km") is not None else None, rows[i]["distance_m"]))
                used.add(i)
            elif indices:
                out[j]["status"] = "ambiguous"
    return out, [r["id"] for i,r in enumerate(rows) if i not in used]


def zone_aggregate(rows, details, z1, z2):
    vals = [details[r["id"]] for r in rows if r.get("id") in details and details[r["id"]].get("observed_hr_seconds",0)>0]
    seconds = {z: round(sum(v["seconds"][z] for v in vals), 2) for z in ("Z1","Z2","Z3")}
    obs = sum(seconds.values())
    duration = total(r["timer_s"] for r in rows)
    return {"limits_ppm": [z1,z2], "activities_with_hr": len(vals), "activities_total": len(rows),
            "observed_hr_seconds": obs, "timer_seconds_all_runs": duration,
            "observed_vs_timer_pct": ratio(obs*100,duration),
            "seconds": seconds if obs else None,
            "pct_observed": {z: ratio(s*100,obs,1) for z,s in seconds.items()},
            "missing_activity_ids": [r["id"] for r in rows if r.get("id") not in details or not details[r["id"]].get("observed_hr_seconds")],
            "method": "solo records FIT con FC; no extrapolar actividad sin datos"}


def balanced_sample(rows, limit):
    if limit <= 0 or not rows:
        return []
    if len(rows) <= limit:
        return list(rows)
    if limit == 1:
        return [rows[len(rows)//2]]
    return [rows[round(i*(len(rows)-1)/(limit-1))] for i in range(limit)]


def progress_period(rows, details):
    fields = ("pace_s_km", "avg_hr", "speed_per_hr_m_min", "gain_m_km", "recovery_hr_2min")
    stryd_fields = ("ritmo_s_km","fc_media","potencia_media_w","pot_fc","form_power_pct","lss_kn_m","ground_time_ms","osc_vertical_cm","longitud_paso_m","ratio_vertical_pct")
    selected = [details[r["id"]] for r in rows if r.get("id") in details]
    return {"volume": aggregate(rows), "summary_means": {k: mean(r.get(k) for r in rows) for k in fields},
            "summary_coverage": {k: sum(number(r.get(k)) is not None for r in rows) for k in fields},
            "stryd_means": {k: mean(r.get(k) for r in selected) for k in stryd_fields},
            "stryd_coverage": {k: sum(number(r.get(k)) is not None for r in selected) for k in stryd_fields},
            "stryd_activity_count": len(selected), "stryd_ids": [r["id"] for r in rows if r.get("id") in details],
            "stryd_power_seconds": total(r.get("segundos_con_potencia") for r in selected)}


def phase_for_events(events, priorities, day):
    from datetime import date
    priorities = {normalized_name(k): str(v).upper() for k,v in priorities.items()}
    if any(v not in ("A","B","C") for v in priorities.values()):
        raise ValueError("Prioridades permitidas A, B y C.")
    classified = []
    for e in events:
        if not e.get("is_race"):
            continue
        priority = priorities.get(normalized_name(e.get("event_uuid"))) or priorities.get(normalized_name(e.get("title")))
        classified.append({**e, "priority": priority, "days_remaining": (date.fromisoformat(e["date"])-date.fromisoformat(day)).days,
                           "goal_pace_s_km": pace(e.get("distance_meters"),e.get("goal_time_seconds"))})
    classified.sort(key=lambda e:e["date"])
    chosen = next((e for e in classified if e["priority"] in ("A","B")),None)
    unknown = [e for e in classified if e["priority"] is None and (chosen is None or e["date"] <= chosen["date"])]
    if unknown:
        return {"phase":None,"reason":"unclassified_upcoming_race","next_ab":chosen,"events":classified}
    if chosen is None:
        return {"phase":"base","reason":"no_ab_in_calendar_horizon","next_ab":None,"events":classified}
    m, n = number(chosen.get("distance_meters")), chosen["days_remaining"]
    if m is None or m <= 0 or n < 0:
        return {"phase":None,"reason":"missing_event_distance_or_date","next_ab":chosen,"events":classified}
    taper, specific, development = (10,28,56) if m<=15000 else (14,35,63) if m<=30000 else (21,49,84)
    phase = "afinamiento" if n<=3 else "taper" if n<=taper else "específica" if n<=specific else "desarrollo" if n<=development else "base"
    return {"phase":phase,"next_ab":chosen,"events":classified}
