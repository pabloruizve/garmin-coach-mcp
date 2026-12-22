"""Tests de las herramientas de Stryd (stryd.py + get_stryd_* y get_power_curve en server.py). Sin red.

Los FIT se generan a mano en binario, con developer fields como los de Stryd, para validar de extremo a extremo
que fitparse resuelve los nombres de campo (Power, Form Power, Leg Spring Stiffness...).
"""
import importlib.util
import os
import struct
import sys

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
import stryd  # noqa: E402

os.environ.setdefault("GARMIN_EMAIL", "x@x")
os.environ.setdefault("GARMIN_PASSWORD", "x")
os.environ["GARMIN_LANGUAGE"] = "es"
SERVER = os.path.join(HERE, "..", "server.py")

FIT_EPOCH = 631065600
T0 = 1_800_000_000 - FIT_EPOCH  # instante de inicio (segundos FIT)

_CRC = [0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
        0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400]


def _crc16(data: bytes, crc: int = 0) -> int:
    for b in data:
        tmp = _CRC[crc & 0xF]
        crc = ((crc >> 4) & 0x0FFF) ^ tmp ^ _CRC[b & 0xF]
        tmp = _CRC[crc & 0xF]
        crc = ((crc >> 4) & 0x0FFF) ^ tmp ^ _CRC[(b >> 4) & 0xF]
    return crc


# tipos base FIT: (código, struct, tamaño)
U8, U16, U32, S8, F32, STR = (0x02, "B", 1), (0x84, "H", 2), (0x86, "I", 4), (0x01, "b", 1), (0x88, "f", 4), (0x07, None, 0)
ENUM = (0x00, "B", 1)


class Fit:
    """Constructor mínimo de FIT: definición + datos por mensaje global, con developer fields opcionales."""

    def __init__(self):
        self.body = b""
        self.local = 0

    def msg(self, gnum, fields, dev=(), values=()):
        """fields: [(num, tipo|(STR,n))]; dev: [(num, tipo)]; values: valores en el orden fields + dev."""
        lt = self.local
        self.local += 1
        d = struct.pack("<BBBHB", 0x40 | lt | (0x20 if dev else 0), 0, 0, gnum, len(fields))
        sizes = []
        for num, t in fields:
            code, fmt, size = (t[0][0], None, t[1]) if isinstance(t[0], tuple) else t
            sizes.append((fmt, size))
            d += struct.pack("<BBB", num, size, code)
        dsizes = []
        if dev:
            d += struct.pack("<B", len(dev))
            for num, t in dev:
                dsizes.append((t[1], t[2]))
                d += struct.pack("<BBB", num, t[2], 0)  # developer_data_index 0
        self.body += d
        self.data(lt, sizes + dsizes, values)
        return lt, sizes + dsizes

    def data(self, lt, sizes, values):
        out = struct.pack("<B", lt)
        for (fmt, size), v in zip(sizes, values):
            out += v.encode().ljust(size, b"\0")[:size] if fmt is None else struct.pack("<" + fmt, v)
        self.body += out

    def bytes(self):
        hdr = struct.pack("<BBHI4s", 14, 0x20, 2100, len(self.body), b".FIT")
        hdr += struct.pack("<H", _crc16(hdr))
        return hdr + self.body + struct.pack("<H", _crc16(hdr + self.body))


def make_fit(n=120, with_stryd=True, stryd_ground_vo=True, power_fn=None, hr=140, speed=3.0, lap_s=60, lap_intensity=0, stryd_cad=90):
    power_fn = power_fn or (lambda i: 250)
    f = Fit()
    f.msg(0, [(0, ENUM)], values=[4])  # file_id: activity
    if with_stryd:
        f.body += struct.pack("<BBBHB", 0x40 | f.local, 0, 0, 207, 2) + struct.pack("<BBB", 1, 16, 0x0D) + struct.pack("<BBB", 3, 1, 0x02)
        f.body += struct.pack("<B", f.local) + b"\x01" * 16 + b"\x00"
        f.local += 1

        def fdesc(num, base, name, units, nat_msg=None, nat_field=None):
            lt = f.local
            f.local += 1
            f.body += struct.pack("<BBBHB", 0x40 | lt, 0, 0, 206, 7)
            f.body += struct.pack("<BBB", 0, 1, 0x02) + struct.pack("<BBB", 1, 1, 0x02) + struct.pack("<BBB", 2, 1, 0x02)
            f.body += struct.pack("<BBB", 3, 32, 0x07) + struct.pack("<BBB", 8, 16, 0x07)
            f.body += struct.pack("<BBB", 14, 2, 0x84) + struct.pack("<BBB", 15, 1, 0x02)
            f.body += struct.pack("<B", lt) + struct.pack("<BBB", 0, num, base)
            f.body += name.encode().ljust(32, b"\0") + units.encode().ljust(16, b"\0")
            f.body += struct.pack("<HB", nat_msg if nat_msg is not None else 0xFFFF, nat_field if nat_field is not None else 0xFF)

        # base type ids: uint8=2, uint16=132, float32=136, sint8=1
        fdesc(0, 132, "Power", "Watts", 20, 7)
        fdesc(8, 132, "Form Power", "Watts")
        fdesc(9, 136, "Leg Spring Stiffness", "kN/m")
        fdesc(11, 2, "Air Power", "Watts")
        fdesc(24, 2, "Impact Loading Rate", "bw/sec")
        if stryd_cad:
            fdesc(2, 2, "Cadence", "RPM", 20, 4)
        fdesc(15, 2, "Stryd Humidity", "%")
        fdesc(16, 1, "Stryd Temperature", "c", 20, 13)
        if stryd_ground_vo:
            fdesc(3, 132, "Ground Time", "Milliseconds", 20, 41)
            fdesc(4, 136, "Vertical Oscillation", "Centimeters", 20, 39)
        fdesc(10, 132, "Lap Power", "Watts", 19, 7)
        fdesc(99, 132, "CP", "Watts", 18)
        fdesc(17, 2, "Weight", "kg", 18)

    rec_fields = [(253, U32), (3, U8), (73, U32), (41, U16), (39, U16), (4, U8)]
    dev = []
    if with_stryd:
        dev = [(0, U16), (8, U16), (9, F32), (11, U8), (24, U8), (15, U8), (16, S8)] + ([(2, U8)] if stryd_cad else [])
        if stryd_ground_vo:
            dev += [(3, U16), (4, F32)]
    lt, sizes = f.msg(20, rec_fields, dev, values=_rec_values(0, power_fn, hr, speed, with_stryd, stryd_ground_vo, stryd_cad))
    for i in range(1, n):
        f.data(lt, sizes, _rec_values(i, power_fn, hr, speed, with_stryd, stryd_ground_vo, stryd_cad))

    lap_dev = [(10, U16)] if with_stryd else []
    lap_fields = [(253, U32), (2, U32), (7, U32), (8, U32), (9, U32), (23, ENUM)]
    nl = n // lap_s
    for k in range(nl):
        vals = [T0 + (k + 1) * lap_s, T0 + k * lap_s, lap_s * 1000, lap_s * 1000, int(lap_s * (speed if not callable(speed) else 3.0) * 100), lap_intensity]
        if with_stryd:
            vals.append(250 + 10 * k)
        if k == 0:
            llt, lsizes = f.msg(19, lap_fields, lap_dev, values=vals)
        else:
            f.data(llt, lsizes, vals)

    ses_dev = [(99, U16), (17, U8)] if with_stryd else []
    ses_vals = [T0 + n, T0, n * 1000, 1, ] + ([300, 80] if with_stryd else [])
    f.msg(18, [(253, U32), (2, U32), (7, U32), (5, ENUM)], ses_dev, values=ses_vals[:4] + ses_vals[4:])
    return f.bytes()


def _rec_values(i, power_fn, hr, speed, with_stryd, ground_vo, stryd_cad):
    sp = speed(i) if callable(speed) else speed
    v = [T0 + i, hr, int(sp * 1000), 2570, 812, 88]  # reloj: stance 257,0 ms (escala 10); vo 81,2 mm (escala 10)
    if with_stryd:
        v += [power_fn(i), 74, 10.25, 5, 45, 45, 12] + ([stryd_cad] if stryd_cad else [])
        if ground_vo:
            v += [280, 5.625]
    return v


# ------------------------------------------------------------------ parser sobre FIT binario

def test_parse_fit_stryd_fields():
    p = stryd.parse_fit_bytes(make_fit())
    assert p["has_stryd"] is True
    assert p["power"][0] == 250 and p["form"][0] == 74 and p["lss"][0] == pytest.approx(10.25)
    assert p["air"][0] == 5 and p["ilr"][0] == 45 and p["hum"][0] == 45 and p["temp"][0] == 12
    assert p["gct"][0] == 280 and p["vo"][0] == pytest.approx(5.625)
    assert p["gct_g"][0] == pytest.approx(257.0) and p["vo_g"][0] == pytest.approx(8.12)
    assert p["session"]["cp_fit"] == 300 and p["session"]["weight"] == 80
    assert [l["lap_power"] for l in p["laps"]] == [250, 260]


def test_no_stryd_activity_returns_flag_not_zeros():
    p = stryd.parse_fit_bytes(make_fit(with_stryd=False))
    assert p["has_stryd"] is False
    s = stryd.summary(p)
    assert s["has_stryd"] is False and "Stryd" in s["aviso"] and "potencia_media_w" not in s
    assert stryd.laps(p) == {"has_stryd": False, "aviso": stryd.NO_STRYD, "laps": []}
    assert stryd.trend_row(p, None, None, 0) is None
    assert stryd.power_curve(p) == {}


def test_summary_values_and_sources():
    p = stryd.parse_fit_bytes(make_fit())
    s = stryd.summary(p, cp_w=300)
    assert s["potencia_media_w"] == 250 and s["potencia_normalizada_w"] == 250 and s["potencia_max_w"] == 250
    assert s["w_kg"] == pytest.approx(3.12, abs=0.01)
    assert s["form_power_w"] == 74 and s["form_power_pct"] == pytest.approx(29.6, abs=0.1)
    assert s["lss_kn_m"] == 10.25 and s["air_power_w"] == 5 and s["ilr_bw_s"] == 45
    # Ground Time y oscilación vertical: Stryd manda aunque el reloj tenga otro valor
    assert s["ground_time_ms"] == 280 and s["ground_time_fuente"] == "stryd"
    assert s["osc_vertical_cm"] == 5.6 and s["osc_vertical_fuente"] == "stryd"
    assert s["pct_cp_media"] == pytest.approx(83.3, abs=0.1) and s["factor_intensidad"] == pytest.approx(0.83, abs=0.01)
    assert s["cp_fit_w"] == 300 and "no usarlo" in s["cp_fit_aviso"]
    assert s["pot_fc"] == pytest.approx(1.79, abs=0.01)
    assert s["desacople_pot_fc_pct"] == 0.0
    assert "cp_w" not in stryd.summary(p)  # sin CP fijado por el usuario no se calcula intensidad


def test_ground_time_and_vo_fall_back_to_garmin():
    p = stryd.parse_fit_bytes(make_fit(stryd_ground_vo=False))
    assert p["has_stryd"] is True
    s = stryd.summary(p)
    assert s["ground_time_ms"] == 257 and s["ground_time_fuente"] == "garmin"
    assert s["osc_vertical_cm"] == 8.1 and s["osc_vertical_fuente"] == "garmin"


def test_mixed_source_is_flagged():
    p = stryd.parse_fit_bytes(make_fit())
    for i in range(0, 40):  # Stryd se cae en los primeros 40 s
        p["gct"][i] = None
    s = stryd.summary(p)
    assert s["ground_time_fuente"] == "mixta"


def test_decoupling_detects_fatigue():
    # misma potencia, la FC sube en la 2ª mitad -> eficiencia baja
    p = stryd.parse_fit_bytes(make_fit())
    p["hr"] = [140.0] * 60 + [154.0] * 60
    assert stryd.summary(p)["desacople_pot_fc_pct"] == pytest.approx(-9.1, abs=0.1)


def test_laps_split_by_time_and_use_fit_lap_power():
    p = stryd.parse_fit_bytes(make_fit(power_fn=lambda i: 240 if i < 60 else 260))
    rows = stryd.laps(p)["laps"]
    assert [r["vuelta"] for r in rows] == [1, 2]
    assert [r["potencia_media_w"] for r in rows] == [240, 260]
    assert [r["potencia_lap_fit_w"] for r in rows] == [250, 260]
    assert rows[0]["km"] == 0.18 and rows[0]["ritmo_s_km"] == 333 and rows[0]["fc_media"] == 140


def test_laps_pct_cp():
    p = stryd.parse_fit_bytes(make_fit(power_fn=lambda i: 240 if i < 60 else 260))
    out = stryd.laps(p, cp_w=300)
    # vuelta 1: Stryd guarda 250 W, pero el % sale de los 240 W recalculados
    assert out["cp_w"] == 300 and [r["pct_cp_media"] for r in out["laps"]] == [80.0, 86.7]
    p["power"][:60] = [None] * 60                          # vuelta sin potencia: null, no 0
    assert [r["pct_cp_media"] for r in stryd.laps(p, cp_w=300)["laps"]] == [None, 86.7]
    out = stryd.laps(p)
    assert "cp_w" not in out and all("pct_cp_media" not in r for r in out["laps"])


def test_step_length_and_vertical_ratio_use_stryd():
    # 3,0 m/s con cadencia Stryd de 90 zancadas/min (180 pasos/min): paso 1,00 m; oscilación Stryd 5,625 cm -> 5,6 %
    p = stryd.parse_fit_bytes(make_fit(stryd_cad=90))
    s = stryd.summary(p)
    assert s["longitud_paso_m"] == 1.0 and s["ratio_vertical_pct"] == 5.6
    assert s["osc_vertical_fuente"] == "stryd"
    row = stryd.laps(p)["laps"][0]
    assert row["longitud_paso_m"] == 1.0 and row["ratio_vertical_pct"] == 5.6


def test_step_length_falls_back_to_watch_cadence():
    # sin cadencia de Stryd se usa la del reloj (88 zancadas/min): 3,0 · 30 / 88 = 1,02 m
    p = stryd.parse_fit_bytes(make_fit(stryd_cad=0))
    assert p["cad"][0] is None and p["cad_g"][0] == 88
    s = stryd.summary(p)
    assert s["longitud_paso_m"] == 1.02 and s["ratio_vertical_pct"] == 5.5


def test_vertical_ratio_uses_watch_oscillation_when_stryd_has_none():
    p = stryd.parse_fit_bytes(make_fit(stryd_ground_vo=False, stryd_cad=90))
    s = stryd.summary(p)
    assert s["osc_vertical_fuente"] == "garmin" and s["ratio_vertical_pct"] == 8.1  # 8,12 cm / 1,00 m


def test_matches_stryd_app_numbers():
    # vuelta 6 de las series del 16-dic en la app de Stryd: 4:27/km, 189 pasos/min, OV 6,04 cm -> paso 1,18 m, ratio 5 %
    n = 60
    p = {k: [None] * n for k in stryd._SERIES}
    p["t"] = [float(i) for i in range(n)]
    p["spd"] = [1000 / 267.0] * n
    p["cad"] = [94.5] * n
    p["vo"] = [6.04] * n
    p["power"] = [320.0] * n
    s = stryd.stats(p)
    assert s["longitud_paso_m"] == 1.19 and round(s["ratio_vertical_pct"]) == 5


def test_old_cache_version_is_discarded(tmp_path):
    import gzip, json
    with gzip.open(tmp_path / "7.json.gz", "wt", encoding="utf-8") as fh:
        json.dump({"v": 1, "t": []}, fh)
    assert stryd.cache_load(tmp_path, 7) is None   # la v1 no tiene cadencias: se vuelve a descargar


def test_stopped_seconds_do_not_dilute_averages():
    # caso real (vuelta 14 del 16-dic): 6 s parados al final bajaban 308 W a 302 W y el ritmo de 4:37 a 4:44
    def speed(i):
        return 0.0 if i >= 114 else 3.6
    def power(i):
        return 5 if i >= 114 else 308
    p = stryd.parse_fit_bytes(make_fit(power_fn=power, speed=speed, lap_s=120))
    row = stryd.laps(p)["laps"][0]
    assert row["potencia_media_w"] == 308 and row["ritmo_s_km"] == 278
    assert row["segundos_con_potencia"] == 114
    s = stryd.summary(p)
    assert s["potencia_media_w"] == 308 and s["ground_time_ms"] == 280


def test_lap_intensity_names():
    for code, name in [(0, "active"), (1, "rest"), (2, "warmup"), (3, "cooldown"), (4, "recovery"), (5, "interval")]:
        p = stryd.parse_fit_bytes(make_fit(lap_intensity=code))
        assert p["laps"][0]["intensity"] == name


def test_absurd_fit_lap_power_is_discarded():
    p = stryd.parse_fit_bytes(make_fit())
    p["laps"][0]["lap_power"] = 4834.0                      # caso real: vuelta de 4 s con 4834 W
    rows = stryd.laps(p)["laps"]
    assert rows[0]["potencia_lap_fit_w"] is None and rows[0]["potencia_lap_fit_descartada_w"] == 4834.0
    assert rows[1]["potencia_lap_fit_w"] == 260 and "potencia_lap_fit_descartada_w" not in rows[1]


def test_trend_row_pace_band():
    # 1ª mitad a 5:00/km (3,333 m/s), 2ª a 6:00/km (2,778 m/s)
    def speeds(p):
        p["spd"] = [1000 / 300.0] * 60 + [1000 / 360.0] * 60
    p = stryd.parse_fit_bytes(make_fit(power_fn=lambda i: 280 if i < 60 else 220))
    speeds(p)
    fast = stryd.trend_row(p, 290, 310, 30)
    slow = stryd.trend_row(p, 350, 370, 30)
    assert fast["potencia_media_w"] == 280 and slow["potencia_media_w"] == 220
    assert stryd.trend_row(p, 400, 420, 30) is None          # nada dentro de la banda
    assert stryd.trend_row(p, 290, 310, 120) is None          # menos de min_s dentro de la banda


def test_normalized_power_penalises_variability():
    steady = [250.0] * 300
    var = [150.0, 350.0] * 150
    assert stryd.normalized_power(steady) == pytest.approx(250)
    assert stryd.normalized_power(var) < 260  # 30 s de media suaviza la alternancia 1 s
    blocks = ([150.0] * 60 + [350.0] * 60) * 3
    assert stryd.normalized_power(blocks) > 250.5
    assert stryd.normalized_power([250.0] * 20) is None


def test_gap_handling_in_1hz_series():
    t = [0, 1, 2, 5, 6, 100, 101]
    pw = [10, 10, 10, 40, 40, 90, 90]
    s = stryd.series_1hz(t, pw)
    assert s == [10, 10, 10, 10, 10, 40, 40, 90, 90]  # hueco de 3 s relleno; pausa de 94 s no se rellena


def test_best_mean_and_power_curve():
    p = stryd.parse_fit_bytes(make_fit(n=400, power_fn=lambda i: 400 if 100 <= i < 160 else 200, lap_s=200))
    c = stryd.power_curve(p, [5, 60, 300, 3600])
    assert c[5] == 400 and c[60] == 400 and c[300] == pytest.approx((400 * 60 + 200 * 240) / 300)
    assert 3600 not in c  # actividad más corta que la duración


def test_estimate_cp_recovers_known_model():
    cp, wp = 250.0, 20000.0
    best = {d: cp + wp / d for d in (180, 300, 600, 1200)}
    e = stryd.estimate_cp(best)
    assert e["cp_w"] == pytest.approx(250, abs=1) and e["w_prima_j"] == pytest.approx(20000, abs=50) and e["r2"] == 1.0
    assert "aviso_w_prima" not in e
    low = stryd.estimate_cp({d: 296.0 + 5800.0 / d for d in (180, 300, 600, 1200)})
    assert low["cp_w"] == pytest.approx(296, abs=1) and "aviso_w_prima" in low


def test_estimate_cp_rejects_implausible_and_short_input():
    assert stryd.estimate_cp({180: 300.0, 300: 290.0})["cp_w"] is None
    flat = {180: 200.0, 300: 200.0, 600: 200.0, 1200: 205.0}  # sin esfuerzos máximos: W' ~ 0 -> aceptable, pero CP no supera marcas
    e = stryd.estimate_cp(flat)
    assert e["cp_w"] is None or e["cp_w"] <= 205
    weird = {180: 100.0, 300: 300.0, 600: 100.0, 1200: 400.0}
    assert stryd.estimate_cp(weird)["cp_w"] is None or stryd.estimate_cp(weird)["w_prima_j"] >= 0


def test_disk_cache_roundtrip(tmp_path):
    p = stryd.parse_fit_bytes(make_fit())
    assert stryd.cache_load(tmp_path, 1) is None
    stryd.cache_store(tmp_path, 1, p)
    assert stryd.cache_load(tmp_path, 1) == p
    stryd.cache_store(tmp_path / "no" / "existe" / "aun", 2, p)  # crea directorios
    assert stryd.cache_load(tmp_path / "no" / "existe" / "aun", 2) == p
    (tmp_path / "3.json.gz").write_bytes(b"basura")
    assert stryd.cache_load(tmp_path, 3) is None


# ------------------------------------------------------------------ herramientas MCP

@pytest.fixture(scope="module")
def srv():
    spec = importlib.util.spec_from_file_location("server_stryd", SERVER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["server_stryd"] = mod
    spec.loader.exec_module(mod)
    return mod


def _fn(tool):
    return getattr(tool, "fn", tool)


class FakeApi:
    def __init__(self, fits):
        self.fits, self.downloads = fits, []

    def download_activity(self, activity_id, dl_fmt=None):
        self.downloads.append(activity_id)
        return self.fits[activity_id]


@pytest.fixture
def env(srv, tmp_path, monkeypatch):
    fits = {
        101: make_fit(power_fn=lambda i: 230, hr=135, speed=2.9),
        102: make_fit(with_stryd=False),
        103: make_fit(power_fn=lambda i: 260, hr=150, speed=3.2),
        104: make_fit(n=400, power_fn=lambda i: 400 if 100 <= i < 160 else 220, lap_s=200),
    }
    api = FakeApi(fits)
    monkeypatch.setattr(srv, "_get_api", lambda: api)
    monkeypatch.setattr(srv, "_STRYD_CACHE_DIR", tmp_path)
    srv._STRYD_MEM.clear()
    acts = [
        {"activityId": 101, "activityName": "Rodaje A", "startTimeLocal": "2026-12-01 08:00:00", "distance": 8000.0,
         "activityType": {"typeId": 1, "typeKey": "running"}},
        {"activityId": 102, "activityName": "Rodaje sin Stryd", "startTimeLocal": "2026-12-03 08:00:00", "distance": 8000.0,
         "activityType": {"typeId": 1, "typeKey": "running"}},
        {"activityId": 103, "activityName": "Rodaje B", "startTimeLocal": "2026-12-06 08:00:00", "distance": 9000.0,
         "activityType": {"typeId": 1, "typeKey": "running"}},
        {"activityId": 104, "activityName": "Series", "startTimeLocal": "2026-12-09 08:00:00", "distance": 12000.0,
         "activityType": {"typeId": 1, "typeKey": "running"}},
        {"activityId": 999, "activityName": "Bici", "startTimeLocal": "2026-12-04 08:00:00", "distance": 30000.0,
         "activityType": {"typeId": 2, "typeKey": "cycling"}},
    ]
    monkeypatch.setattr(srv, "_ca_list_activities", lambda s, e: acts)
    monkeypatch.delenv("STRYD_CP_W", raising=False)
    return api


def test_tool_summary_and_cache(srv, env, tmp_path):
    out = _fn(srv.get_stryd_summary)("101")
    assert out["has_stryd"] and out["potencia_media_w"] == 230 and out["activity_id"] == "101"
    assert out["ground_time_fuente"] == "stryd" and "cp_w" not in out
    _fn(srv.get_stryd_summary)("101")
    assert env.downloads == [101]                       # 2ª llamada: caché
    srv._STRYD_MEM.clear()
    _fn(srv.get_stryd_summary)("101")
    assert env.downloads == [101]                       # tras reinicio: caché en disco
    assert (tmp_path / "101.json.gz").exists()


def test_tool_summary_without_stryd(srv, env):
    out = _fn(srv.get_stryd_summary)("102")
    assert out["has_stryd"] is False and out["aviso"] and "potencia_media_w" not in out


def test_cp_from_env_and_param_override(srv, env, monkeypatch):
    monkeypatch.setenv("STRYD_CP_W", "280")
    assert _fn(srv.get_stryd_summary)("101")["cp_w"] == 280
    assert _fn(srv.get_stryd_summary)("101", cp_w=300)["cp_w"] == 300
    with pytest.raises(ValueError):
        _fn(srv.get_stryd_summary)("101", cp_w=-5)
    monkeypatch.setenv("STRYD_CP_W", "abc")
    assert "cp_w" not in _fn(srv.get_stryd_summary)("101")


def test_tool_laps(srv, env):
    out = _fn(srv.get_stryd_laps)("104")
    assert out["has_stryd"] and len(out["laps"]) == 2
    # vuelta 1 (0-200 s) contiene el bloque de 60 s a 400 W; vuelta 2 es todo a 220 W
    assert out["laps"][0]["potencia_media_w"] == pytest.approx((60 * 400 + 140 * 220) / 200, abs=0.1)
    assert out["laps"][1]["potencia_media_w"] == 220
    assert "cp_w" not in out and "pct_cp_media" not in out["laps"][1]
    assert _fn(srv.get_stryd_laps)("102")["has_stryd"] is False


def test_tool_laps_cp_from_env_and_param_override(srv, env, monkeypatch):
    monkeypatch.setenv("STRYD_CP_W", "275")
    out = _fn(srv.get_stryd_laps)("104")
    assert out["cp_w"] == 275 and out["laps"][1]["pct_cp_media"] == 80.0
    out = _fn(srv.get_stryd_laps)("104", cp_w=220)
    assert out["cp_w"] == 220 and out["laps"][1]["pct_cp_media"] == 100.0
    with pytest.raises(ValueError):
        _fn(srv.get_stryd_laps)("104", cp_w=0)


def test_tool_trends_skips_non_running_and_lists_missing_stryd(srv, env):
    out = _fn(srv.get_stryd_trends)("2026-12-01", "2026-12-13", min_segundos=60)
    assert [r["activity_id"] for r in out["carreras"]] == [101, 103, 104]
    assert out["sin_stryd"] == [{"activity_id": 102, "date": "2026-12-03", "name": "Rodaje sin Stryd"}]
    assert out["carreras"][0]["potencia_media_w"] == 230 and out["carreras"][0]["km"] == 8.0
    assert 999 not in env.downloads                      # la bici ni se descarga


def test_tool_trends_pace_band(srv, env):
    # 101 va a 2,9 m/s (5:45), 103 a 3,2 m/s (5:12), 104 a 3,0 m/s (5:33)
    out = _fn(srv.get_stryd_trends)("2026-12-01", "2026-12-13", ritmo_min_s_km=340, ritmo_max_s_km=360, min_segundos=60)
    assert [r["activity_id"] for r in out["carreras"]] == [101]
    assert {i["activity_id"] for i in out["sin_tiempo_suficiente_en_la_banda"]} == {103, 104}
    with pytest.raises(ValueError):
        _fn(srv.get_stryd_trends)("2026-12-01", "2026-12-13", ritmo_min_s_km=360, ritmo_max_s_km=330)


def test_tool_trends_default_min_seconds_drops_short_runs(srv, env):
    out = _fn(srv.get_stryd_trends)("2026-12-01", "2026-12-13")    # por defecto exige 300 s con potencia
    assert [r["activity_id"] for r in out["carreras"]] == [104]
    assert {i["activity_id"] for i in out["sin_tiempo_suficiente_en_la_banda"]} == {101, 103}


def test_tool_power_curve(srv, env, monkeypatch):
    out = _fn(srv.get_power_curve)("2026-12-01", "2026-12-13", cp_w=250)
    marks = {m["duracion_s"]: m for m in out["marcas"]}
    assert marks[60]["potencia_w"] == 400 and marks[60]["activity_id"] == 104 and marks[60]["pct_cp"] == 160.0
    assert marks[300]["activity_id"] == 104 and 1200 not in marks   # ninguna carrera de prueba dura 20 min
    assert out["sin_stryd"][0]["activity_id"] == 102
    assert out["cp_estimado"]["cp_w"] is None and out["cp_fijado_w"] == 250   # sin marcas de 3-20 min suficientes


def test_tool_power_curve_without_any_stryd(srv, env, monkeypatch):
    monkeypatch.setattr(srv, "_ca_list_activities", lambda s, e: [
        {"activityId": 102, "activityName": "x", "startTimeLocal": "2026-12-03 08:00:00",
         "activityType": {"typeId": 1, "typeKey": "running"}}])
    with pytest.raises(RuntimeError, match="Ninguna carrera"):
        _fn(srv.get_power_curve)("2026-12-01", "2026-12-13")


def test_paused_timer_gap_does_not_weigh_in_averages():
    # el reloj se para 6 s entre dos records: el record previo pesa 1 s, no 6 (caso de la vuelta 14 del 16-dic)
    assert stryd._weights([0.0, 1.0, 7.0, 8.0]) == [1.0, 1.0, 1.0, 1.0]
    assert stryd._weights([0.0, 1.0, 3.0, 4.0]) == [1.0, 2.0, 1.0, 1.0]   # un hueco corto (2 s) sí cuenta
    n = 20
    p = {k: [None] * n for k in stryd._SERIES}
    p["t"] = [float(i) for i in range(10)] + [float(i + 6) for i in range(10, n)]
    p["spd"] = [3.0] * n
    p["power"] = [100.0] * 10 + [300.0] * 10   # el último record antes de la pausa (100 W) no debe pesar 6 s
    s = stryd.stats(p)
    assert s["segundos_con_potencia"] == 20 and s["potencia_media_w"] == 200.0
