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
