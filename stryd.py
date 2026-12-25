"""Datos de Stryd que viajan en el FIT de Garmin como developer fields.

Módulo puro (sin red ni dependencias del servidor): parsea el FIT, agrega por actividad/vuelta y calcula
curva de potencia. server.py solo descarga el FIT y expone las herramientas.

Reglas de Pablo:
- Ground Time y oscilación vertical: siempre de Stryd; si Stryd no los trae, del reloj (y se indica la fuente).
- Si una actividad no lleva Stryd (data field no activo), todo devuelve has_stryd=False y un aviso, nunca ceros.
- CP: lo fija él (parámetro/entorno). El CP que guarda el FIT se devuelve aparte, solo informativo.
"""
from __future__ import annotations

import gzip
import io
import json
import os
from bisect import bisect_left
from datetime import timezone
from pathlib import Path
from typing import Any, Iterable

CACHE_VERSION = 2
PAUSE_GAP_S = 3.0         # un hueco mayor entre records es una pausa del reloj (timer parado): ese tiempo no cuenta en las medias
MAX_GAP_S = 10.0          # un hueco mayor entre records es una pausa: no se rellena ni pesa más de esto
MIN_STRYD_SAMPLES = 30    # samples con potencia > 0 para considerar que la actividad lleva Stryd
CURVE_DURATIONS = [5, 10, 30, 60, 180, 300, 600, 1200, 1800, 3600]
CP_DURATIONS = [180, 300, 600, 1200]

# nombre del developer field en el FIT -> clave interna
_REC_DEV = {
    "Power": "power", "Form Power": "form", "Leg Spring Stiffness": "lss", "Air Power": "air",
    "Ground Time": "gct", "Vertical Oscillation": "vo", "Impact Loading Rate": "ilr",
    "Stryd Temperature": "temp", "Stryd Humidity": "hum", "Cadence": "cad",
}
_INTENSITY = {0: "active", 1: "rest", 2: "warmup", 3: "cooldown", 4: "recovery", 5: "interval", 6: "other"}
MIN_MOVING_SPEED = 0.5    # m/s: por debajo, el corredor está parado (la app de Stryd también cuenta solo "tiempo en movimiento")
_SERIES = ["hr", "spd", "power", "form", "lss", "air", "gct", "vo", "gct_g", "vo_g", "ilr", "temp", "hum", "cad", "cad_g"]
# ≤ 0 no es una medida válida (el pod devuelve 0 mientras no detecta pisada)
_POSITIVE_ONLY = {"hr", "lss", "gct", "vo", "gct_g", "vo_g", "ilr", "cad", "cad_g"}


def _n(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return None if f != f else f


def _ts(v: Any) -> float | None:
    if v is None:
        return None
    if hasattr(v, "timestamp"):
        if getattr(v, "tzinfo", None) is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.timestamp()
    return _n(v)


# ---------------------------------------------------------------- parseo

def parse_messages(messages: Iterable[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    """(tipo, {campo: valor}) de cada mensaje del FIT -> estructura compacta cacheable."""
    raw: dict[str, list] = {k: [] for k in _SERIES}
    ts: list[float] = []
    laps: list[dict[str, Any]] = []
    session: dict[str, Any] = {}
    workout_steps: list[dict[str, Any]] = []
    for mtype, v in messages:
        if mtype == "record":
            t = _ts(v.get("timestamp"))
            if t is None:
                continue
            ts.append(t)
            row: dict[str, float | None] = {k: None for k in _SERIES}
            for fname, key in _REC_DEV.items():
                row[key] = _n(v.get(fname))
            row["hr"] = _n(v.get("heart_rate"))
            row["spd"] = _n(v.get("enhanced_speed", v.get("speed")))
            row["gct_g"] = _n(v.get("stance_time"))    # ms (reloj)
            row["cad_g"] = _n(v.get("cadence"))        # zancadas/min (reloj; la app muestra pasos/min = el doble)
            vo_mm = _n(v.get("vertical_oscillation"))  # mm (reloj) -> cm
            row["vo_g"] = vo_mm / 10.0 if vo_mm is not None else None
            for k in _SERIES:
                x = row[k]
                if x is not None and k in _POSITIVE_ONLY and x <= 0:
                    x = None
                raw[k].append(x)
        elif mtype == "lap":
            laps.append({
                "start": _ts(v.get("start_time")),
                "elapsed": _n(v.get("total_elapsed_time")),
                "timer": _n(v.get("total_timer_time")),
                "dist": _n(v.get("total_distance")),
                "intensity": _INTENSITY.get(v.get("intensity"), v.get("intensity")) if isinstance(v.get("intensity"), int) else v.get("intensity"),
                "lap_power": _n(v.get("Lap Power")),
                "step_index": v.get("wkt_step_index"),
                "avg_hr": _n(v.get("avg_heart_rate")),
                "max_hr": _n(v.get("max_heart_rate")),
            })
        elif mtype == "workout_step":
            # Keep only the decoded FIT fields needed for actual workout targets.
            # Old v2 caches can be lazily enriched for interval analysis.
            keys = ("message_index", "duration_type", "duration_distance", "duration_time",
                    "duration_step", "repeat_steps", "target_type", "target_speed_zone",
                    "custom_target_speed_low", "custom_target_speed_high",
                    "custom_target_heart_rate_low", "custom_target_heart_rate_high",
                    "custom_target_power_low", "custom_target_power_high", "target_value")
            step = {k: v[k] for k in keys if isinstance(v.get(k), (str, int, float))}
            intensity = v.get("intensity")
            step["intensity"] = _INTENSITY.get(intensity, intensity) if isinstance(intensity, int) else intensity
            workout_steps.append(step)
        elif mtype == "session":
            session = {
                "cp_fit": _n(v.get("CP")), "weight": _n(v.get("Weight")), "height": _n(v.get("Height")),
                "base_hum": _n(v.get("Baseline Humidity")), "base_temp": _n(v.get("Baseline Temperature")),
                "base_elev": _n(v.get("Baseline Elevation")),
                "sport": v.get("sport"), "start": _ts(v.get("start_time")),
                "dist": _n(v.get("total_distance")), "timer": _n(v.get("total_timer_time")),
            }
    t0 = ts[0] if ts else 0.0
    out: dict[str, Any] = {"v": CACHE_VERSION, "t0": t0, "t": [round(t - t0, 2) for t in ts], "laps": laps, "session": session, "workout_steps": workout_steps}
    for k in _SERIES:
        out[k] = [None if x is None else round(x, 3) for x in raw[k]]
    for lap in laps:
        if lap["start"] is not None:
            lap["start"] = round(lap["start"] - t0, 2)
    out["has_stryd"] = sum(1 for x in raw["power"] if x is not None and x > 0) >= MIN_STRYD_SAMPLES
    return out


def parse_fit_bytes(data: bytes) -> dict[str, Any]:
    import fitparse  # type: ignore

    fit = fitparse.FitFile(io.BytesIO(data))
    return parse_messages(
        (str(m.name), m.get_values()) for m in fit.get_messages() if m.name in ("record", "lap", "session", "workout_step")
    )


# ---------------------------------------------------------------- caché en disco

def cache_load(cache_dir: Path, activity_id: int) -> dict[str, Any] | None:
    try:
        with gzip.open(cache_dir / f"{int(activity_id)}.json.gz", "rt", encoding="utf-8") as fh:
            p = json.load(fh)
        return p if isinstance(p, dict) and p.get("v") == CACHE_VERSION else None
    except (OSError, ValueError):
        return None


def cache_store(cache_dir: Path, activity_id: int, parsed: dict[str, Any]) -> None:
    """Best effort: si el volumen no es escribible, simplemente no se cachea."""
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = cache_dir / f"{int(activity_id)}.json.gz.tmp"
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(parsed, fh, separators=(",", ":"))
        os.replace(tmp, cache_dir / f"{int(activity_id)}.json.gz")
    except OSError:
        pass


# ---------------------------------------------------------------- agregación

def _weights(t: list[float]) -> list[float]:
    n = len(t)
    # Con el reloj en pausa no hay records: el hueco no es esfuerzo. Un record antes de una pausa pesa 1 s, no el hueco.
    return [(g if 0.0 < (g := t[i + 1] - t[i]) <= PAUSE_GAP_S else 1.0) if i + 1 < n else 1.0 for i in range(n)]


def _wmean(p: dict, w: list[float], key: str, lo: int, hi: int, sel: list[bool] | None = None,
           need: tuple[str, ...] = ()) -> tuple[float | None, float]:
    s = ws = 0.0
    arr = p[key]
    for i in range(lo, hi):
        if sel is not None and not sel[i]:
            continue
        x = arr[i]
        if x is None or any(p[k][i] is None for k in need):
            continue
        s += x * w[i]
        ws += w[i]
    return (s / ws, ws) if ws > 0 else (None, 0.0)


def _wmean_pref(p: dict, w: list[float], k_stryd: str, k_garmin: str, lo: int, hi: int,
                sel: list[bool] | None) -> tuple[float | None, str | None]:
    """Media con preferencia Stryd -> reloj por muestra. Devuelve (media, fuente)."""
    s = ws_s = wg = sg = 0.0
    for i in range(lo, hi):
        if sel is not None and not sel[i]:
            continue
        x = p[k_stryd][i]
        if x is not None:
            s += x * w[i]
            ws_s += w[i]
            continue
        x = p[k_garmin][i]
        if x is not None:
            sg += x * w[i]
            wg += w[i]
    if ws_s + wg <= 0:
        return None, None
    src = "stryd" if wg == 0 else ("garmin" if ws_s == 0 else "mixta")
    return (s + sg) / (ws_s + wg), src


def _r(x: float | None, nd: int = 1) -> float | None:
    return None if x is None else round(x, nd)


def series_1hz(t: list[float], power: list[float | None], lo: int = 0, hi: int | None = None) -> list[float]:
    """Potencia a 1 Hz: rellena huecos de hasta MAX_GAP_S con el último valor; las pausas no se rellenan."""
    hi = len(t) if hi is None else hi
    out: list[float] = []
    last_t: float | None = None
    last_v = 0.0
    for i in range(lo, hi):
        v = power[i]
        if v is None:
            continue
        if last_t is not None:
            gap = int(round(t[i] - last_t))
            if 1 < gap <= MAX_GAP_S:
                out.extend([last_v] * (gap - 1))
        out.append(v)
        last_t, last_v = t[i], v
    return out


def normalized_power(series: list[float]) -> float | None:
    if len(series) < 30:
        return None
    pref = [0.0]
    for x in series:
        pref.append(pref[-1] + x)
    roll = [(pref[i + 30] - pref[i]) / 30.0 for i in range(len(series) - 29)]
    return (sum(r ** 4 for r in roll) / len(roll)) ** 0.25


def best_mean(series: list[float], d: int) -> float | None:
    if len(series) < d or d <= 0:
        return None
    pref = [0.0]
    for x in series:
        pref.append(pref[-1] + x)
    return max(pref[i + d] - pref[i] for i in range(len(series) - d + 1)) / d


def _index_range(p: dict, start: float, end: float) -> tuple[int, int]:
    return bisect_left(p["t"], start), bisect_left(p["t"], end)


def _step_length(p: dict, w: list[float], lo: int, hi: int, sel: list[bool] | None) -> float | None:
    """Longitud de paso (m) = velocidad media / frecuencia de paso, sobre las muestras con ambas. La cadencia es la de
    Stryd y, en las muestras donde Stryd no la trae, la del reloj. 1 zancada/min = 2 pasos/min -> paso = v · 30 / cad."""
    s_v = s_c = 0.0
    for i in range(lo, hi):
        if sel is not None and not sel[i]:
            continue
        v = p["spd"][i]
        c = p["cad"][i] if p["cad"][i] is not None else p["cad_g"][i]
        if v is None or c is None:
            continue
        s_v += v * w[i]
        s_c += c * w[i]
    return s_v * 30.0 / s_c if s_c > 0 and s_v > 0 else None


def stats(p: dict[str, Any], lo: int = 0, hi: int | None = None, sel: list[bool] | None = None,
          w: list[float] | None = None) -> dict[str, Any]:
    """Medias ponderadas por tiempo de un tramo [lo, hi) de records, solo con el corredor en movimiento."""
    hi = len(p["t"]) if hi is None else hi
    w = w if w is not None else _weights(p["t"])
    # solo en movimiento: los segundos parados (semáforo, fin de vuelta) tienen potencia ~0 y GCT enorme y falsean las medias
    sel = [(sel is None or sel[i]) and (p["spd"][i] is None or p["spd"][i] >= MIN_MOVING_SPEED) for i in range(len(p["t"]))]
    pw, dur = _wmean(p, w, "power", lo, hi, sel)
    hr, _ = _wmean(p, w, "hr", lo, hi, sel)
    spd, _ = _wmean(p, w, "spd", lo, hi, sel)
    form, _ = _wmean(p, w, "form", lo, hi, sel, need=("power",))
    pw_f, _ = _wmean(p, w, "power", lo, hi, sel, need=("form",))
    pw_hr, _ = _wmean(p, w, "power", lo, hi, sel, need=("hr",))
    hr_pw, _ = _wmean(p, w, "hr", lo, hi, sel, need=("power",))
    lss, _ = _wmean(p, w, "lss", lo, hi, sel)
    air, _ = _wmean(p, w, "air", lo, hi, sel)
    ilr, _ = _wmean(p, w, "ilr", lo, hi, sel)
    temp, _ = _wmean(p, w, "temp", lo, hi, sel)
    hum, _ = _wmean(p, w, "hum", lo, hi, sel)
    gct, gct_src = _wmean_pref(p, w, "gct", "gct_g", lo, hi, sel)
    vo, vo_src = _wmean_pref(p, w, "vo", "vo_g", lo, hi, sel)
    step = _step_length(p, w, lo, hi, sel)
    return {
        "segundos_con_potencia": _r(dur, 0),
        "potencia_media_w": _r(pw),
        "fc_media": _r(hr),
        "ritmo_s_km": _r(1000.0 / spd, 0) if spd and spd > 0.3 else None,
        "pot_fc": _r(pw_hr / hr_pw, 2) if pw_hr is not None and hr_pw else None,
        "form_power_w": _r(form),
        "form_power_pct": _r(100.0 * form / pw_f) if form is not None and pw_f else None,
        "lss_kn_m": _r(lss, 2),
        "air_power_w": _r(air),
        "ilr_bw_s": _r(ilr),
        "ground_time_ms": _r(gct, 0), "ground_time_fuente": gct_src,
        "osc_vertical_cm": _r(vo, 1), "osc_vertical_fuente": vo_src,
        "longitud_paso_m": _r(step, 2),
        # ratio vertical = oscilación vertical / longitud de paso (cm / m = %), con la oscilación de Stryd (reloj de respaldo)
        "ratio_vertical_pct": _r(vo / step, 1) if vo is not None and step else None,
        "temp_stryd_c": _r(temp), "humedad_stryd_pct": _r(hum, 0),
    }


NO_STRYD = ("La actividad no trae datos de Stryd (potencia, Form Power, LSS…): el data field de Stryd no estaba "
            "activo o el pod no conectó. No se devuelven valores.")


def summary(p: dict[str, Any], cp_w: float | None = None) -> dict[str, Any]:
    if not p["has_stryd"]:
        return {"has_stryd": False, "aviso": NO_STRYD}
    t = p["t"]
    n_total = len(t)
    n_pw = sum(1 for x in p["power"] if x is not None)
    base = stats(p)
    series = series_1hz(t, p["power"])
    np_w = normalized_power(series)
    pw_max = max((x for x in p["power"] if x is not None), default=None)
    ses = p.get("session") or {}
    weight = ses.get("weight")
    out: dict[str, Any] = {
        "has_stryd": True,
        "cobertura_stryd_pct": _r(100.0 * n_pw / n_total) if n_total else None,
        **base,
        "potencia_normalizada_w": _r(np_w),
        "potencia_max_w": _r(pw_max, 0),
        "peso_kg_fit": weight,
        "w_kg": _r(base["potencia_media_w"] / weight, 2) if base["potencia_media_w"] is not None and weight else None,
        "cp_fit_w": ses.get("cp_fit"),
        "cp_fit_aviso": "CP guardado por Stryd en el FIT; sin membresía no se actualiza: no usarlo como umbral.",
    }
    if cp_w:
        out["cp_w"] = cp_w
        out["pct_cp_media"] = _r(100.0 * base["potencia_media_w"] / cp_w) if base["potencia_media_w"] is not None else None
        out["factor_intensidad"] = _r(np_w / cp_w, 2) if np_w is not None else None
    # desacople potencia/FC: eficiencia (W/ppm) de la 2ª mitad frente a la 1ª; negativo = pierdes eficiencia
    mid = n_total // 2
    w = _weights(t)
    e1 = _eff(p, w, 0, mid)
    e2 = _eff(p, w, mid, n_total)
    out["desacople_pot_fc_pct"] = _r(100.0 * (e2 / e1 - 1.0), 1) if e1 and e2 else None
    return out


def _eff(p: dict, w: list[float], lo: int, hi: int) -> float | None:
    pw, _ = _wmean(p, w, "power", lo, hi, need=("hr",))
    hr, _ = _wmean(p, w, "hr", lo, hi, need=("power",))
    return pw / hr if pw and hr else None


def laps(p: dict[str, Any], cp_w: float | None = None) -> dict[str, Any]:
    if not p["has_stryd"]:
        return {"has_stryd": False, "aviso": NO_STRYD, "laps": []}
    w = _weights(p["t"])
    rows = []
    for i, lap in enumerate(p["laps"], start=1):
        if lap["start"] is None or not lap["elapsed"]:
            continue
        lo, hi = _index_range(p, lap["start"], lap["start"] + lap["elapsed"])
        s = stats(p, lo, hi, w=w) if hi > lo else {}
        dist = lap["dist"]
        timer = lap["timer"] or lap["elapsed"]
        row = {
            "vuelta": i, "tipo": lap["intensity"],
            "km": _r(dist / 1000.0, 2) if dist is not None else None,
            "duracion_s": _r(timer, 0),
            "ritmo_s_km": _r(timer / (dist / 1000.0), 0) if dist and dist > 0 and timer else None,
            "potencia_lap_fit_w": lap["lap_power"],
            **s,
        }
        # Stryd escribe valores absurdos en vueltas muy cortas (p. ej. 4834 W en una de 4 s): se descartan
        # si se alejan más de un 50 % de la potencia recalculada desde los records.
        lp, calc = row["potencia_lap_fit_w"], row.get("potencia_media_w")
        if lp is not None and calc and abs(lp - calc) > 0.5 * calc:
            row["potencia_lap_fit_w"] = None
            row["potencia_lap_fit_descartada_w"] = lp
        if cp_w:
            # sobre la potencia recalculada (en movimiento), igual que en summary; no sobre la que guarda Stryd
            row["pct_cp_media"] = _r(100.0 * calc / cp_w) if calc is not None else None
        rows.append(row)
    out: dict[str, Any] = {"has_stryd": True}
    if cp_w:
        out["cp_w"] = cp_w
    out["laps"] = rows
    return out


def trend_row(p: dict[str, Any], pace_min: float | None, pace_max: float | None, min_s: float) -> dict[str, Any] | None:
    """Fila de tendencia. Con banda de ritmo (s/km) solo cuentan los records dentro de ella: comparación a ritmo igual."""
    if not p["has_stryd"]:
        return None
    sel = None
    if pace_min is not None or pace_max is not None:
        v_hi = 1000.0 / pace_min if pace_min else float("inf")   # ritmo mínimo (más rápido) = velocidad máxima
        v_lo = 1000.0 / pace_max if pace_max else 0.0
        sel = [(s is not None and v_lo <= s <= v_hi) for s in p["spd"]]
    s = stats(p, sel=sel)
    if not s["segundos_con_potencia"] or s["segundos_con_potencia"] < min_s:
        return None
    return s


def power_curve(p: dict[str, Any], durations: list[int] = CURVE_DURATIONS) -> dict[int, float]:
    if not p["has_stryd"]:
        return {}
    series = series_1hz(p["t"], p["power"])
    out = {}
    for d in durations:
        b = best_mean(series, d)
        if b is not None:
            out[d] = b
    return out


def estimate_cp(best: dict[int, float]) -> dict[str, Any]:
    """CP y W' por regresión trabajo-tiempo (W = CP·t + W') con las mejores marcas de 3-20 min.
    Solo vale si esas marcas fueron esfuerzos máximos; en un bloque sin carreras ni tests dará CP bajo."""
    pts = [(d, best[d] * d) for d in CP_DURATIONS if d in best]
    if len(pts) < 3:
        return {"cp_w": None, "motivo": "Hacen falta marcas de al menos 3 duraciones entre 3 y 20 min."}
    n = len(pts)
    sx = sum(x for x, _ in pts)
    sy = sum(y for _, y in pts)
    sxx = sum(x * x for x, _ in pts)
    sxy = sum(x * y for x, y in pts)
    den = n * sxx - sx * sx
    if den == 0:
        return {"cp_w": None, "motivo": "Regresión degenerada."}
    cp = (n * sxy - sx * sy) / den
    wp = (sy - cp * sx) / n
    ybar = sy / n
    ss_tot = sum((y - ybar) ** 2 for _, y in pts)
    ss_res = sum((y - (cp * x + wp)) ** 2 for x, y in pts)
    r2 = 1.0 - ss_res / ss_tot if ss_tot else 1.0
    if cp <= 0 or not 0 <= wp <= 60000:
        return {"cp_w": None, "motivo": f"Ajuste no plausible (CP={cp:.0f} W, W'={wp:.0f} J): no hubo esfuerzos máximos.",
                "duraciones_usadas_s": [d for d, _ in pts]}
    out = {"cp_w": _r(cp, 0), "w_prima_j": _r(wp, 0), "r2": _r(r2, 3), "duraciones_usadas_s": [d for d, _ in pts],
           "aviso": "Estimación a partir de tus mejores marcas del rango; solo fiable si hubo esfuerzos máximos a esas duraciones."}
    if wp < 10000:
        out["aviso_w_prima"] = ("W' bajo (< 10 kJ): suele pasar cuando las marcas de 5-20 min salen de un mismo esfuerzo largo "
                                "(una carrera) y no de máximos de cada duración. Lee el CP como la potencia sostenida de ese esfuerzo.")
    return out
