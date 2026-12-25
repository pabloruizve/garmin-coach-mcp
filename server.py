from __future__ import annotations

import base64
import functools
import json
import os
import threading
import time
from copy import deepcopy
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any

from fastmcp import FastMCP
from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response


APP_NAME = "Garmin Coach MCP"
CACHE_MINUTES = max(5, int(os.getenv("CACHE_MINUTES", "30")))
ACTIVITY_LIMIT = max(1, min(20, int(os.getenv("ACTIVITY_LIMIT", "8"))))
PORT = int(os.getenv("PORT", "8000"))
APP_TIMEZONE = ZoneInfo(os.getenv("GARMIN_TIMEZONE", "Europe/Madrid"))
RECOVERY_MAX_FRESH_MINUTES = max(15, int(os.getenv("RECOVERY_MAX_FRESH_MINUTES", "360")))
RECOVERY_CROSS_DAY_STALE_MINUTES = max(15, int(os.getenv("RECOVERY_CROSS_DAY_STALE_MINUTES", "180")))
GARMIN_LANGUAGE = os.getenv("GARMIN_LANGUAGE", "es").lower()

# Traducción de enums de la API de Garmin al español de Garmin Connect
_GARMIN_ES: dict[str, str] = {
    # HRV / VFC
    "BALANCED": "Equilibrado",
    "UNBALANCED": "Desequilibrado",
    "LOW": "Bajo",
    "POOR": "Deficiente",
    "NO_STATUS": "Sin estado",

    # Estado de entrenamiento (Training Status)
    "PRODUCTIVE": "Productivo",
    "MAINTAINING": "Manteniendo",
    "RECOVERY": "Recuperación",
    "OVERREACHING": "Sobreentrenamiento",
    "UNPRODUCTIVE": "No productivo",
    "DETRAINING": "Pérdida de forma",
    "PEAKING": "Pico de forma",
    "OVERLOAD": "Sobrecarga",

    # Predisposición para entrenar (Training Readiness)
    "EXCELLENT": "Óptima",
    "GOOD": "Alta",
    "FAIR": "Moderada",
    "BAD": "Baja",
    "VERY_BAD": "Muy baja",

    # Fases de sueño (la API puede devolver mayúsculas o minúsculas)
    "AWAKE": "Despierto",
    "LIGHT": "Ligero",
    "DEEP": "Profundo",
    "REM": "REM",
    "awake": "Despierto",
    "light": "Ligero",
    "deep": "Profundo",
    "rem": "REM",

    # Puntuación de sueño (Sleep Score)
    # GOOD → "Buena" (se comparte con Training Readiness, forma masculina es "Bueno")
    # FAIR → "Regular" (ya definido arriba)
    # POOR → "Deficiente" (ya definido arriba)
    # EXCELLENT → "Excelente" (ya definido arriba)

    # Efecto del entrenamiento (Training Effect)
    "IMPROVING": "Mejorando",
    "HIGHLY_AEROBIC": "Aeróbico intenso",
    "AEROBIC": "Aeróbico",
    "ANAEROBIC": "Anaeróbico",
    "VO2MAX": "Mejora VO2max",
    "ANAEROBIC_CAPACITY": "Capacidad anaeróbica",
    "AEROBIC_BASE": "Base aeróbica",

    # Zonas de intensidad
    "ZONE_1": "Calentamiento",
    "ZONE_2": "Suave",
    "ZONE_3": "Aeróbica",
    "ZONE_4": "Umbral",
    "ZONE_5": "Máximo",

    # Tipos de actividad
    "treadmill_running": "Carrera en cinta",
    "strength_training": "Fuerza",

    # Mensajes Body Battery / feedback UI
    "DAY_STRESSFUL_AND_INACTIVE": "Día estresante e inactivo",
    "SLEEP_TIME_PASSED_STRESSFUL_AND_INACTIVE": "Noche estresante + inactividad",

    # Insights de sueño
    "NEGATIVE_STRENUOUS_EXERCISE": "Ejercicio intenso previo",
    "HARD_EXERCISE_NEG_FAIR_OR_POOR_SLEEP": "Entrenamiento duro + mal sueño",

    # Estados genéricos de nivel / calidad
    "OPTIMAL": "Óptimo",
    "MODERATE": "Moderado",
    "HIGH": "Alto",
    "NORMAL": "Normal",
    "ABOVE_NORMAL": "Por encima de lo normal",
    "BELOW_NORMAL": "Por debajo de lo normal",

    # Tendencias (composición corporal, peso, VO2max…)
    "STABLE": "Estable",
    "INCREASING": "En aumento",
    "DECREASING": "En descenso",
    "IMPROVED": "Mejorado",
    "DECLINED": "Empeorado",
    "UNCHANGED": "Sin cambios",
    "INCREASED": "Aumentado",
    "DECREASED": "Disminuido",

    # Estado de retos / objetivos
    "ACTIVE": "Activo",
    "INACTIVE": "Inactivo",
    "COMPLETED": "Completado",
    "IN_PROGRESS": "En progreso",
    "PENDING": "Pendiente",
    "FAILED": "No completado",
    "AVAILABLE": "Disponible",

    # Sistema de unidades
    "METRIC": "Métrico",
    "STATUTE": "Imperial",
    "MARINE": "Náutico",

    # Perfil / género
    "MALE": "Masculino",
    "FEMALE": "Femenino",

    # SPO2
    "STANDARD": "Estándar",
    "CONTINUOUS": "Continuo",
    "SPOT_CHECK": "Medición puntual",
    "INTERRUPTED": "Interrumpido",
    "HIGH_ALTITUDE": "Altitud elevada",
    "ENABLED": "Activo",
    "DISABLED": "Desactivado",

    # Respiración
    "TACHYPNEA": "Taquipnea",
    "BRADYPNEA": "Bradipnea",

    # Tipos de actividad adicionales
    "running": "Correr",
    "cycling": "Ciclismo",
    "walking": "Caminar",
    "hiking": "Senderismo",
    "swimming": "Natación",
    "trail_running": "Trail running",
    "road_biking": "Ciclismo en carretera",
    "indoor_cycling": "Ciclismo indoor",
    "mountain_biking": "Ciclismo de montaña",
    "virtual_ride": "Ciclismo virtual",
    "open_water_swimming": "Natación en aguas abiertas",
    "pool_swimming": "Natación en piscina",
    "cardio": "Cardio",
    "elliptical": "Elíptica",
    "track_running": "Carrera en pista",
    "multi_sport": "Multideporte",
    "triathlon": "Triatlón",
    "yoga": "Yoga",
    "pilates": "Pilates",
    "tennis": "Tenis",
    "golf": "Golf",
    "rowing": "Remo",
    "cross_country_skiing": "Esquí de fondo",
    "skiing": "Esquí alpino",
    "snowboarding": "Snowboard",
    "basketball": "Baloncesto",
    "football": "Fútbol americano",
    "soccer": "Fútbol",
    "other": "Otro",

    # Workout — tipos de paso
    "WARMUP": "Calentamiento",
    "COOLDOWN": "Vuelta a la calma",
    "INTERVAL": "Intervalo",
    "RECOVERY": "Recuperación",
    "REST": "Descanso",
    "RECOVER": "Recuperación",
    "REPEAT": "Repetición",
    "REPEAT_STEP": "Bloque de repetición",
    "ACTIVE": "Activo",

    # Workout — tipos de objetivo (target)
    "NO_TARGET": "Sin objetivo",
    "OPEN": "Abierto",
    "LAP_BUTTON": "Botón vuelta",
    "HEART_RATE": "Frecuencia cardíaca",
    "POWER": "Potencia",
    "CADENCE": "Cadencia",
    "PACE": "Ritmo",
    "SPEED": "Velocidad",
    "GRADE": "Pendiente",
    "ITERATIONS": "Repeticiones",

    # Workout — tipos de duración
    "TIME": "Tiempo",
    "REPS": "Repeticiones",
    "FIXED_REST": "Descanso fijo",

    # Workout — deportes
    "RUNNING": "Correr",
    "CYCLING": "Ciclismo",
    "SWIMMING": "Natación",
    "FITNESS_EQUIPMENT": "Máquina de fitness",
    "STRENGTH_TRAINING": "Fuerza",
    "CARDIO_TRAINING": "Cardio",
    "WALK": "Caminar",

    # Workout — estado en calendario
    "SCHEDULED": "Planificado",
    "SKIPPED": "Omitido",
    "MISSED": "No realizado",

    # Calendario — tipo de elemento
    "workout": "Entrenamiento",
    "race": "Carrera",
    "note": "Nota",
    "garmincoach": "Garmin Coach",

    # Nutrición — comidas
    "BREAKFAST": "Desayuno",
    "LUNCH": "Almuerzo",
    "DINNER": "Cena",
    "SNACK": "Tentempié",
    "WATER": "Agua",
    "SUPPLEMENT": "Suplemento",
    "ANYTIME": "En cualquier momento",

    # Genéricos
    "UNKNOWN": "Desconocido",
    "NONE": "Sin datos",
    "NO_DATA": "Sin datos",
    "POSITIVE": "Positivo",
    "NEGATIVE": "Negativo",
    "NEUTRAL": "Neutral",
    "ASCENDING": "Ascendente",
    "DESCENDING": "Descendente",
    "WEEKLY": "Semanal",
    "DAILY": "Diario",
    "DISTANCE": "Distancia",
    "DURATION": "Duración",
    "CALORIES": "Calorías",
    "STEPS": "Pasos",
}


def _translate_garmin(obj: Any) -> Any:
    """Traduce recursivamente los enums de Garmin al español de Garmin Connect."""
    if not GARMIN_LANGUAGE.startswith("es"):
        return obj
    if isinstance(obj, dict):
        return {k: _translate_garmin(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_translate_garmin(i) for i in obj]
    if isinstance(obj, str) and obj in _GARMIN_ES:
        return _GARMIN_ES[obj]
    return obj

RAILWAY_VOLUME_ROOT = Path(os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "/data"))
VOLUME_ROOT = RAILWAY_VOLUME_ROOT  # backward compatibility for legacy references
LOCAL_GARMINCONNECT_DIR = Path.home() / ".garminconnect"
LOCAL_DEBUG_TOKEN_DIR = Path.cwd() / ".debug-data" / "garmin"

def _resolve_token_dir() -> Path:
    explicit = os.getenv("GARMIN_TOKEN_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser()

    if LOCAL_GARMINCONNECT_DIR.exists():
        return LOCAL_GARMINCONNECT_DIR

    if RAILWAY_VOLUME_ROOT.exists() and os.access(RAILWAY_VOLUME_ROOT, os.W_OK):
        return RAILWAY_VOLUME_ROOT / "garmin"

    return LOCAL_DEBUG_TOKEN_DIR

TOKEN_DIR = _resolve_token_dir()
TOKEN_FILE = TOKEN_DIR / "garmin_tokens.json"

GARMIN_TOKENS_JSON = os.getenv("GARMIN_TOKENS_JSON", "").strip()
RESET_GARMIN_TOKENS = os.getenv("RESET_GARMIN_TOKENS", "0").lower() in {"1", "true", "yes"}

# Re-login web flow (mobile-friendly wizard at /login)
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "").strip()
RAILWAY_API_TOKEN = os.getenv("RAILWAY_API_TOKEN", "").strip()
RAILWAY_PROJECT_ID = os.getenv("RAILWAY_PROJECT_ID", "").strip()
RAILWAY_ENVIRONMENT_ID = os.getenv("RAILWAY_ENVIRONMENT_ID", "").strip()
RAILWAY_SERVICE_ID = os.getenv("RAILWAY_SERVICE_ID", "").strip()
LOGIN_SESSION_TTL_SECONDS = 600
LOGIN_MFA_TIMEOUT_SECONDS = 300
# Auth cookie lifetime. Refreshed on each visit (sliding), so in practice you stay
# logged in as long as you keep opening the panel within this window.
AUTH_COOKIE_MAX_AGE_SECONDS = 31536000  # 365 days

# Track the last time the /mcp endpoint was hit, used by the dashboard to tell
# the user whether an IA has actually connected to this server.
_LAST_MCP_HIT_LOCK = threading.Lock()
_LAST_MCP_HIT: float | None = None
_LAST_MCP_CLIENT: str = ""

_LOGIN_SESSIONS: dict[str, dict[str, Any]] = {}
_LOGIN_SESSIONS_LOCK = threading.Lock()

CACHE_LOCK = threading.Lock()
FETCH_LOCK = threading.Lock()

CACHE: dict[str, Any] = {
    "status": "starting",
    "last_refresh": None,
    "last_error": None,
    "snapshot": None,
}

mcp = FastMCP(
    APP_NAME,
    instructions=(
        
(
        "Herramientas para leer métricas reales de Garmin Connect. "
        "Responde siempre en español y prioriza términos canónicos alineados con Garmin Connect en español. "
        "Usa 'Predisposición para entrenar', 'VFC', 'Puntuación de sueño', 'Carga aguda' y 'Estrés'. "
        "NUNCA uses los acrónimos en inglés 'HRV', 'RHR' ni los términos 'Training Readiness', 'Training Effect' o 'Stamina': usa siempre 'VFC', 'FC en reposo', 'Predisposición para entrenar', 'Efecto de entrenamiento' y 'Energía disponible' respectivamente. "
        "Mantén 'Body Battery' como nombre propio de Garmin; si ayuda, puedes aclarar entre paréntesis 'energía corporal'. "
        "Traduce estados como FAIR->Aceptable, MODERATE->Moderada, BALANCED->Equilibrado, OPTIMAL->Óptimo y LOW->Bajo/Baja según contexto. "
        "Para tiempo de recuperación, usa siempre primero training_readiness_recovery_answer_for_llm o, si no existe, training_readiness_recovery_safe_text. "
        "No extrapoles manualmente. No conviertas descripciones cualitativas como 'Poca necesidad' en '0 minutos' salvo que exista un contador explícito de recuperación. "
        "Cuando el usuario pregunte por la hora de sincronización o de cuándo son los datos, prioriza ultima_sincronizacion_conector_local, snapshot_obtenido_local y datos_hasta_local.  Para Body Battery, usa el nombre 'Body Battery', no 'Batería corporal'. Para Predisposición para entrenar, usa estados en femenino: Muy baja, Baja, Moderada, Alta u Óptima según corresponda. Para sueño, prioriza sueno_texto_seguro, puntuacion_de_sueno y duracion_de_sueno_texto. No menciones REM, fases del sueño ni despertares salvo que existan campos canónicos explícitos para ello. "
        "Si el usuario pide máxima exactitud, usa get_raw_sources o get_cached_snapshot y responde basándote en raw_sources sin inventar campos. "
        "Si una métrica no existe, di que Garmin no la devolvió."
    )
),
)

# Aplica _translate_garmin a la salida de todos los tools automáticamente
if GARMIN_LANGUAGE.startswith("es"):
    _orig_mcp_tool = mcp.tool

    # Tools cuya salida es estructural (tipos de mensaje FIT, itemType, claves de deporte):
    # traducir sus VALORES rompe filtros como type == "workout". Se devuelven tal cual.
    _NO_TRANSLATE_TOOLS = {"get_calendar_range", "get_workout_compact", "get_activity_fit_messages"}

    def _translating_tool(fn):
        if getattr(fn, "__name__", "") in _NO_TRANSLATE_TOOLS:
            return _orig_mcp_tool(fn)

        @functools.wraps(fn)
        def _wrapped(*args, **kwargs):
            return _translate_garmin(fn(*args, **kwargs))
        return _orig_mcp_tool(_wrapped)

    mcp.tool = _translating_tool


def _now_iso() -> str:
    return datetime.utcnow().isoformat() + "Z"


def _now_local() -> datetime:
    return datetime.now(APP_TIMEZONE)


def _today_local() -> date:
    return _now_local().date()


def _isoish_to_local(value: Any) -> Any:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        normalized = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=APP_TIMEZONE)
        else:
            dt = dt.astimezone(APP_TIMEZONE)
        return dt.isoformat()
    except Exception:
        return value


def _format_duration_hm(seconds: Any) -> str | None:
    try:
        total = int(round(float(seconds)))
    except Exception:
        return None
    if total < 0:
        return None
    hours = total // 3600
    minutes = (total % 3600) // 60
    return f"{hours}h {minutes:02d}m"

def _short_local_dt_text(value: Any) -> str | None:
    dt = _parse_garmin_datetime(value) if value is not None else None
    if dt is None:
        return None
    return dt.strftime("%d/%m/%Y %H:%M")



def _normalize_readiness_status_es(value: Any) -> str | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None

    mapping = {
        "very low": "Muy baja",
        "low": "Baja",
        "moderate": "Moderada",
        "high": "Alta",
        "optimal": "Óptima",
        "muy bajo": "Muy baja",
        "muy baja": "Muy baja",
        "bajo": "Baja",
        "baja": "Baja",
        "moderado": "Moderada",
        "moderada": "Moderada",
        "alto": "Alta",
        "alta": "Alta",
        "óptimo": "Óptima",
        "optimo": "Óptima",
        "óptima": "Óptima",
        "optima": "Óptima",
    }
    return mapping.get(raw.casefold(), raw)


def _build_sleep_safe_text(score: Any, duration_text: Any) -> str | None:
    if score is None and not duration_text:
        return None
    if score is not None and duration_text:
        return f"{score} puntos y {duration_text}"
    if score is not None:
        return f"{score} puntos"
    return str(duration_text)


def _json_loads_maybe_base64(raw: str) -> dict[str, Any]:
    raw = raw.strip()
    if not raw:
        raise RuntimeError("GARMIN_TOKENS_JSON está vacío")

    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise RuntimeError("GARMIN_TOKENS_JSON no contiene un objeto JSON válido")
        return parsed
    except json.JSONDecodeError:
        pass

    try:
        decoded = base64.b64decode(raw).decode("utf-8")
        parsed = json.loads(decoded)
        if not isinstance(parsed, dict):
            raise RuntimeError("El base64 no contiene un objeto JSON válido")
        return parsed
    except Exception as exc:
        raise RuntimeError(
            "GARMIN_TOKENS_JSON no es JSON válido ni base64 de JSON válido"
        ) from exc


def _seed_token_file_if_needed() -> None:
    TOKEN_DIR.mkdir(parents=True, exist_ok=True)

    if RESET_GARMIN_TOKENS and GARMIN_TOKENS_JSON:
        parsed = _json_loads_maybe_base64(GARMIN_TOKENS_JSON)
        TOKEN_FILE.write_text(json.dumps(parsed), encoding="utf-8")
        return

    if TOKEN_FILE.exists():
        return

    if not GARMIN_TOKENS_JSON:
        raise RuntimeError(
            "No existe token persistido y falta GARMIN_TOKENS_JSON en variables de entorno"
        )

    parsed = _json_loads_maybe_base64(GARMIN_TOKENS_JSON)
    TOKEN_FILE.write_text(json.dumps(parsed), encoding="utf-8")


# ---------------------------------------------------------------------------
# Re-login web wizard helpers (mobile-friendly /login flow)
# ---------------------------------------------------------------------------

import html as _html
import secrets as _secrets
import tempfile as _tempfile
import urllib.request as _urllib_request
import urllib.error as _urllib_error


def _is_first_run() -> bool:
    """True when there are no Garmin tokens persisted anywhere yet."""
    return not GARMIN_TOKENS_JSON and not TOKEN_FILE.exists()


def _admin_token_file() -> Path:
    return TOKEN_DIR / "admin_token"


def _current_admin_token() -> str:
    """Live admin password.

    Prefers the on-disk file (which the wizard can update WITHOUT a server
    restart, so password changes take effect instantly), and falls back to the
    ADMIN_TOKEN env var (used to survive container restarts on free tier).
    """
    try:
        f = _admin_token_file()
        if f.exists():
            v = f.read_text(encoding="utf-8").strip()
            if v:
                return v
    except Exception:
        pass
    return ADMIN_TOKEN


def _write_admin_token_file(value: str) -> None:
    f = _admin_token_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(value, encoding="utf-8")


def _login_admin_ok(request: "Request") -> bool:
    """Open until a password is set; protected once a password exists.

    Model: while the user hasn't chosen a password, the setup and login pages are
    open to whoever has the URL — the initial, unprotected state, and the
    dashboard nudges the user to lock it down. Once a password is set, every
    sensitive page requires it (via ?token= or cookie).
    """
    admin = _current_admin_token()
    if not admin:
        return True
    cookie = request.cookies.get("admin_token", "")
    qp = request.query_params.get("token", "")
    if cookie and _secrets.compare_digest(cookie, admin):
        return True
    if qp and _secrets.compare_digest(qp, admin):
        return True
    return False


def _login_active_token(request: "Request") -> str:
    """Return the admin token if the request presented it (for cookie setting)."""
    admin = _current_admin_token()
    qp = request.query_params.get("token", "")
    if admin and qp and _secrets.compare_digest(qp, admin):
        return admin
    return ""


def _login_cleanup_expired_sessions() -> None:
    now = time.time()
    with _LOGIN_SESSIONS_LOCK:
        stale = [
            sid
            for sid, s in _LOGIN_SESSIONS.items()
            if now - s.get("created_at", now) > LOGIN_SESSION_TTL_SECONDS
        ]
        for sid in stale:
            _LOGIN_SESSIONS.pop(sid, None)


def _login_get_session(session_id: str) -> dict[str, Any] | None:
    with _LOGIN_SESSIONS_LOCK:
        return _LOGIN_SESSIONS.get(session_id)


def _login_set_session(session_id: str, data: dict[str, Any]) -> None:
    with _LOGIN_SESSIONS_LOCK:
        _LOGIN_SESSIONS[session_id] = data


def _login_drop_session(session_id: str) -> None:
    with _LOGIN_SESSIONS_LOCK:
        _LOGIN_SESSIONS.pop(session_id, None)


def _login_worker(session_id: str, email: str, password: str) -> None:
    """Background thread: drives the Garmin login flow, blocks on MFA when prompted."""
    session = _login_get_session(session_id)
    if not session:
        return

    mfa_event: threading.Event = session["mfa_event"]
    mfa_holder: dict[str, Any] = session["mfa_holder"]

    def prompt_mfa() -> str:
        session["status"] = "awaiting_mfa"
        ok = mfa_event.wait(timeout=LOGIN_MFA_TIMEOUT_SECONDS)
        if not ok:
            session["status"] = "error"
            session["error"] = "Tiempo agotado esperando el código MFA."
            raise RuntimeError("MFA timeout")
        return (mfa_holder.get("code") or "").strip()

    try:
        session["status"] = "starting"
        with _tempfile.TemporaryDirectory() as tmpdir:
            client = Garmin(email=email, password=password, prompt_mfa=prompt_mfa)
            client.login(tmpdir)
            token_path = Path(tmpdir) / "garmin_tokens.json"
            if not token_path.exists():
                raise RuntimeError("Login completado pero no se generó garmin_tokens.json")
            tokens_text = token_path.read_text(encoding="utf-8")
        # Validate JSON before persisting
        try:
            json.loads(tokens_text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Tokens generados no son JSON válido: {exc}") from exc

        session["tokens"] = tokens_text
        persist_report = _persist_new_tokens(tokens_text)
        session["persist_report"] = persist_report
        session["status"] = "success"
    except Exception as exc:  # noqa: BLE001 — surface any failure to the UI
        if session.get("status") != "error":
            session["status"] = "error"
            session["error"] = str(exc) or exc.__class__.__name__


def _persist_new_tokens(tokens_text: str) -> dict[str, Any]:
    """Write tokens to disk + push to Railway env var. Returns a report dict for the UI."""
    report: dict[str, Any] = {
        "disk": {"ok": False, "path": str(TOKEN_FILE), "error": None},
        "railway": {"ok": False, "configured": False, "error": None},
        "tokens_b64": base64.b64encode(tokens_text.encode("utf-8")).decode("ascii"),
    }

    # 1. Write to TOKEN_FILE so the running process picks up the new tokens immediately.
    try:
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        # Re-serialize compactly so what we write matches what the seed function expects.
        compact = json.dumps(json.loads(tokens_text))
        TOKEN_FILE.write_text(compact, encoding="utf-8")
        report["disk"]["ok"] = True
    except Exception as exc:  # noqa: BLE001
        report["disk"]["error"] = str(exc)

    # 2. Update the GARMIN_TOKENS_JSON env var in Railway so it survives restarts.
    if RAILWAY_API_TOKEN and RAILWAY_PROJECT_ID and RAILWAY_ENVIRONMENT_ID and RAILWAY_SERVICE_ID:
        report["railway"]["configured"] = True
        try:
            _update_railway_variable("GARMIN_TOKENS_JSON", tokens_text)
            report["railway"]["ok"] = True
        except Exception as exc:  # noqa: BLE001
            report["railway"]["error"] = str(exc)

    return report


def _railway_graphql_call(token: str, payload: dict, *, project_header: bool) -> tuple[int, str]:
    """One GraphQL call to Railway. Returns (http_status, raw_body).

    Railway's API sits behind Cloudflare, which blocks plain Python clients with
    'error code: 1010' (bot TLS fingerprint). We use curl_cffi impersonating
    Chrome — the same trick garminconnect uses against Garmin's Cloudflare — so
    the request is allowed through.
    """
    headers = {"Content-Type": "application/json"}
    if project_header:
        headers["Project-Access-Token"] = token
    else:
        headers["Authorization"] = f"Bearer {token}"

    body = json.dumps(payload).encode("utf-8")
    url = "https://backboard.railway.app/graphql/v2"

    try:
        from curl_cffi import requests as _cffi_requests
    except ImportError:
        _cffi_requests = None

    if _cffi_requests is not None:
        try:
            resp = _cffi_requests.post(
                url, data=body, headers=headers, impersonate="chrome", timeout=20
            )
            return resp.status_code, resp.text
        except Exception as exc:  # noqa: BLE001 — fall through to urllib as a last resort
            last = exc
    # Fallback (likely Cloudflare-blocked, but better than nothing if curl_cffi missing)
    req = _urllib_request.Request(url, data=body, headers=headers, method="POST")
    try:
        with _urllib_request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read().decode("utf-8")
    except _urllib_error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return exc.code, detail
    except _urllib_error.URLError as exc:
        raise RuntimeError(f"Railway API inalcanzable: {exc.reason}") from exc


def _update_railway_variable_with_token(token: str, name: str, value: str) -> None:
    """Upsert a service variable in Railway via the public GraphQL API.

    Tries account-token auth (Authorization: Bearer) first and falls back to
    project-token auth (Project-Access-Token) so it works whichever token type
    the user pasted. Uses the explicitly-passed token rather than the global, so
    the setup wizard can run before RAILWAY_API_TOKEN is stored as an env var.
    """
    if not (RAILWAY_PROJECT_ID and RAILWAY_ENVIRONMENT_ID and RAILWAY_SERVICE_ID):
        raise RuntimeError(
            "Faltan los IDs de Railway (PROJECT/ENVIRONMENT/SERVICE). "
            "Railway los inyecta solo; si no están, este servicio no corre en Railway."
        )
    # Reject tokens that aren't header-safe (e.g. user pasted '→' or stray text).
    try:
        token.encode("latin-1")
    except UnicodeEncodeError as exc:
        raise RuntimeError(
            "El token tiene caracteres no válidos (¿copiaste texto de más, como flechas '→'?). "
            "Crea el token de nuevo y pega SOLO el token."
        ) from exc
    mutation = (
        "mutation VariableUpsert($input: VariableUpsertInput!) {\n"
        "  variableUpsert(input: $input)\n"
        "}"
    )
    payload = {
        "query": mutation,
        "variables": {
            "input": {
                "projectId": RAILWAY_PROJECT_ID,
                "environmentId": RAILWAY_ENVIRONMENT_ID,
                "serviceId": RAILWAY_SERVICE_ID,
                "name": name,
                "value": value,
            }
        },
    }

    last_problem = ""
    for project_header in (False, True):
        status, raw = _railway_graphql_call(token, payload, project_header=project_header)
        if status in (401, 403):
            last_problem = f"HTTP {status}: {raw[:200]}"
            continue  # try the other auth style
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            last_problem = f"HTTP {status}: respuesta no-JSON: {raw[:200]}"
            continue

        # Railway sometimes returns the mutation result AND a secondary 'errors'
        # entry at the same time (the upsert actually happened). So if the
        # mutation field came back with a value, treat it as a real success.
        data_field = data.get("data") if isinstance(data, dict) else None
        if isinstance(data_field, dict) and data_field.get("variableUpsert") is not None:
            return

        errors = data.get("errors") if isinstance(data, dict) else None
        if errors:
            msg = "; ".join(str(e.get("message", e)) for e in errors) if isinstance(errors, list) else str(errors)
            low = msg.lower()
            if "not authorized" in low or "unauthorized" in low or "forbidden" in low:
                last_problem = f"sin permisos: {msg}"
                continue  # token valid but maybe wrong scope; try other style
            raise RuntimeError(f"Railway API: {msg}")
        return  # success (no errors)

    # The upsert response was confusing (Railway sometimes errors even when the
    # write lands). Before giving up, read the variable back and check directly.
    if _railway_variable_equals(token, name, value):
        return

    raise RuntimeError(
        "El Railway API token no funcionó. "
        f"Respuesta de Railway: {last_problem or 'desconocida'}"
    )


def _railway_variable_equals(token: str, name: str, expected: str) -> bool:
    """Read the service variables back and check whether `name` already equals `expected`."""
    query = (
        "query Vars($p: String!, $e: String!, $s: String!) {\n"
        "  variables(projectId: $p, environmentId: $e, serviceId: $s)\n"
        "}"
    )
    payload = {
        "query": query,
        "variables": {"p": RAILWAY_PROJECT_ID, "e": RAILWAY_ENVIRONMENT_ID, "s": RAILWAY_SERVICE_ID},
    }
    for project_header in (False, True):
        try:
            status, raw = _railway_graphql_call(token, payload, project_header=project_header)
        except Exception:
            continue
        if status != 200:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        data_field = data.get("data") if isinstance(data, dict) else None
        vars_map = data_field.get("variables") if isinstance(data_field, dict) else None
        if isinstance(vars_map, dict) and vars_map.get(name) == expected:
            return True
    return False


def _update_railway_variable(name: str, value: str) -> None:
    """Upsert a variable using the globally-configured RAILWAY_API_TOKEN."""
    _update_railway_variable_with_token(RAILWAY_API_TOKEN, name, value)


def _login_render_page(
    title: str,
    step: int | None,
    body_html: str,
    *,
    auto_refresh_seconds: int | None = None,
    extra_head: str = "",
) -> str:
    """Wrap body in the shared mobile-first wizard chrome."""
    progress_html = ""
    if step is not None:
        dots = []
        for i in (1, 2, 3):
            cls = "dot dot-active" if i == step else ("dot dot-done" if i < step else "dot")
            dots.append(f'<span class="{cls}"></span>')
        progress_html = f'<div class="progress">{"".join(dots)}</div>'
    refresh_meta = (
        f'<meta http-equiv="refresh" content="{auto_refresh_seconds}">'
        if auto_refresh_seconds is not None
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="dark">
<link rel="icon" href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22><rect width=%22100%22 height=%22100%22 rx=%2220%22 fill=%22%230b0c0f%22/><rect x=%228%22 y=%2210%22 width=%2284%22 height=%2280%22 rx=%2210%22 fill=%22none%22 stroke=%22%231a1a22%22 stroke-width=%221.5%22/><rect x=%2216%22 y=%2222%22 width=%2256%22 height=%223%22 rx=%221.5%22 fill=%22%232a2a32%22/><rect x=%2216%22 y=%2230%22 width=%2240%22 height=%222.5%22 rx=%221.25%22 fill=%22%232a2a32%22/><rect x=%2216%22 y=%2240%22 width=%2264%22 height=%223%22 rx=%221.5%22 fill=%22%231f2128%22/><rect x=%2216%22 y=%2240%22 width=%2242%22 height=%223%22 rx=%221.5%22 fill=%22%23ff6b35%22/><rect x=%2216%22 y=%2248%22 width=%2264%22 height=%223%22 rx=%221.5%22 fill=%22%231f2128%22/><rect x=%2216%22 y=%2248%22 width=%2250%22 height=%223%22 rx=%221.5%22 fill=%22%2330d158%22/><rect x=%2216%22 y=%2256%22 width=%2264%22 height=%223%22 rx=%221.5%22 fill=%22%231f2128%22/><rect x=%2216%22 y=%2256%22 width=%2228%22 height=%223%22 rx=%221.5%22 fill=%22%230a84ff%22/><rect x=%2216%22 y=%2264%22 width=%2264%22 height=%223%22 rx=%221.5%22 fill=%22%231f2128%22/><rect x=%2216%22 y=%2264%22 width=%2236%22 height=%223%22 rx=%221.5%22 fill=%22%23c4a0ff%22/><rect x=%2216%22 y=%2272%22 width=%2264%22 height=%223%22 rx=%221.5%22 fill=%22%231f2128%22/><rect x=%2216%22 y=%2272%22 width=%2232%22 height=%223%22 rx=%221.5%22 fill=%22%23ff6b35%22/><path d=%22M76,40 Q62,33 60,22 Q58,11 65,8 Q72,4 76,11 Q80,4 87,8 Q94,11 92,22 Q90,33 76,40 Z%22 fill=%22none%22 stroke=%22%23ff3b30%22 stroke-width=%224%22 stroke-linejoin=%22round%22/><polyline points=%2262,22 67,22 69,18 71,29 72,22 74,26 76,22 78,22 80,18 81,29 83,22 85,26 87,22 90,22%22 fill=%22none%22 stroke=%22%23fff%22 stroke-width=%223.2%22 stroke-linecap=%22round%22 stroke-linejoin=%22round%22/></svg>">
{refresh_meta}
{extra_head}
<title>{_html.escape(title)}</title>
<style>
:root{{color-scheme:dark}}
*{{box-sizing:border-box}}
html,body{{margin:0;padding:0}}
body{{
  font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;
  background:#0d0d12;color:#f2f2f7;-webkit-font-smoothing:antialiased;
  line-height:1.5;min-height:100vh;font-size:16px;
}}
.wrap{{width:100%;max-width:640px;margin:0 auto;padding:28px 18px 72px}}
.card{{background:transparent;padding:0}}
h1{{margin:0 0 6px;font-size:26px;font-weight:700;letter-spacing:-.02em;color:#fff}}
h2{{margin:24px 0 10px;font-size:18px;font-weight:600;color:#fff}}
p{{margin:0 0 14px}}
.muted{{color:#9a9aa2;font-size:14px}}
.small{{font-size:12px}}
label{{display:block;font-size:14px;font-weight:600;margin:18px 0 6px;color:#e5e5ea}}
input{{
  width:100%;padding:15px 14px;font-size:17px;border:1px solid #3a3a44;border-radius:12px;
  background:#1c1c22;color:#fff;-webkit-appearance:none;appearance:none;
}}
input::placeholder{{color:#7a7a82}}
input:focus{{outline:none;border-color:#0a84ff;box-shadow:0 0 0 3px rgba(10,132,255,.25)}}
button{{
  width:100%;padding:15px;font-size:17px;font-weight:600;background:#0a84ff;color:#fff;border:0;border-radius:12px;
  margin-top:20px;cursor:pointer;-webkit-tap-highlight-color:transparent;
}}
button:active{{background:#0066cc}}
button.secondary{{background:#26262e;color:#0a84ff}}
button.secondary:active{{background:#33333d}}
.pw-wrap{{position:relative}}
.pw-wrap input{{padding-right:52px}}
.pw-toggle{{position:absolute;right:5px;top:5px;bottom:5px;width:42px;margin:0;padding:0;
  background:transparent;border:0;color:#9a9aa2;font-size:20px;line-height:1;cursor:pointer;
  display:flex;align-items:center;justify-content:center}}
.pw-toggle:active{{background:transparent}}
ol,ul{{padding-left:20px;line-height:1.7}}
li{{margin:5px 0}}
code{{background:rgba(255,255,255,.1);padding:2px 6px;border-radius:5px;font-size:.9em;word-break:break-word}}
.progress{{display:flex;justify-content:center;gap:8px;margin-bottom:24px}}
.dot{{width:8px;height:8px;border-radius:50%;background:#3a3a44;transition:all .2s}}
.dot-active{{background:#0a84ff;transform:scale(1.4)}}
.dot-done{{background:#30d158}}
.error{{background:rgba(255,69,58,.15);color:#ff6961;padding:12px 14px;border-radius:10px;margin:12px 0;font-size:14px;border:1px solid rgba(255,69,58,.3)}}
.success{{background:rgba(48,209,88,.15);color:#4cd964;padding:12px 14px;border-radius:10px;margin:12px 0;font-size:14px;border:1px solid rgba(48,209,88,.3)}}
.spinner{{width:36px;height:36px;border:3px solid #2a2a32;border-top-color:#0a84ff;border-radius:50%;
  animation:spin 1s linear infinite;margin:28px auto}}
@keyframes spin{{to{{transform:rotate(360deg)}}}}
pre{{background:#1c1c22;color:#f2f2f7;padding:14px;border-radius:10px;font-size:12px;
  overflow-x:auto;word-break:break-all;white-space:pre-wrap;border:1px solid #2a2a32}}
details{{margin:10px 0}}
summary{{cursor:pointer}}
a{{color:#0a84ff;text-decoration:none}}
a:active{{opacity:.7}}
</style>
</head>
<body>
<div class="wrap">
  <div class="card">
    {progress_html}
    {body_html}
  </div>
</div>
</body>
</html>"""


def _password_input_html(
    input_id: str,
    name: str,
    *,
    placeholder: str = "",
    autocomplete: str = "current-password",
    minlength: int | None = None,
    autofocus: bool = False,
) -> str:
    """A password field hidden by default with an eye toggle to show/hide it."""
    attrs = (
        f'id="{input_id}" name="{name}" type="password" autocomplete="{autocomplete}" '
        'autocapitalize="off" autocorrect="off" spellcheck="false" required'
    )
    if minlength:
        attrs += f' minlength="{minlength}"'
    if autofocus:
        attrs += ' autofocus'
    if placeholder:
        attrs += f' placeholder="{_html.escape(placeholder)}"'
    toggle_js = (
        "var i=this.previousElementSibling;"
        "if(i.type==='password'){i.type='text';this.textContent='🙈';}"
        "else{i.type='password';this.textContent='👁';}"
    )
    return (
        '<div class="pw-wrap">'
        f'<input {attrs}>'
        f'<button type="button" class="pw-toggle" aria-label="Mostrar u ocultar contraseña" '
        f'onclick="{toggle_js}">👁</button>'
        '</div>'
    )


class _GarminActivityDownloadFormat:
    ORIGINAL = 1
    TCX = 2
    GPX = 3
    KML = 4
    CSV = 5


def _get_api() -> Garmin:
    _seed_token_file_if_needed()
    api = Garmin()
    api.login(str(TOKEN_DIR))
    return api


def _optional_call_first(api: Garmin, methods: tuple[str, ...], *args: Any) -> tuple[Any, str | None]:
    last_error = None
    attempted = False

    for name in methods:
        fn = getattr(api, name, None)
        if callable(fn):
            attempted = True
            try:
                return fn(*args), None
            except Exception as exc:
                last_error = f"{name}: {exc}"

    if not attempted:
        return None, None

    return None, last_error


def _optional_call_variants(
    api: Garmin,
    variants: list[tuple[tuple[str, ...], tuple[Any, ...]]],
) -> tuple[Any, str | None]:
    last_error = None
    attempted = False

    for methods, args in variants:
        for name in methods:
            fn = getattr(api, name, None)
            if callable(fn):
                attempted = True
                try:
                    return fn(*args), None
                except Exception as exc:
                    last_error = f"{name}{args}: {exc}"

    if not attempted:
        return None, None

    return None, last_error


def _parse_date(target_date: str | None) -> str:
    if not target_date:
        return _today_local().isoformat()
    return date.fromisoformat(target_date).isoformat()


def _resting_hr(heart_data: Any) -> Any:
    if not isinstance(heart_data, dict):
        return None

    if heart_data.get("restingHeartRate") is not None:
        return heart_data.get("restingHeartRate")

    try:
        return heart_data["allMetrics"]["metricsMap"]["WELLNESS_RESTING_HEART_RATE"][0]["value"]
    except Exception:
        return None


def _sleep_metrics(sleep_data: Any) -> dict[str, Any]:
    if not isinstance(sleep_data, dict):
        return {}

    daily = sleep_data.get("dailySleepDTO") or {}

    def sec_to_h(sec: Any) -> Any:
        try:
            return round(float(sec) / 3600, 2)
        except Exception:
            return None

    def sec_to_min(sec: Any) -> Any:
        try:
            return int(float(sec) / 60)
        except Exception:
            return None

    score = None
    try:
        score = daily["sleepScores"]["overall"]["value"]
    except Exception:
        score = None

    return {
        "sleep_hours": sec_to_h(daily.get("sleepTimeSeconds")),
        "sleep_score": score,
        "sleep_rem_min": sec_to_min(daily.get("remSleepSeconds")),
        "sleep_deep_min": sec_to_min(daily.get("deepSleepSeconds")),
        "sleep_light_min": sec_to_min(daily.get("lightSleepSeconds")),
        "sleep_awake_min": sec_to_min(daily.get("awakeSleepSeconds")),
    }


def _body_battery_metrics(bb_data: Any) -> dict[str, Any]:
    blocks = []
    if isinstance(bb_data, dict):
        blocks = [bb_data]
    elif isinstance(bb_data, list):
        blocks = [x for x in bb_data if isinstance(x, dict)]

    levels: list[float] = []
    charged = None
    drained = None
    last_timestamp_local = None
    feedback_level = None
    feedback_short = None
    feedback_long = None
    series = []

    for block in blocks:
        if charged is None and isinstance(block.get("charged"), (int, float)):
            charged = block.get("charged")

        if drained is None and isinstance(block.get("drained"), (int, float)):
            drained = block.get("drained")

        if last_timestamp_local is None and block.get("endTimestampLocal") is not None:
            last_timestamp_local = block.get("endTimestampLocal")

        feedback = block.get("bodyBatteryDynamicFeedbackEvent") or {}
        if feedback_level is None and feedback.get("bodyBatteryLevel") is not None:
            feedback_level = feedback.get("bodyBatteryLevel")
        if feedback_short is None and feedback.get("feedbackShortType") is not None:
            feedback_short = feedback.get("feedbackShortType")
        if feedback_long is None and feedback.get("feedbackLongType") is not None:
            feedback_long = feedback.get("feedbackLongType")

        values_array = block.get("bodyBatteryValuesArray")
        if isinstance(values_array, list):
            for item in values_array:
                if (
                    isinstance(item, list)
                    and len(item) >= 2
                    and isinstance(item[1], (int, float))
                    and 0 <= item[1] <= 100
                ):
                    levels.append(float(item[1]))
                    series.append({"timestamp_ms": item[0], "level": item[1]})
        elif isinstance(block.get("value"), (int, float)) and 0 <= block["value"] <= 100:
            levels.append(float(block["value"]))

    if not levels:
        return {
            "body_battery_current": None,
            "body_battery_max": None,
            "body_battery_min": None,
            "body_battery_charged": charged,
            "body_battery_drained": drained,
            "body_battery_last_timestamp_local": last_timestamp_local,
            "body_battery_feedback_level": feedback_level,
            "body_battery_feedback_short": feedback_short,
            "body_battery_feedback_long": feedback_long,
            "body_battery_series": series,
            "body_battery_raw": bb_data,
        }

    return {
        "body_battery_current": round(levels[-1]),
        "body_battery_max": round(max(levels)),
        "body_battery_min": round(min(levels)),
        "body_battery_charged": charged,
        "body_battery_drained": drained,
        "body_battery_last_timestamp_local": last_timestamp_local,
        "body_battery_feedback_level": feedback_level,
        "body_battery_feedback_short": feedback_short,
        "body_battery_feedback_long": feedback_long,
        "body_battery_series": series,
        "body_battery_raw": bb_data,
    }


def _stress_metrics(stress_data: Any) -> dict[str, Any]:
    if not isinstance(stress_data, dict):
        return {}

    def to_min(v: Any) -> Any:
        try:
            return int(float(v) / 60)
        except Exception:
            return None

    return {
        "stress_avg": stress_data.get("avgStressLevel"),
        "stress_max": stress_data.get("maxStressLevel"),
        "stress_duration_min": to_min(stress_data.get("stressDuration")),
        "rest_duration_min": to_min(stress_data.get("restStressDuration")),
    }


def _pick_first_present(container: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if not isinstance(container, dict):
            return None
        value = container.get(key)
        if value is not None:
            return value
    return None


def _hrv_metrics(hrv_data: Any) -> dict[str, Any]:
    if not isinstance(hrv_data, dict):
        return {}

    summary = hrv_data.get("hrvSummary") or {}
    if not isinstance(summary, dict):
        summary = {}

    return {
        "hrv_last_night": _pick_first_present(summary, ("lastNight", "lastNightAvg", "lastNightAverage")),
        "hrv_weekly_avg": _pick_first_present(summary, ("weeklyAvg", "sevenDayAvg", "baselineAvg")),
        "hrv_status": _pick_first_present(summary, ("hrvStatus", "status")),
        "hrv_baseline_low": _pick_first_present(summary, ("baselineBalancedLow", "balancedLow")),
        "hrv_baseline_high": _pick_first_present(summary, ("baselineBalancedHigh", "balancedHigh")),
    }


def _select_training_readiness_entry(training_readiness: Any) -> dict[str, Any] | None:
    if isinstance(training_readiness, dict):
        return training_readiness

    if isinstance(training_readiness, list):
        candidates = [e for e in training_readiness if isinstance(e, dict)]
        if not candidates:
            return None

        valid_sleep = [e for e in candidates if e.get("validSleep") is True]
        pool = valid_sleep or candidates

        def sort_key(entry: dict[str, Any]) -> tuple[int, str]:
            ts = entry.get("timestampLocal") or entry.get("timestamp") or ""
            return (1 if entry.get("inputContext") == "UPDATE_REALTIME_VARIABLES" else 0, str(ts))

        return sorted(pool, key=sort_key, reverse=True)[0]

    return None


TRAINING_READINESS_STATUS_ES = {
    "PRIMED": "Óptimo",
    "READY": "Listo",
    "GOOD": "Bueno",
    "MODERATE": "Moderada",
    "LOW": "Bajo",
    "POOR": "Muy bajo",
    "RECOVERY": "Recuperación",
    "REST": "Descanso",
    "WORKING_HARD": "Cargando fuerte",
    "BALANCE_YOUR_TRAINING_LOAD": "Equilibra tu carga de entrenamiento",
    "OVERREACHING": "Sobrecarga",
    "STRAINED": "Tensionado",
    "UNKNOWN": "Sin mensaje",
    "GOOD_RECOVERY": "Buena recuperación",
    "MOD_RT_LOW_SS_MOD_SLEEP_HISTORY_NEG": "Moderada — sueño reciente bajo",
    "HIGH_RT": "Alta disposición",
    "LOW_RT": "Baja disposición",
    "POOR_SLEEP": "Sueño insuficiente",
    "HIGH_STRESS_HISTORY": "Estrés acumulado alto",
}


def _translate_training_readiness_status(value: Any) -> Any:
    if value is None:
        return None
    key = str(value).strip().upper().replace(" ", "_")
    return TRAINING_READINESS_STATUS_ES.get(key, str(value).replace("_", " ").title())


def _training_readiness_metrics(training_readiness: Any) -> dict[str, Any]:
    entry = _select_training_readiness_entry(training_readiness)
    if not isinstance(entry, dict):
        return {}

    score = _pick_first_present(entry, (
        "score",
        "readinessScore",
        "trainingReadinessScore",
        "value",
    ))
    status = _pick_first_present(entry, (
        "level",
        "status",
        "readinessStatus",
        "shortFeedback",
        "feedbackShortType",
    ))
    message = _pick_first_present(entry, (
        "feedbackShort",
        "description",
        "message",
        "shortMessage",
        "fullMessage",
        "feedbackLong",
        "feedbackLongType",
    ))
    recovery_time = _pick_first_present(entry, (
        "recoveryTime",
        "recoveryHours",
    ))

    return {
        "training_readiness_score": score,
        "training_readiness_status": status,
        "training_readiness_status_es": _translate_training_readiness_status(status),
        "training_readiness_message": message,
        "training_readiness_message_es": _translate_training_readiness_status(message),
        "training_readiness_recovery_time": recovery_time,
        "training_readiness_input_context": entry.get("inputContext"),
        "training_readiness_selected_entry": entry,
    }


def _extract_vo2(max_metrics: Any, training_status: Any) -> Any:
    if isinstance(max_metrics, list) and max_metrics:
        try:
            value = max_metrics[0]["generic"]["vo2MaxPreciseValue"]
            if value is not None:
                return value
        except Exception:
            pass

    if isinstance(training_status, dict):
        try:
            generic = training_status["mostRecentVO2Max"]["generic"]
            value = generic.get("vo2MaxPreciseValue")
            if value is None:
                value = generic.get("vo2MaxValue")
            return value
        except Exception:
            return None

    return None


def _normalize_activity(activity: dict[str, Any]) -> dict[str, Any]:
    activity_type = activity.get("activityType") or activity.get("activityTypeDTO") or {}
    summary = activity.get("summaryDTO") or {}
    type_key = activity_type.get("typeKey")

    duration_seconds = activity.get("duration")
    if duration_seconds is None:
        duration_seconds = summary.get("duration")

    distance_m = activity.get("distance")
    if distance_m is None:
        distance_m = summary.get("distance")

    return {
        "activity_id": activity.get("activityId"),
        "name": activity.get("activityName"),
        "type": type_key,
        "activity_family": _activity_family(type_key),
        "start_time_local": activity.get("startTimeLocal") or summary.get("startTimeLocal"),
        "duration_min": round((duration_seconds or 0) / 60, 1),
        "distance_km": round((distance_m or 0) / 1000, 2),
        "avg_hr": activity.get("averageHR") or summary.get("averageHR"),
        "max_hr": activity.get("maxHR") or summary.get("maxHR"),
        "calories": activity.get("calories") or summary.get("calories"),
        "training_load": activity.get("trainingLoad") or activity.get("activityTrainingLoad") or summary.get("activityTrainingLoad"),
        "elevation_gain_m": activity.get("elevationGain") or summary.get("elevationGain"),
        "training_effect": summary.get("trainingEffect"),
        "anaerobic_training_effect": summary.get("anaerobicTrainingEffect"),
        "average_power": activity.get("averagePower") or summary.get("averagePower"),
        "normalized_power": summary.get("normalizedPower"),
        "average_run_cadence": activity.get("averageRunCadence") or summary.get("averageRunCadence"),
        "steps": activity.get("steps") or summary.get("steps"),
    }


def _extract_primary_device_info(training_status: Any, devices_raw: Any) -> dict[str, Any]:
    device_id = None
    device_name = None
    image_url = None

    if isinstance(training_status, dict):
        try:
            latest = training_status["mostRecentTrainingStatus"]["latestTrainingStatusData"]
            if isinstance(latest, dict) and latest:
                key = next(iter(latest.keys()))
                device_id = int(key)
        except Exception:
            pass

        if device_id is None:
            try:
                balance = training_status["mostRecentTrainingLoadBalance"]["metricsTrainingLoadBalanceDTOMap"]
                if isinstance(balance, dict) and balance:
                    key = next(iter(balance.keys()))
                    device_id = int(key)
            except Exception:
                pass

        for path in [
            ("mostRecentTrainingStatus", "recordedDevices"),
            ("mostRecentTrainingLoadBalance", "recordedDevices"),
        ]:
            try:
                devices = training_status[path[0]][path[1]]
                if isinstance(devices, list):
                    for dev in devices:
                        if not isinstance(dev, dict):
                            continue
                        dev_id = dev.get("deviceId")
                        if device_id is None and dev_id is not None:
                            device_id = dev_id
                        if device_id is not None and dev_id == device_id:
                            device_name = dev.get("deviceName")
                            image_url = dev.get("imageURL")
                            break
                    if device_name:
                        break
            except Exception:
                pass

    if device_id is None and isinstance(devices_raw, list):
        for dev in devices_raw:
            if not isinstance(dev, dict):
                continue
            for key in ("deviceId", "id", "unitId"):
                if dev.get(key) is not None:
                    device_id = dev.get(key)
                    break
            if device_id is not None:
                device_name = dev.get("deviceName") or dev.get("displayName") or dev.get("modelName")
                image_url = dev.get("imageURL")
                break

    return {
        "primary_device_id": device_id,
        "primary_device_name": device_name,
        "primary_device_image_url": image_url,
    }


def _collect_extra_raw(
    api: Garmin,
    target_date: str,
    training_status: Any,
) -> tuple[dict[str, Any], dict[str, str], dict[str, Any]]:
    raw: dict[str, Any] = {}
    errors: dict[str, str] = {}

    extra_specs: dict[str, list[tuple[tuple[str, ...], tuple[Any, ...]]]] = {
        "spo2_raw": [
            (("get_spo2_data", "get_pulse_ox_data"), (target_date,)),
        ],
        "respiration_raw": [
            (("get_respiration_data",), (target_date,)),
        ],
        "floors_raw": [
            (("get_floors_data",), (target_date,)),
        ],
        "intensity_minutes_raw": [
            (("get_intensity_minutes_data", "get_intensity_minutes"), (target_date,)),
        ],
        "hydration_raw": [
            (("get_hydration_data",), (target_date,)),
            (("get_hydration_log",), tuple()),
        ],
        "body_composition_raw": [
            (("get_body_composition",), (target_date,)),
            (("get_weight_data",), (target_date,)),
        ],
        "user_profile_raw": [
            (("get_user_profile",), tuple()),
        ],
        "user_settings_raw": [
            (("get_user_settings",), tuple()),
        ],
        "devices_raw": [
            (("get_devices",), tuple()),
        ],
        "activities_for_date_raw": [
            (("get_activities_fordate", "get_activities_by_date"), (target_date,)),
        ],
        "solar_raw": [
            (("get_solar_data",), (target_date,)),
        ],
        "blood_pressure_raw": [
            (("get_blood_pressure_data",), (target_date,)),
        ],
        "resting_metabolic_rate_raw": [
            (("get_resting_metabolic_rate",), (target_date,)),
        ],
        "race_predictions_raw": [
            (("get_race_predictions",), tuple()),
        ],
        "fitness_age_raw": [
            (("get_fitnessage_data", "get_fitness_age"), (target_date,)),
        ],
        "personal_records_raw": [
            (("get_personal_records",), tuple()),
        ],
    }

    for key, variants in extra_specs.items():
        data, err = _optional_call_variants(api, variants)
        if data is not None:
            raw[key] = data
        elif err:
            errors[key] = err

    device_info = _extract_primary_device_info(training_status, raw.get("devices_raw"))
    primary_device_id = device_info.get("primary_device_id")

    if primary_device_id is not None:
        device_settings, device_settings_err = _optional_call_variants(
            api,
            [
                (("get_device_settings",), (primary_device_id,)),
            ],
        )
        if device_settings is not None:
            raw["device_settings_raw"] = device_settings
        elif device_settings_err:
            errors["device_settings_raw"] = device_settings_err

    return raw, errors, device_info


def _collect_day_snapshot(target_date: str, include_recent_activities: bool = False) -> dict[str, Any]:
    target_date = _parse_date(target_date)
    sleep_reference_day = target_date

    with FETCH_LOCK:
        api = _get_api()

        summary, summary_err = _optional_call_first(api, ("get_user_summary", "get_stats"), target_date)
        heart, heart_err = _optional_call_first(api, ("get_heart_rates", "get_rhr_day"), target_date)
        sleep, sleep_err = _optional_call_first(api, ("get_sleep_data",), sleep_reference_day)
        stress, stress_err = _optional_call_first(api, ("get_stress_data",), target_date)
        body_battery, bb_err = _optional_call_first(api, ("get_body_battery",), target_date)
        hrv, hrv_err = _optional_call_first(api, ("get_hrv_data",), target_date)
        max_metrics, vo2_err = _optional_call_first(api, ("get_max_metrics",), target_date)
        training_readiness, tr_err = _optional_call_first(api, ("get_training_readiness",), target_date)
        training_status, ts_err = _optional_call_first(api, ("get_training_status",), target_date)

        activities = []
        activities_raw = []
        activities_err = None
        if include_recent_activities:
            recent, activities_err = _optional_call_first(api, ("get_activities",), 0, ACTIVITY_LIMIT)
            if isinstance(recent, list):
                activities_raw = recent[:ACTIVITY_LIMIT]
                activities = [_normalize_activity(a) for a in recent[:ACTIVITY_LIMIT] if isinstance(a, dict)]

        extra_raw, extra_errors, device_info = _collect_extra_raw(api, target_date, training_status)

    metrics: dict[str, Any] = {
        "steps": (summary or {}).get("totalSteps"),
        "distance_km": round(((summary or {}).get("totalDistanceMeters") or 0) / 1000, 2),
        "active_kcal": (summary or {}).get("activeKilocalories"),
        "total_kcal": (summary or {}).get("totalKilocalories"),
        "resting_hr": _resting_hr(heart),
        "vo2max": _extract_vo2(max_metrics, training_status),
        "primary_device_id": device_info.get("primary_device_id"),
        "primary_device_name": device_info.get("primary_device_name"),
        "primary_device_image_url": device_info.get("primary_device_image_url"),
    }

    metrics.update(_sleep_metrics(sleep))
    metrics.update(_stress_metrics(stress))
    metrics.update(_body_battery_metrics(body_battery))
    metrics.update(_hrv_metrics(hrv))
    metrics.update(_training_readiness_metrics(training_readiness))

    if training_readiness is not None:
        metrics["training_readiness_raw"] = training_readiness
    if training_status is not None:
        metrics["training_status_raw"] = training_status

    raw_sources = {
        "summary_raw": summary,
        "heart_raw": heart,
        "sleep_raw": sleep,
        "stress_raw": stress,
        "body_battery_raw": body_battery,
        "hrv_raw": hrv,
        "max_metrics_raw": max_metrics,
        "training_readiness_raw": training_readiness,
        "training_status_raw": training_status,
        "recent_activities_raw": activities_raw,
        "primary_device_info_raw": device_info,
    }
    raw_sources.update(extra_raw)

    errors = {
        "summary": summary_err,
        "heart": heart_err,
        "sleep": sleep_err,
        "stress": stress_err,
        "body_battery": bb_err,
        "hrv": hrv_err,
        "vo2max": vo2_err,
        "training_readiness": tr_err,
        "training_status": ts_err,
        "activities": activities_err,
    }
    errors.update(extra_errors)
    errors = {k: v for k, v in errors.items() if v}

    # Si device_settings_raw ya vino bien, no mostramos error.
    if raw_sources.get("device_settings_raw") is not None:
        errors.pop("device_settings_raw", None)

    # Si el único problema era el método antiguo sin device_id, lo ocultamos
    # porque ahora la vía correcta es get_primary_device_info.
    if "device_settings_raw" in errors:
        msg = str(errors.get("device_settings_raw") or "")
        if "device_id" in msg or "missing 1 required positional argument" in msg:
            errors.pop("device_settings_raw", None)

    return {
        "date": target_date,
        "fetched_at": _now_iso(),
        "metrics": metrics,
        "recent_activities": activities,
        "raw_sources": raw_sources,
        "source_errors": errors,
    }


def _refresh_cache_sync() -> dict[str, Any]:
    try:
        snapshot = _collect_day_snapshot(_today_local().isoformat(), include_recent_activities=True)
        with CACHE_LOCK:
            CACHE["status"] = "ok"
            CACHE["last_refresh"] = _now_iso()
            CACHE["last_error"] = None
            CACHE["snapshot"] = snapshot
        return deepcopy(CACHE)
    except GarminConnectTooManyRequestsError as exc:
        with CACHE_LOCK:
            CACHE["status"] = "error"
            CACHE["last_error"] = f"429 Garmin rate limit: {exc}"
        return deepcopy(CACHE)
    except GarminConnectAuthenticationError as exc:
        with CACHE_LOCK:
            CACHE["status"] = "error"
            CACHE["last_error"] = f"Auth Garmin: {exc}"
        return deepcopy(CACHE)
    except GarminConnectConnectionError as exc:
        with CACHE_LOCK:
            CACHE["status"] = "error"
            CACHE["last_error"] = f"Conexión Garmin: {exc}"
        return deepcopy(CACHE)
    except Exception as exc:
        with CACHE_LOCK:
            CACHE["status"] = "error"
            CACHE["last_error"] = f"Error inesperado: {exc}"
        return deepcopy(CACHE)


def _background_refresh_loop() -> None:
    while True:
        _refresh_cache_sync()
        time.sleep(CACHE_MINUTES * 60)


def _dashboard_status() -> dict[str, Any]:
    """Return the state of each setup check displayed on the home dashboard."""
    now = time.time()

    # 1. Server is alive — always True if this function is being called.
    server_ok = True

    # 2. Garmin connected: tokens exist on disk or in env var, and last refresh worked.
    # Try real-time check via Railway API first.
    live_tokens = _railway_check_variable("GARMIN_TOKENS_JSON")
    if live_tokens is None:
        live_tokens = os.getenv("GARMIN_TOKENS_JSON", "").strip()
    has_tokens = TOKEN_FILE.exists() or bool(live_tokens)
    garmin_email = os.getenv("GARMIN_EMAIL", "").strip() or None
    with CACHE_LOCK:
        cache_status = CACHE.get("status")
        last_refresh = CACHE.get("last_refresh")
        last_error = CACHE.get("last_error")
    garmin_ok = bool(has_tokens)

    # 3. Persistence: Railway API config available (auto-sync on token change).
    persistence_ok = bool(
        RAILWAY_API_TOKEN and RAILWAY_PROJECT_ID and RAILWAY_ENVIRONMENT_ID and RAILWAY_SERVICE_ID
    )

    # 4. Admin lock: a user-defined password protects /login after setup.
    admin_lock_ok = bool(_current_admin_token())

    # 5. MCP client connected: any /mcp hit recently.
    with _LAST_MCP_HIT_LOCK:
        last_mcp = _LAST_MCP_HIT
    claude_seen_minutes = None
    claude_ok = False
    mcp_client = _LAST_MCP_CLIENT
    if last_mcp:
        delta_min = (now - last_mcp) / 60
        claude_seen_minutes = int(delta_min)
        claude_ok = delta_min < 15

    return {
        "server_ok": server_ok,
        "garmin_ok": garmin_ok,
        "garmin_has_tokens": has_tokens,
        "garmin_email": garmin_email,
        "garmin_last_refresh": last_refresh,
        "garmin_last_error": last_error,
        "garmin_cache_status": cache_status,
        "persistence_ok": persistence_ok,
        "admin_lock_ok": admin_lock_ok,
        "claude_ok": claude_ok,
        "claude_seen_minutes": claude_seen_minutes,
        "mcp_client": mcp_client,
    }


def _public_base_url(request: "Request") -> str:
    """Build the externally-visible base URL, honoring Railway's proxy headers.

    Railway terminates TLS and forwards requests internally as plain http, so
    request.url.scheme is 'http'. We must trust X-Forwarded-Proto / -Host to
    reconstruct the real https URL that Claude and the user actually use.
    """
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    host = request.headers.get("x-forwarded-host", "").split(",")[0].strip()
    if not proto:
        proto = request.url.scheme
    if not host:
        host = request.url.netloc
    return f"{proto}://{host}"


def _railway_variables_deep_link() -> str | None:
    """Build a deep link to this service's Variables tab in Railway, if we know our IDs."""
    if not (RAILWAY_PROJECT_ID and RAILWAY_SERVICE_ID):
        return None
    url = f"https://railway.com/project/{RAILWAY_PROJECT_ID}/service/{RAILWAY_SERVICE_ID}/variables"
    if RAILWAY_ENVIRONMENT_ID:
        url += f"?environmentId={RAILWAY_ENVIRONMENT_ID}"
    return url


def _human_time_ago(minutes: int | None) -> str:
    if minutes is None:
        return "nunca"
    if minutes < 1:
        return "hace segundos"
    if minutes < 60:
        return f"hace {minutes} min"
    hours = minutes // 60
    if hours < 24:
        return f"hace {hours} h"
    days = hours // 24
    return f"hace {days} d"


def _render_dashboard(request: "Request") -> str:
    """Build the home dashboard HTML based on current status."""
    s = _dashboard_status()
    public_url = _public_base_url(request)
    mcp_url = f"{public_url}/mcp"
    rw_vars_url = _railway_variables_deep_link()

    # ------ Status rows ------
    rows = _render_status_rows(s)

    # ------ Quick actions ------
    actions: list[str] = []
    if s["garmin_has_tokens"]:
        actions.append('<a href="/login"><button type="button">Re-loguear Garmin</button></a>')

    actions.append(
        f'<button type="button" onclick="navigator.clipboard.writeText({_html.escape(json.dumps(mcp_url))});this.innerText=\'Copiado ✓\'">Copiar URL del conector</button>'
    )

    if rw_vars_url:
        actions.append(f'<a href="{_html.escape(rw_vars_url)}" target="_blank" rel="noopener"><button type="button" class="secondary">Abrir Railway Variables</button></a>')

    if s["admin_lock_ok"]:
        actions.append('<a href="/lock"><button type="button" class="secondary">Bloquear sesión</button></a>')

    # ------ Inline guides (collapsible) ------
    # Persistence and password are handled by their own guided wizards
    # (/setup/persistencia and /setup/proteccion). Only MCP client connection stays
    # here as an inline guide, since it's a manual step on Claude's side.
    guides: list[str] = []

    if not s["claude_ok"]:
        guides.append(
            '<details id="guide-claude" class="guide">'
            '<summary>Cómo conectar este MCP a tu IA (Claude, ChatGPT…)</summary>'
            '<p class="muted">Funciona con cualquier IA que acepte conectores MCP.</p>'
            '<ol>'
            '<li>Abre tu IA → <strong>Settings</strong> → sección de <strong>Connectors</strong> / MCP</li>'
            '<li>Elige <strong>Add custom connector</strong> (o "añadir servidor MCP")</li>'
            f'<li>Pega esta URL: <code>{_html.escape(mcp_url)}</code></li>'
            '<li>Guarda. En cuanto tu IA haga la primera petición, esta sección se pondrá verde ✅</li>'
            '</ol>'
            f'<button type="button" onclick="navigator.clipboard.writeText({_html.escape(json.dumps(mcp_url))});this.innerText=\'Copiado ✓\'">Copiar URL del conector</button>'
            '</details>'
        )

    # ------ Compose ------
    body = (
        '<h1>Garmin Coach MCP</h1>'
        '<p class="muted">Panel de estado y configuración</p>'
        '<h2 style="margin-top:24px">Estado del setup</h2>'
        '<div id="status-rows" class="rows">' + "".join(rows) + '</div>'
        '<h2 style="margin-top:24px">Acciones</h2>'
        '<div class="actions">' + "".join(actions) + '</div>'
        + (('<h2 style="margin-top:24px">Configuración pendiente</h2>' + "".join(guides))
           if guides else '')
        + '<script>'
        'setInterval(async function(){'
        'try{var r=await fetch("/dashboard/rows");if(r.ok){'
        'document.getElementById("status-rows").innerHTML=await r.text();'
        '}}catch(e){}},1000)'
        '</script>'
    )

    extra_head = (
        '<style>'
        '.rows{display:flex;flex-direction:column;gap:10px}'
        '.row{display:flex;align-items:flex-start;gap:12px;padding:14px 16px;'
        'background:#16161c;border:1px solid #26262e;border-radius:12px}'
        '.row-ok{background:rgba(48,209,88,.10);border-color:rgba(48,209,88,.25)}'
        '.row-pending{background:rgba(255,159,10,.10);border-color:rgba(255,159,10,.28)}'
        '.row-icon{font-size:20px;line-height:1.3;flex:0 0 24px}'
        '.row-main{flex:1 1 auto;min-width:0}'
        '.row-title{font-weight:600;font-size:15px;color:#fff}'
        '.row-detail{font-size:13px;color:#9a9aa2;margin-top:3px;line-height:1.45}'
        '.row-action{flex:0 0 auto;align-self:center}'
        '.row-action button{margin-top:0;padding:9px 16px;font-size:14px;width:auto}'
        '.row-action a{display:inline-block}'
        '.actions{display:flex;flex-direction:column;gap:10px}'
        '.actions button{margin-top:0}'
        '.actions a{display:block}'
        'details.guide{background:#16161c;border:1px solid #26262e;border-radius:12px;'
        'padding:14px 16px;margin-top:10px}'
        'details.guide summary{cursor:pointer;font-weight:600;font-size:15px;padding:4px 0;color:#fff}'
        'details.guide ol{padding-left:20px;line-height:1.8;font-size:14px;margin:10px 0 0}'
        'details.guide li{margin:5px 0}'
        '@media (max-width:380px){'
        '.row{flex-wrap:wrap}'
        '.row-action{flex-basis:100%;margin-top:8px}'
        '.row-action button,.row-action a{width:100%}'
        '}'
        '</style>'
    )

    return _login_render_page("Garmin Coach MCP", None, body, extra_head=extra_head)


def _render_unlock_page(wrong: bool = False) -> str:
    err = '<div class="error">Contraseña incorrecta.</div>' if wrong else ''
    rw_vars_url = _railway_variables_deep_link()
    if rw_vars_url:
        recovery_step = (
            f'<li><a href="{_html.escape(rw_vars_url)}" target="_blank" rel="noopener">'
            'Abre las Variables de tu servicio en Railway</a></li>'
        )
    else:
        recovery_step = '<li>Abre Railway → tu servicio → pestaña <strong>Variables</strong></li>'
    body = (
        '<h1>Panel protegido</h1>'
        '<p class="muted">Introduce tu contraseña para acceder a la configuración.</p>'
        f'{err}'
        '<form method="get" action="/">'
        '<label for="token">Contraseña</label>'
        + _password_input_html("token", "token", autocomplete="current-password", autofocus=True) +
        '<button type="submit">Entrar</button>'
        '</form>'
        '<details style="margin-top:28px">'
        '<summary>¿No recuerdas la contraseña?</summary>'
        '<p class="muted" style="margin-top:10px">Tu contraseña es el valor de la variable '
        '<code>ADMIN_TOKEN</code> en Railway. Ahí puedes verla o cambiarla por la que quieras:</p>'
        '<ol>'
        f'{recovery_step}'
        '<li>Busca <code>ADMIN_TOKEN</code> — ese valor es tu contraseña actual</li>'
        '<li>Si quieres, edítalo por una nueva (mínimo 8 caracteres) y guarda</li>'
        '<li>Railway redesplegará y podrás entrar con la nueva</li>'
        '</ol>'
        '</details>'
    )
    return _login_render_page("Panel protegido", None, body)


def _request_is_https(request: "Request") -> bool:
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip() or request.url.scheme
    return proto == "https"


def _set_auth_cookie(response, token: str, request: "Request") -> None:
    """Set/refresh the long-lived sliding auth cookie (Instagram/X style)."""
    response.set_cookie(
        "admin_token", token, httponly=True, samesite="strict",
        max_age=AUTH_COOKIE_MAX_AGE_SECONDS, secure=_request_is_https(request),
    )


@mcp.custom_route("/dashboard/rows", methods=["GET"])
async def dashboard_rows(request: Request) -> Response:
    from starlette.responses import HTMLResponse
    s = _dashboard_status()
    rows = _render_status_rows(s)
    return HTMLResponse("".join(rows))


def _render_status_rows(s: dict[str, Any]) -> list[str]:
    def row(ok: bool, title: str, detail: str = "", action_html: str = "") -> str:
        icon = "✅" if ok else "⚠️"
        cls = "row row-ok" if ok else "row row-pending"
        detail_html = f'<div class="row-detail">{detail}</div>' if detail else ""
        return (
            f'<div class="{cls}">'
            f'  <div class="row-icon">{icon}</div>'
            f'  <div class="row-main">'
            f'    <div class="row-title">{title}</div>'
            f'    {detail_html}'
            f'  </div>'
            f'  <div class="row-action">{action_html}</div>'
            f'</div>'
        )
    rows: list[str] = []
    rows.append(row(s["server_ok"], "Servidor desplegado", "Activo y respondiendo"))
    if s["garmin_ok"]:
        email_str = f" ({_html.escape(s['garmin_email'])})" if s["garmin_email"] else ""
        cache_fresh = s["garmin_cache_status"] == "ok"
        if cache_fresh:
            detail = "Tokens válidos, caché al día"
        elif s["garmin_last_error"]:
            detail = f"Tokens presentes, pero hay un error: {_html.escape(s['garmin_last_error'])}"
        else:
            detail = "Conectado, caché sin refrescar todavía"
        rows.append(row(True, f"Garmin conectado{email_str}", detail))
    else:
        rows.append(row(False, "Garmin sin conectar",
                        "Necesitas hacer login con tus credenciales Garmin",
                        '<a href="/login"><button type="button">Conectar</button></a>'))
    if s["persistence_ok"] and s["garmin_has_tokens"]:
        rows.append(row(True, "Guardado permanente",
                        "Activado: tu conexión con Garmin se guarda sola y aguanta reinicios."))
    elif s["persistence_ok"] and not s["garmin_has_tokens"]:
        rows.append(row(False, "Guardado permanente",
                        "Railway API configurado, pero no hay tokens de Garmin que persistir. Conecta Garmin primero."))
    else:
        rows.append(row(False, "Guardado permanente",
                        "No configurado. Si Railway reinicia el servidor perderás la conexión con Garmin.",
                        '<a href="/setup/persistencia"><button type="button" class="secondary">Activar</button></a>'))
    rows.append(row(s["admin_lock_ok"], "Protección con contraseña",
                    ("Activado: solo tú, con tu contraseña, puedes abrir el wizard de login."
                     if s["admin_lock_ok"]
                     else "Ahora mismo, cualquiera que sepa la dirección de tu servidor podría abrir esta página y cambiar la cuenta de Garmin conectada. Actívalo para protegerla con una contraseña que eliges tú."),
                    ('<a href="/setup/proteccion"><button type="button" class="secondary">Cambiar</button></a>'
                     if s["admin_lock_ok"]
                     else '<a href="/setup/proteccion"><button type="button" class="secondary">Activar</button></a>')))
    if s["claude_ok"]:
        ago = _human_time_ago(s["claude_seen_minutes"])
        client = s.get("mcp_client", "")
        detail = "Detectado por hits a /mcp"
        if client:
            short = client.split("/")[0] if "/" in client else client
            detail += f" · {short}"
        rows.append(row(True, f"IA conectada ({ago})", detail))
    elif s["claude_seen_minutes"] is not None:
        ago = _human_time_ago(s["claude_seen_minutes"])
        rows.append(row(True, f"IA durmiendo ({ago})",
                        "Sin actividad reciente. Cuando la IA vuelva a usarlo, se reactivará."))
    else:
        rows.append(row(True, "IA lista para conectar",
                        "El servidor MCP está esperando conexiones."))
    return rows


def _railway_deploy_status() -> dict[str, str]:
    """Query Railway API for the latest deployment status."""
    if not (RAILWAY_API_TOKEN and RAILWAY_SERVICE_ID and RAILWAY_ENVIRONMENT_ID):
        return {"status": "unknown", "label": "API no configurada"}
    query = (
        "query ServiceStatus($serviceId: String!, $environmentId: String!) {\n"
        "  service(id: $serviceId) {\n"
        "    instances(environmentId: $environmentId) {\n"
        "      edges {\n"
        "        node {\n"
        "          latestDeployment {\n"
        "            id\n"
        "            status\n"
        "            createdAt\n"
        "          }\n"
        "        }\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "}"
    )
    payload = {
        "query": query,
        "variables": {"serviceId": RAILWAY_SERVICE_ID, "environmentId": RAILWAY_ENVIRONMENT_ID},
    }
    last_raw = ""
    for use_project_header in (False, True):
        status, raw = _railway_graphql_call(RAILWAY_API_TOKEN, payload, project_header=use_project_header)
        last_raw = raw
        if status in (401, 403):
            continue
        if status != 200:
            continue
        try:
            data = json.loads(raw)
            # Check for GraphQL errors
            if "errors" in data:
                msg = data["errors"][0].get("message", "Error GraphQL")[:100]
                continue
            deploy = (
                data.get("data", {})
                .get("service", {})
                .get("instances", {})
                .get("edges", [None])[0]
                .get("node", {})
                .get("latestDeployment")
            )
            if not deploy:
                continue
            s = deploy.get("status", "unknown")
            labels = {
                "QUEUED": "En cola",
                "BUILDING": "Compilando…",
                "DEPLOYING": "Desplegando…",
                "SUCCESS": "Activo ✅",
                "FAILED": "Falló ❌",
                "CRASHED": "Caído 💥",
                "CANCELLED": "Cancelado",
                "REMOVED": "Eliminado",
            }
            return {"status": s, "label": labels.get(s, s), "id": deploy.get("id", "")}
        except Exception:
            continue
    return {"status": "error", "label": "Error al obtener estado", "raw": last_raw[:500]}


def _railway_check_variable(name: str) -> str | None:
    """Query Railway API for a variable value. Returns None on failure (fallback to env)."""
    if not (RAILWAY_API_TOKEN and RAILWAY_SERVICE_ID and RAILWAY_ENVIRONMENT_ID and RAILWAY_PROJECT_ID):
        return None
    query = (
        "query Variables($projectId: String!, $environmentId: String!, $serviceId: String!) {\n"
        "  variables(projectId: $projectId, environmentId: $environmentId, serviceId: $serviceId) {\n"
        "    name\n"
        "    value\n"
        "  }\n"
        "}"
    )
    payload = {
        "query": query,
        "variables": {
            "projectId": RAILWAY_PROJECT_ID,
            "environmentId": RAILWAY_ENVIRONMENT_ID,
            "serviceId": RAILWAY_SERVICE_ID,
        },
    }
    for use_project_header in (False, True):
        status, raw = _railway_graphql_call(RAILWAY_API_TOKEN, payload, project_header=use_project_header)
        if status != 200:
            continue
        try:
            data = json.loads(raw)
            for var in data.get("data", {}).get("variables", []):
                if var.get("name") == name:
                    return var.get("value", "")
        except Exception:
            continue
    return None


@mcp.custom_route("/dashboard/deploy-status", methods=["GET"])
async def dashboard_deploy_status(request: Request) -> Response:
    from starlette.responses import JSONResponse
    return JSONResponse(_railway_deploy_status())


@mcp.custom_route("/", methods=["GET"])
async def root(request: Request) -> Response:
    from starlette.responses import HTMLResponse, RedirectResponse
    index_path = Path(__file__).parent.parent / "index.html"
    if index_path.exists():
        return HTMLResponse(index_path.read_text(encoding="utf-8"))

    # If a valid token arrives in the URL, remember it as a cookie and clean the
    # URL so the password never lingers in the address bar.
    active = _login_active_token(request)
    if active:
        resp = RedirectResponse("/", status_code=303)
        _set_auth_cookie(resp, active, request)
        return resp

    # Protected and not authorized → ask for the password right here.
    admin = _current_admin_token()
    if admin and not _login_admin_ok(request):
        wrong = bool(request.query_params.get("token"))  # they tried a token and it didn't match
        return HTMLResponse(_render_unlock_page(wrong=wrong))

    resp = HTMLResponse(_render_dashboard(request))
    # Sliding session: refresh the cookie on every authorized visit, so it never
    # expires while the user keeps using it (like Instagram / X / TikTok).
    if admin:
        cookie = request.cookies.get("admin_token", "")
        if cookie and _secrets.compare_digest(cookie, admin):
            _set_auth_cookie(resp, admin, request)
    return resp


@mcp.custom_route("/lock", methods=["GET"])
async def lock_session(request: Request) -> Response:
    from starlette.responses import RedirectResponse
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie("admin_token", samesite="strict")
    return resp


@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    with CACHE_LOCK:
        payload = {
            "status": "ok",
            "app": APP_NAME,
            "mcp_endpoint": "/mcp",
            "cache_status": CACHE["status"],
            "last_refresh": CACHE["last_refresh"],
            "last_refresh_local": _isoish_to_local(CACHE["last_refresh"]),
            "last_error": CACHE["last_error"],
            "token_file_exists": TOKEN_FILE.exists(),
            "volume_path": str(VOLUME_ROOT),
        }
    return JSONResponse(payload)


@mcp.custom_route("/download/{activity_id}", methods=["GET"])
async def download_activity_fit(request: Request) -> Response:
    import urllib.request as _urllib
    activity_id = request.path_params.get("activity_id")

    # Intenta primero con tokens locales
    try:
        with FETCH_LOCK:
            api = _get_api()
            data = None
            fmt_name = "zip"
            for fmt in [api.ActivityDownloadFormat.ORIGINAL, api.ActivityDownloadFormat.TCX, api.ActivityDownloadFormat.GPX]:
                try:
                    data = api.download_activity(activity_id, fmt)
                    if data:
                        fmt_name = "zip" if fmt == api.ActivityDownloadFormat.ORIGINAL else fmt.name.lower()
                        break
                except Exception:
                    continue
        if data:
            return Response(
                content=data,
                media_type="application/octet-stream",
                headers={"Content-Disposition": f'attachment; filename="activity_{activity_id}.{fmt_name}"'},
            )
    except Exception:
        pass

    # Optional fallback: proxy the download to another instance, if configured.
    if RAILWAY_FALLBACK_URL:
        try:
            proxy_url = f"{RAILWAY_FALLBACK_URL}/download/{activity_id}"
            with _urllib.urlopen(proxy_url, timeout=30) as resp:
                data = resp.read()
            content_disp = resp.headers.get("Content-Disposition", f'attachment; filename="activity_{activity_id}.zip"')
            return Response(
                content=data,
                media_type="application/octet-stream",
                headers={"Content-Disposition": content_disp},
            )
        except Exception as exc:
            return JSONResponse({"error": f"No se pudo descargar: {exc}"}, status_code=503)
    panel_url_dl = SELF_PUBLIC_URL or "el panel del servidor"
    return JSONResponse({"error": "Sesión de Garmin caducada", "fix": f"Abre {panel_url_dl} en tu navegador y entra en 'Re-loguear Garmin' (tarda 1 minuto)."}, status_code=503)


# Optional fallback to another running instance when local tokens fail. Empty by
# default — open-source deployments must NOT proxy to anyone else's server.
RAILWAY_FALLBACK_URL = os.getenv("RAILWAY_FALLBACK_URL", "").rstrip("/")

# This service's own public URL, injected by Railway as RAILWAY_PUBLIC_DOMAIN.
RAILWAY_PUBLIC_DOMAIN = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip()
SELF_PUBLIC_URL = f"https://{RAILWAY_PUBLIC_DOMAIN}" if RAILWAY_PUBLIC_DOMAIN else ""

_WEB_CONFIG_FILE = RAILWAY_VOLUME_ROOT / "web_config.json"
_WEB_CONFIG_ALLOWED_KEYS = {"driveUrl"}
_CONFIG_SHARES_DIR = RAILWAY_VOLUME_ROOT / "config_shares"


@mcp.custom_route("/config", methods=["GET"])
async def get_web_config(_: Request) -> JSONResponse:
    try:
        if _WEB_CONFIG_FILE.exists():
            return JSONResponse(json.loads(_WEB_CONFIG_FILE.read_text()))
    except Exception:
        pass
    return JSONResponse({})


@mcp.custom_route("/config", methods=["POST"])
async def save_web_config(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        patch = {k: str(v) for k, v in body.items() if k in _WEB_CONFIG_ALLOWED_KEYS}
        existing: dict = {}
        if _WEB_CONFIG_FILE.exists():
            try:
                existing = json.loads(_WEB_CONFIG_FILE.read_text())
            except Exception:
                pass
        existing.update(patch)
        _WEB_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        _WEB_CONFIG_FILE.write_text(json.dumps(existing))
        return JSONResponse({"ok": True})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@mcp.custom_route("/config/share", methods=["POST"])
async def create_config_share(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        if not body or not isinstance(body, dict):
            return JSONResponse({"error": "JSON inválido"}, status_code=400)
        share_id = _secrets.token_urlsafe(12)
        _CONFIG_SHARES_DIR.mkdir(parents=True, exist_ok=True)
        (_CONFIG_SHARES_DIR / f"{share_id}.json").write_text(json.dumps(body))
        return JSONResponse({"ok": True, "shareId": share_id})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@mcp.custom_route("/config/share/{share_id}", methods=["GET"])
async def get_config_share(request: Request) -> JSONResponse:
    share_id = request.path_params.get("share_id", "")
    if not share_id or "/" in share_id or ".." in share_id:
        return JSONResponse({"error": "ID inválido"}, status_code=400)
    share_file = _CONFIG_SHARES_DIR / f"{share_id}.json"
    if not share_file.exists():
        return JSONResponse({"error": "No encontrado"}, status_code=404)
    try:
        return JSONResponse(json.loads(share_file.read_text()))
    except Exception:
        return JSONResponse({"error": "Error al leer"}, status_code=500)


_ADJ_DIR = RAILWAY_VOLUME_ROOT / "adj"

def _disk_usage():
    try:
        import shutil
        du = shutil.disk_usage(_ADJ_DIR if _ADJ_DIR.exists() else RAILWAY_VOLUME_ROOT)
        return {"total": du.total, "used": du.used, "free": du.free}
    except Exception:
        return None

@mcp.custom_route("/adj", methods=["GET"])
async def list_adj(request: Request) -> JSONResponse:
    storage = _disk_usage()
    if not _ADJ_DIR.exists():
        return JSONResponse({"files": [], "storage": storage})
    files = []
    for f in sorted(_ADJ_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if f.suffix == ".json":
            try:
                data = json.loads(f.read_text())
                files.append({"id": f.stem, "data": data, "modified": f.stat().st_mtime, "size": f.stat().st_size})
            except Exception:
                files.append({"id": f.stem, "data": None, "modified": f.stat().st_mtime, "size": f.stat().st_size})
    return JSONResponse({"files": files, "storage": storage})

@mcp.custom_route("/adj", methods=["DELETE"])
async def delete_all_adj(request: Request) -> JSONResponse:
    if not _ADJ_DIR.exists():
        return JSONResponse({"ok": True, "deleted": 0})
    count = 0
    for f in _ADJ_DIR.iterdir():
        if f.suffix == ".json":
            try:
                f.unlink()
                count += 1
            except Exception:
                pass
    return JSONResponse({"ok": True, "deleted": count})

@mcp.custom_route("/adj/{act_id}", methods=["DELETE"])
async def delete_adj(request: Request) -> JSONResponse:
    act_id = request.path_params.get("act_id", "")
    if "/" in act_id or ".." in act_id:
        return JSONResponse({"error": "ID inválido"}, status_code=400)
    adj_file = _ADJ_DIR / f"{act_id}.json"
    if not adj_file.exists():
        return JSONResponse({"error": "No encontrado"}, status_code=404)
    try:
        adj_file.unlink()
        return JSONResponse({"ok": True})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)

@mcp.custom_route("/adj/{act_id}", methods=["GET"])
async def get_adj(request: Request) -> JSONResponse:
    act_id = request.path_params.get("act_id", "")
    if "/" in act_id or ".." in act_id:
        return JSONResponse({"error": "ID inválido"}, status_code=400)
    adj_file = _ADJ_DIR / f"{act_id}.json"
    if not adj_file.exists():
        return JSONResponse({})
    try:
        return JSONResponse(json.loads(adj_file.read_text()))
    except Exception:
        return JSONResponse({})

@mcp.custom_route("/adj/{act_id}", methods=["POST"])
async def save_adj(request: Request) -> JSONResponse:
    act_id = request.path_params.get("act_id", "")
    if "/" in act_id or ".." in act_id:
        return JSONResponse({"error": "ID inválido"}, status_code=400)
    try:
        body = await request.json()
        _ADJ_DIR.mkdir(parents=True, exist_ok=True)
        adj_file = _ADJ_DIR / f"{act_id}.json"
        adj_file.write_text(json.dumps(body))
        return JSONResponse({"ok": True})
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)


@mcp.custom_route("/activities", methods=["GET"])
async def list_activities_web(request: Request) -> JSONResponse:
    import urllib.request as _urllib
    limit = int(request.query_params.get("limit", "30"))
    limit = max(1, min(500, limit))
    start_date = request.query_params.get("start_date", "").strip()  # YYYY-MM-DD
    end_date = request.query_params.get("end_date", "").strip()      # YYYY-MM-DD

    def _normalize(a: dict) -> dict:
        activity_type = a.get("activityType") or {}
        type_key = activity_type.get("typeKey") if isinstance(activity_type, dict) else None
        return {
            "activityId": a.get("activityId"),
            "activityName": a.get("activityName"),
            "startTimeLocal": a.get("startTimeLocal"),
            "activityType": type_key,
            "distanceKm": round((a.get("distance") or 0) / 1000, 2),
            "durationMin": round((a.get("duration") or 0) / 60, 1),
            "avgHr": a.get("averageHR"),
        }

    # Intenta primero con tokens locales
    try:
        with FETCH_LOCK:
            api = _get_api()
            if start_date:
                end = end_date if end_date else date.today().isoformat()
                activities = api.get_activities_by_date(start_date, end, None)
            else:
                activities, _ = _optional_call_first(api, ("get_activities",), 0, limit)
        if activities is not None:
            result = [_normalize(a) for a in activities if isinstance(a, dict)]
            if not start_date:
                result = result[:limit]
            return JSONResponse({"activities": result, "source": "local"})
    except Exception:
        pass

    # Optional fallback: proxy to another instance, if configured.
    if RAILWAY_FALLBACK_URL:
        try:
            proxy_url = f"{RAILWAY_FALLBACK_URL}/debug/activities"
            with _urllib.urlopen(proxy_url, timeout=10) as resp:
                data = json.loads(resp.read().decode())
            acts = data.get("activities") or []
            # debug/activities devuelve menos campos; rellenamos con 0 los que faltan
            for a in acts:
                a.setdefault("distanceKm", 0)
                a.setdefault("durationMin", 0)
                a.setdefault("avgHr", None)
            return JSONResponse({"activities": acts, "source": "fallback"})
        except Exception as exc:
            return JSONResponse({"error": "Sesión de Garmin caducada", "fix": "Para seguir usando la web necesitas volver a conectar tu cuenta. Abre " + SELF_PUBLIC_URL + " y entra en 'Re-loguear Garmin' (tarda 1 minuto)."}, status_code=503)
    panel_url = SELF_PUBLIC_URL or "el panel del servidor"
    return JSONResponse({"error": "Sesión de Garmin caducada", "fix": f"Abre {panel_url} en tu navegador y entra en 'Re-loguear Garmin' (tarda 1 minuto)."}, status_code=503)


@mcp.custom_route("/debug/audit", methods=["GET"])
async def debug_audit(_: Request) -> JSONResponse:
    with CACHE_LOCK:
        snapshot = deepcopy(CACHE.get("snapshot"))
        status = CACHE.get("status")
        last_refresh = CACHE.get("last_refresh")
        last_error = CACHE.get("last_error")

    metrics = {}
    if isinstance(snapshot, dict):
        metrics = snapshot.get("metrics") or {}

    keys = [
        "snapshot_obtenido_local",
        "snapshot_obtenido_texto",
        "datos_hasta_local",
        "datos_hasta_texto",
        "predisposicion_para_entrenar",
        "predisposicion_para_entrenar_estado",
        "predisposicion_para_entrenar_texto",
        "body_battery_actual",
        "body_battery_texto",
        "body_battery_resumen_humano",
        "body_battery_nivel_es",
        "estado_vfc",
        "vfc_media_noche_ms",
        "vfc_media_7_dias_ms",
        "estado_vfc_resumen_humano",
        "puntuacion_de_sueno",
        "duracion_de_sueno_texto",
        "sueno_texto_seguro",
        "sueno_resumen_humano",
        "sueno_rem_texto",
        "sueno_profundo_texto",
        "sueno_ligero_texto",
        "sueno_despierto_texto",
        "sueno_inicio_texto",
        "sueno_fin_texto",
        "sueno_fases_resumen_humano",
        "training_readiness_recovery_state",
        "training_readiness_recovery_safe_text",
        "training_readiness_recovery_answer_for_llm",
        "recuperacion_texto_seguro",
    ]

    payload = {
        "status": status,
        "last_refresh": last_refresh,
        "last_refresh_local": _isoish_to_local(last_refresh),
        "last_error": last_error,
        "snapshot_exists": isinstance(snapshot, dict),
        "metrics": {k: metrics.get(k) for k in keys},
    }
    return JSONResponse(payload)



@mcp.custom_route("/debug/activities", methods=["GET"])
async def debug_activities(_: Request) -> JSONResponse:
    with FETCH_LOCK:
        api = _get_api()
        activities, err = _optional_call_first(api, ("get_activities",), 0, 5)
        if err:
            return JSONResponse({"error": str(err)}, status_code=500)
        if not activities:
            return JSONResponse({"error": "No activities found"}, status_code=404)
        
        result = [
            {
                "activityId": a.get("activityId"),
                "activityName": a.get("activityName"),
                "startTimeLocal": a.get("startTimeLocal"),
                "activityType": a.get("activityType", {}).get("typeKey") if isinstance(a.get("activityType"), dict) else None,
            }
            for a in activities[:5]
        ]
        return JSONResponse({"activities": result})
    # === End debug_activities ===

    raw_sleep_top_level = {
        k: v for k, v in raw_sources.items()
        if should_keep(k)
    }

    raw_sleep_candidates = walk(raw_sources)

    normalized_sleep = {
        "snapshot_obtenido_local": metrics.get("snapshot_obtenido_local"),
        "snapshot_obtenido_texto": metrics.get("snapshot_obtenido_texto"),
        "datos_hasta_local": metrics.get("datos_hasta_local"),
        "datos_hasta_texto": metrics.get("datos_hasta_texto"),
        "puntuacion_de_sueno": metrics.get("puntuacion_de_sueno"),
        "duracion_de_sueno_texto": metrics.get("duracion_de_sueno_texto"),
        "sueno_texto_seguro": metrics.get("sueno_texto_seguro"),
        "sueno_resumen_humano": metrics.get("sueno_resumen_humano"),
        "sueno_rem_texto": metrics.get("sueno_rem_texto"),
        "sueno_profundo_texto": metrics.get("sueno_profundo_texto"),
        "sueno_ligero_texto": metrics.get("sueno_ligero_texto"),
        "sueno_despierto_texto": metrics.get("sueno_despierto_texto"),
        "sueno_inicio_texto": metrics.get("sueno_inicio_texto"),
        "sueno_fin_texto": metrics.get("sueno_fin_texto"),
        "sueno_fases_resumen_humano": metrics.get("sueno_fases_resumen_humano"),
        "sleep_score": metrics.get("sleep_score"),
        "sleep_duration_seconds": metrics.get("sleep_duration_seconds"),
    }

    payload = {
        "status": status,
        "last_refresh": last_refresh,
        "last_refresh_local": _isoish_to_local(last_refresh),
        "last_error": last_error,
        "snapshot_exists": isinstance(snapshot, dict),
        "normalized_sleep_metrics": normalized_sleep,
        "raw_sources_info": raw_sources_info,
        "raw_sleep_top_level": raw_sleep_top_level,
        "raw_sleep_candidates": raw_sleep_candidates,
    }
    return JSONResponse(payload)


# ---------------------------------------------------------------------------
# Re-login web wizard routes
# ---------------------------------------------------------------------------


def _login_unauthorized_html() -> str:
    body = (
        '<h1>404</h1>'
        '<p class="muted">Página no encontrada.</p>'
    )
    return _login_render_page("404", None, body)


@mcp.custom_route("/login", methods=["GET"])
async def login_start(request: Request) -> Response:
    from starlette.responses import HTMLResponse
    if not _login_admin_ok(request):
        return HTMLResponse(_login_unauthorized_html(), status_code=404)

    _login_cleanup_expired_sessions()

    body = (
        '<h1>Re-login Garmin</h1>'
        '<p class="muted">Vamos a renovar los tokens. Necesitas tu email, contraseña y el código MFA que llegará al Gmail.</p>'
        '<form method="POST" action="/login/submit">'
        '<label for="email">Email Garmin</label>'
        '<input id="email" name="email" type="email" autocomplete="username" required autofocus>'
        '<label for="password">Contraseña</label>'
        + _password_input_html("password", "password", autocomplete="current-password") +
        '<button type="submit">Siguiente</button>'
        '</form>'
    )
    response = HTMLResponse(_login_render_page("Re-login Garmin · paso 1", 1, body))
    active_token = _login_active_token(request)
    if active_token:
        _set_auth_cookie(response, active_token, request)
    return response


@mcp.custom_route("/login/submit", methods=["POST"])
async def login_submit(request: Request) -> Response:
    from starlette.responses import HTMLResponse, RedirectResponse
    if not _login_admin_ok(request):
        return HTMLResponse(_login_unauthorized_html(), status_code=404)

    form = await request.form()
    email = (form.get("email") or "").strip()
    password = (form.get("password") or "").strip()
    if not email or not password:
        body = (
            '<h1>Faltan datos</h1>'
            '<div class="error">Email o contraseña vacíos.</div>'
            '<a href="/login">← Volver</a>'
        )
        return HTMLResponse(_login_render_page("Error", 1, body), status_code=400)

    session_id = _secrets.token_urlsafe(18)
    mfa_event = threading.Event()
    mfa_holder: dict[str, Any] = {"code": None}
    session = {
        "status": "starting",
        "error": None,
        "tokens": None,
        "persist_report": None,
        "mfa_event": mfa_event,
        "mfa_holder": mfa_holder,
        "created_at": time.time(),
    }
    _login_set_session(session_id, session)

    thread = threading.Thread(
        target=_login_worker,
        args=(session_id, email, password),
        daemon=True,
        name=f"login-{session_id[:6]}",
    )
    session["thread"] = thread
    thread.start()

    return RedirectResponse(f"/login/wait?session={session_id}", status_code=303)


@mcp.custom_route("/login/wait", methods=["GET"])
async def login_wait(request: Request) -> Response:
    from starlette.responses import HTMLResponse, RedirectResponse
    # Authorization here is the session id itself (a 144-bit secret created by an
    # authorized /login/submit). The admin/bootstrap token may already be gone by
    # the time we reach the later steps, so we must NOT gate on it.
    session_id = request.query_params.get("session", "").strip()
    session = _login_get_session(session_id)
    if not session:
        body = (
            '<h1>Sesión caducada</h1>'
            '<p class="muted">Esta sesión de login expiró. Vuelve a empezar.</p>'
            '<a href="/login">← Empezar de nuevo</a>'
        )
        return HTMLResponse(_login_render_page("Sesión caducada", None, body), status_code=410)

    status = session.get("status", "starting")
    if status == "awaiting_mfa":
        return RedirectResponse(f"/login/mfa?session={session_id}", status_code=303)
    if status in ("success", "error"):
        return RedirectResponse(f"/login/result?session={session_id}", status_code=303)

    body = (
        '<h2>Conectando con Garmin…</h2>'
        '<p class="muted">Estamos solicitando el código MFA. Revisa tu Gmail en unos segundos.</p>'
        '<div class="spinner" aria-hidden="true"></div>'
        '<p class="muted" style="text-align:center;font-size:13px">Esta página se actualizará sola.</p>'
    )
    return HTMLResponse(
        _login_render_page("Procesando", 1, body, auto_refresh_seconds=2)
    )


@mcp.custom_route("/login/mfa", methods=["GET"])
async def login_mfa_form(request: Request) -> Response:
    from starlette.responses import HTMLResponse, RedirectResponse
    # Authorized by the session id (see note in login_wait).
    session_id = request.query_params.get("session", "").strip()
    session = _login_get_session(session_id)
    if not session:
        body = (
            '<h1>Sesión caducada</h1>'
            '<p class="muted">Esta sesión expiró.</p>'
            '<a href="/login">← Empezar de nuevo</a>'
        )
        return HTMLResponse(_login_render_page("Sesión caducada", None, body), status_code=410)

    status = session.get("status", "starting")
    if status in ("success", "error"):
        return RedirectResponse(f"/login/result?session={session_id}", status_code=303)
    if status != "awaiting_mfa":
        return RedirectResponse(f"/login/wait?session={session_id}", status_code=303)

    sid_safe = _html.escape(session_id)
    body = (
        '<h2>Código de verificación</h2>'
        '<p class="muted">Hemos pedido a Garmin que te envíe un código de 6 dígitos al Gmail. Revisa la bandeja de entrada y pégalo aquí.</p>'
        '<form method="POST" action="/login/mfa">'
        f'<input type="hidden" name="session" value="{sid_safe}">'
        '<label for="code">Código MFA</label>'
        '<input id="code" name="code" type="text" inputmode="numeric" pattern="[0-9]*" '
        'autocomplete="one-time-code" maxlength="10" required autofocus>'
        '<button type="submit">Siguiente</button>'
        '</form>'
    )
    return HTMLResponse(_login_render_page("Re-login Garmin · paso 2", 2, body))


@mcp.custom_route("/login/mfa", methods=["POST"])
async def login_mfa_submit(request: Request) -> Response:
    from starlette.responses import HTMLResponse, RedirectResponse
    # Authorized by the session id carried in the form (see note in login_wait).
    form = await request.form()
    session_id = (form.get("session") or "").strip()
    code = (form.get("code") or "").strip()
    session = _login_get_session(session_id)
    if not session:
        body = (
            '<h1>Sesión caducada</h1>'
            '<p class="muted">Esta sesión expiró.</p>'
            '<a href="/login">← Empezar de nuevo</a>'
        )
        return HTMLResponse(_login_render_page("Sesión caducada", None, body), status_code=410)
    if not code:
        return RedirectResponse(f"/login/mfa?session={session_id}", status_code=303)

    session["mfa_holder"]["code"] = code
    session["mfa_event"].set()
    return RedirectResponse(f"/login/result?session={session_id}", status_code=303)


@mcp.custom_route("/login/result", methods=["GET"])
async def login_result(request: Request) -> Response:
    from starlette.responses import HTMLResponse
    # Authorized by the session id (see note in login_wait). The bootstrap token is
    # cleared the instant login succeeds, so gating on it here would 404 the very
    # screen that confirms success.
    session_id = request.query_params.get("session", "").strip()
    session = _login_get_session(session_id)
    if not session:
        # Most likely: setup already completed (we drop the session after showing
        # the result). Show a friendly confirmation instead of a scary error.
        if not _is_first_run():
            body = (
                '<h1>✅ Configuración completada</h1>'
                '<p>Tu cuenta Garmin ya está conectada.</p>'
                '<script>setTimeout(function(){window.location.href="/"},2000)</script>'
                '<a href="/"><button type="button">Ir al panel</button></a>'
            )
            return HTMLResponse(_login_render_page("Completado", None, body))
        body = (
            '<h1>Sesión caducada</h1>'
            '<p class="muted">Esta sesión expiró o ya se cerró.</p>'
            '<a href="/login">← Empezar de nuevo</a>'
        )
        return HTMLResponse(_login_render_page("Sesión caducada", None, body), status_code=410)

    status = session.get("status", "starting")

    if status not in ("success", "error"):
        body = (
            '<h2>Procesando login…</h2>'
            '<p class="muted">Validando el código MFA con Garmin. Aguanta un momento.</p>'
            '<div class="spinner" aria-hidden="true"></div>'
        )
        return HTMLResponse(
            _login_render_page("Procesando", 3, body, auto_refresh_seconds=2)
        )

    if status == "error":
        err = _html.escape(session.get("error") or "Error desconocido")
        body = (
            '<h1>Algo falló</h1>'
            f'<div class="error">{err}</div>'
            '<p class="muted">Las causas más típicas: contraseña incorrecta, código MFA caducado, o Garmin pidiendo CAPTCHA. Prueba de nuevo.</p>'
            '<a href="/login"><button type="button">Empezar de nuevo</button></a>'
        )
        _login_drop_session(session_id)
        return HTMLResponse(_login_render_page("Error", 3, body), status_code=400)

    # success
    report = session.get("persist_report") or {}
    railway = report.get("railway") or {}
    tokens_b64 = report.get("tokens_b64") or ""

    public_url = _public_base_url(request)
    mcp_url = f"{public_url}/mcp"

    parts = ['<h1>¡Listo!</h1>']

    if railway.get("ok"):
        parts.append(
            '<div class="success">Tokens guardados en Railway automáticamente. '
            'Tu MCP es permanente — sobrevivirá a reinicios.</div>'
        )
        parts.append('<a href="/" style="display:inline-block;margin-top:16px"><button type="button" class="secondary">Ir al panel</button></a>')
    else:
        # Manual persistence path: show ONE copy-paste block formatted for Railway.
        railway_block = f"GARMIN_TOKENS_JSON={tokens_b64}"
        parts.append(
            '<p>Tu MCP está activo <strong>durante esta sesión</strong>. Para hacerlo permanente:</p>'
            '<ol style="padding-left:20px;line-height:1.8">'
             '<li>Copia el bloque de abajo</li>'
             '<li>Abre Railway → tu servicio → pestaña <strong>Variables</strong> → <strong>Raw Editor</strong></li>'
             '<li>Pega y pulsa <strong>Save</strong></li>'
             '<li>Railway te preguntará si quieres redesplegar — dile que <strong>sí</strong></li>'
             '</ol>'
             f'<pre style="max-height:260px;overflow:auto;background:#1c1c22;color:#f2f2f7;padding:14px;border-radius:10px;font-size:13px;line-height:1.5;word-break:break-all;white-space:pre-wrap;border:1px solid #2a2a32" id="env-block">{_html.escape(railway_block)}</pre>'
             '<button type="button" onclick="navigator.clipboard.writeText(document.getElementById(\'env-block\').innerText);this.innerText=\'Copiado ✓\'">Copiar bloque</button>'
             '<a href="/" style="display:inline-block;margin-top:16px"><button type="button" class="secondary">Ya desplegué, ir al panel</button></a>'
        )

    parts.append('<h2 style="margin-top:32px">Conéctalo a tu IA</h2>')
    parts.append('<p class="muted">Funciona con cualquier IA con conectores MCP (Claude, ChatGPT…). Pega esta URL en Settings → Connectors:</p>')
    parts.append(
        f'<pre id="mcp-url">{_html.escape(mcp_url)}</pre>'
        '<button type="button" onclick="navigator.clipboard.writeText(document.getElementById(\'mcp-url\').innerText);this.innerText=\'Copiado ✓\'">Copiar URL del conector</button>'
    )

    _login_drop_session(session_id)
    return HTMLResponse(_login_render_page("Listo", 3, "".join(parts)))


# ---------------------------------------------------------------------------
# Guided setup wizards: persistence (Railway API token) and password lock
# ---------------------------------------------------------------------------


def _read_current_tokens_text() -> str | None:
    """Return the current Garmin tokens JSON (from disk, else env var seed)."""
    try:
        if TOKEN_FILE.exists():
            return TOKEN_FILE.read_text(encoding="utf-8")
    except Exception:
        pass
    if GARMIN_TOKENS_JSON:
        try:
            parsed = _json_loads_maybe_base64(GARMIN_TOKENS_JSON)
            return json.dumps(parsed)
        except Exception:
            return None
    return None


@mcp.custom_route("/setup/persistencia", methods=["GET"])
async def setup_persistence_form(request: Request) -> Response:
    from starlette.responses import HTMLResponse
    if not _login_admin_ok(request):
        return HTMLResponse(_login_unauthorized_html(), status_code=404)

    rw_token_url = "https://railway.com/account/tokens"
    body = (
        '<h1>Guardado permanente</h1>'
        '<p>Esto hace que tu conexión con Garmin se guarde sola y aguante reinicios del servidor, '
        'sin que tengas que volver a hacer login.</p>'
        '<p class="muted">Solo necesitas pegar un "Railway API token". Te explico cómo conseguirlo:</p>'
        '<ol>'
        f'<li>Abre <a href="{rw_token_url}" target="_blank" rel="noopener">Railway → Account → Tokens</a> '
        '(se abre en otra pestaña)</li>'
        '<li>Pulsa <strong>Create New Token</strong>, ponle un nombre cualquiera (ej. "garmin") y créalo</li>'
        '<li>Copia el token que te muestra (solo se ve una vez)</li>'
        '<li>Vuelve aquí y pégalo abajo</li>'
        '</ol>'
        '<form method="POST" action="/setup/persistencia">'
        '<label for="rwtoken">Railway API token</label>'
        '<input id="rwtoken" name="rwtoken" type="text" autocomplete="off" '
        'autocapitalize="off" autocorrect="off" spellcheck="false" required autofocus>'
        '<button type="submit">Activar guardado permanente</button>'
        '</form>'
        '<a href="/"><button type="button" class="secondary">← Volver al panel</button></a>'
    )
    return HTMLResponse(_login_render_page("Guardado permanente", None, body))


@mcp.custom_route("/setup/persistencia", methods=["POST"])
async def setup_persistence_submit(request: Request) -> Response:
    from starlette.responses import HTMLResponse
    if not _login_admin_ok(request):
        return HTMLResponse(_login_unauthorized_html(), status_code=404)

    form = await request.form()
    rw_token = (form.get("rwtoken") or "").strip()

    def _err(msg: str) -> Response:
        body = (
            '<h1>No se pudo activar</h1>'
            f'<div class="error">{_html.escape(msg)}</div>'
            '<a href="/setup/persistencia"><button type="button">Volver a intentar</button></a>'
            '<a href="/"><button type="button" class="secondary">← Volver al panel</button></a>'
        )
        return HTMLResponse(_login_render_page("Error", None, body), status_code=400)

    if not rw_token:
        return _err("No pegaste ningún token.")

    tokens_text = _read_current_tokens_text()
    if not tokens_text:
        return _err("No hay tokens de Garmin que guardar todavía. Conecta Garmin primero.")

    # Save the Garmin tokens AND the Railway token itself, so the next restart is
    # fully self-sufficient. Setting GARMIN_TOKENS_JSON first validates the token.
    try:
        _update_railway_variable_with_token(rw_token, "GARMIN_TOKENS_JSON", tokens_text)
        _update_railway_variable_with_token(rw_token, "RAILWAY_API_TOKEN", rw_token)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))

    body = (
        '<h1>✅ Guardado permanente activado</h1>'
        '<div class="success">Tu conexión con Garmin ya se guarda sola. '
        'A partir de ahora aguanta reinicios del servidor.</div>'
        '<p class="muted">Railway está aplicando los cambios y reiniciará el servidor en ~1 minuto. '
        'Es normal que el panel tarde un poco en recargar.</p>'
        '<a href="/"><button type="button">← Volver al panel</button></a>'
    )
    return HTMLResponse(_login_render_page("Listo", None, body))


@mcp.custom_route("/setup/proteccion", methods=["GET"])
async def setup_protection_form(request: Request) -> Response:
    from starlette.responses import HTMLResponse
    if not _login_admin_ok(request):
        return HTMLResponse(_login_unauthorized_html(), status_code=404)

    if not (RAILWAY_API_TOKEN and RAILWAY_PROJECT_ID and RAILWAY_ENVIRONMENT_ID and RAILWAY_SERVICE_ID):
        body = (
            '<h1>Protección con contraseña</h1>'
            '<p>Para poder guardar tu contraseña necesito acceso a Railway, que se configura en '
            '<strong>Guardado permanente</strong>. Actívalo primero.</p>'
            '<a href="/setup/persistencia"><button type="button">Ir a Guardado permanente</button></a>'
            '<a href="/"><button type="button" class="secondary">← Volver al panel</button></a>'
        )
        return HTMLResponse(_login_render_page("Protección con contraseña", None, body))

    already = bool(_current_admin_token())
    title = "Cambiar contraseña" if already else "Protección con contraseña"
    intro = (
        'Escribe la nueva contraseña que quieras. La anterior dejará de funcionar.'
        if already else
        'Escribe la contraseña que tú quieras. A partir de ahora, esta página de configuración '
        'solo se abrirá con ella, para que nadie más pueda tocar tu cuenta de Garmin.'
    )
    submit = "Guardar nueva contraseña" if already else "Activar protección"
    body = (
        f'<h1>{title}</h1>'
        f'<p>{intro}</p>'
        '<form method="POST" action="/setup/proteccion">'
        '<label for="pwd">Tu contraseña (mínimo 8 caracteres)</label>'
        + _password_input_html("pwd", "pwd", placeholder="la que tú quieras",
                               autocomplete="new-password", minlength=8, autofocus=True) +
        '<button type="submit">' + submit + '</button>'
        '<button type="button" class="secondary" onclick="'
        "var p=Array.from(crypto.getRandomValues(new Uint8Array(18))).map(b=>('0'+b.toString(16)).slice(-2)).join('');"
        "document.getElementById('pwd').value=p;"
        '">O genérame una segura al azar</button>'
        '</form>'
        '<a href="/"><button type="button" class="secondary">← Volver al panel</button></a>'
    )
    return HTMLResponse(_login_render_page(title, None, body))


@mcp.custom_route("/setup/proteccion", methods=["POST"])
async def setup_protection_submit(request: Request) -> Response:
    from starlette.responses import HTMLResponse
    if not _login_admin_ok(request):
        return HTMLResponse(_login_unauthorized_html(), status_code=404)

    form = await request.form()
    pwd = (form.get("pwd") or "").strip()

    def _err(msg: str) -> Response:
        body = (
            '<h1>No se pudo activar</h1>'
            f'<div class="error">{_html.escape(msg)}</div>'
            '<a href="/setup/proteccion"><button type="button">Volver a intentar</button></a>'
            '<a href="/"><button type="button" class="secondary">← Volver al panel</button></a>'
        )
        return HTMLResponse(_login_render_page("Error", None, body), status_code=400)

    if len(pwd) < 8:
        return _err("La contraseña debe tener al menos 8 caracteres.")

    changed = bool(_current_admin_token())

    # 1. Apply immediately (no restart needed) by writing the live file.
    try:
        _write_admin_token_file(pwd)
    except Exception as exc:  # noqa: BLE001
        return _err(f"No se pudo guardar la contraseña: {exc}")

    # 2. Persist to Railway so it survives container restarts (best effort).
    persisted = False
    persist_err = None
    if RAILWAY_API_TOKEN:
        try:
            _update_railway_variable_with_token(RAILWAY_API_TOKEN, "ADMIN_TOKEN", pwd)
            persisted = True
        except Exception as exc:  # noqa: BLE001
            persist_err = str(exc)

    heading = "✅ Contraseña actualizada" if changed else "✅ Protección activada"
    public_url = _public_base_url(request)
    login_url = f"{public_url}/login?token={pwd}"

    if persisted:
        persist_note = '<div class="success">Ya está activa y guardada de forma permanente.</div>'
    elif RAILWAY_API_TOKEN:
        persist_note = (
            '<div class="success">Ya está activa.</div>'
            f'<div class="error">Aviso: no se pudo guardar en Railway ({_html.escape(persist_err or "")}), '
            'así que si el servidor reinicia volverá a la anterior. Reinténtalo más tarde.</div>'
        )
    else:
        persist_note = (
            '<div class="success">Ya está activa.</div>'
            '<div class="error">Aviso: sin "Guardado permanente" activo, esta contraseña se perderá '
            'si el servidor reinicia.</div>'
        )

    body = (
        f'<h1>{heading}</h1>'
        f'{persist_note}'
        '<p class="muted" style="margin-top:8px">Tu contraseña es: '
        '<span id="pwd-display" data-pwd="' + _html.escape(pwd, quote=True) + '" '
        'style="font-family:monospace;background:rgba(255,255,255,.1);padding:2px 6px;border-radius:5px">'
        '********</span>'
        '<button type="button" id="pwd-toggle" style="background:none;border:none;color:#9a9aa2;cursor:pointer;font-size:18px;padding:2px 6px;vertical-align:middle;width:auto;margin:0" onclick="'
        "var s=document.getElementById('pwd-display');"
        "if(s.dataset.shown){s.textContent='********';s.dataset.shown='';this.textContent='👁';}"
        "else{s.textContent=s.dataset.pwd;s.dataset.shown='1';this.textContent='🙈';}"
        '">👁</button></p>'
        '<h2 style="margin-top:24px">Guarda este enlace (opcional)</h2>'
        '<p class="muted">Atajo para entrar sin teclear la contraseña. Guárdalo en favoritos del móvil:</p>'
        f'<pre id="login-url">{_html.escape(login_url)}</pre>'
        '<button type="button" onclick="navigator.clipboard.writeText('
        "document.getElementById('login-url').innerText);this.innerText='Copiado ✓'"
        '">Copiar enlace</button>'
        '<a href="/"><button type="button" class="secondary" style="margin-top:20px">← Volver al panel</button></a>'
    )
    resp = HTMLResponse(_login_render_page("Listo", None, body))
    # Keep the current browser logged in with the new password.
    _set_auth_cookie(resp, pwd, request)
    return resp



@mcp.tool
def get_cached_snapshot() -> dict[str, Any]:
    """Última foto cacheada del día actual, con métricas normalizadas y raw_sources."""
    with CACHE_LOCK:
        snapshot = deepcopy(CACHE["snapshot"])
        metrics = {}
        if isinstance(snapshot, dict):
            metrics = snapshot.get("metrics") or {}

        return {
            "status": CACHE["status"],
            "last_refresh": CACHE["last_refresh"],
            "last_refresh_local": _isoish_to_local(CACHE["last_refresh"]),
            "last_error": CACHE["last_error"],
            "snapshot_obtenido_local": _isoish_to_local(snapshot.get("fetched_at")) if isinstance(snapshot, dict) else None,
            "datos_hasta_local": metrics.get("datos_hasta_local") if isinstance(metrics, dict) else None,
            "ultima_sincronizacion_conector_local": _isoish_to_local(CACHE["last_refresh"]),
            "snapshot": snapshot,
        }


@mcp.tool
def refresh_snapshot() -> dict[str, Any]:
    """Fuerza una actualización inmediata desde Garmin."""
    return _refresh_cache_sync()


@mcp.tool
def get_day_snapshot(target_date: str | None = None) -> dict[str, Any]:
    """Foto completa de un día concreto (YYYY-MM-DD)."""
    return _collect_day_snapshot(_parse_date(target_date), include_recent_activities=False)


@mcp.tool
def get_raw_sources(target_date: str | None = None, include_recent_activities: bool = True) -> dict[str, Any]:
    """Devuelve los payloads crudos que ha devuelto Garmin para un día."""
    snapshot = _collect_day_snapshot(_parse_date(target_date), include_recent_activities=include_recent_activities)
    return {
        "date": snapshot["date"],
        "fetched_at": snapshot["fetched_at"],
        "raw_sources": snapshot["raw_sources"],
        "source_errors": snapshot["source_errors"],
    }


@mcp.tool
def get_primary_device_info(target_date: str | None = None) -> dict[str, Any]:
    """Devuelve el dispositivo principal detectado y, si existe, su configuración."""
    snapshot = _collect_day_snapshot(_parse_date(target_date), include_recent_activities=False)
    raw = snapshot["raw_sources"]
    return {
        "date": snapshot["date"],
        "primary_device_info_raw": raw.get("primary_device_info_raw"),
        "devices_raw": raw.get("devices_raw"),
        "device_settings_raw": raw.get("device_settings_raw"),
        "source_errors": snapshot["source_errors"],
    }


@mcp.tool
def get_recent_activities(limit: int = 100) -> list[dict[str, Any]]:
    """Actividades recientes normalizadas. Por defecto hasta 100.
    Usa limit=-1 para obtener TODAS las actividades (historico completo desde 2016).
    Advertencia: obtener todo puede tardar varios minutos."""
    if limit < 0:
        limit = 9999
    limit = max(1, min(200, int(limit)))
    with FETCH_LOCK:
        api = _get_api()
        activities, err = _optional_call_first(api, ("get_activities",), 0, limit)
        if activities is None:
            raise RuntimeError(err or "No pude leer las actividades recientes")
        return [_normalize_activity(a) for a in activities[:limit] if isinstance(a, dict)]


@mcp.tool
def get_activity_fit_download(activity_id: str) -> str:
    """Link de descarga del .fit/.zip de una actividad.
    Solo decí "dame el fit de [nombre o ID]" y te da el link para descargar.
    Ejemplo: get_activity_fit_download("22621731390")
    Returns clickable URL."""
    base = SELF_PUBLIC_URL or RAILWAY_FALLBACK_URL
    if base:
        return f"👉 Descarga el .fit aquí: {base}/download/{activity_id}"
    return f"Ruta de descarga: /download/{activity_id} (añade el dominio público de tu servidor)"


@mcp.tool
def get_window_rollup(days: int = 7) -> list[dict[str, Any]]:
    """Rollup de varios días hacia atrás."""
    days = max(1, min(7, int(days)))
    end = _today_local()
    results = []
    for offset in range(days - 1, -1, -1):
        target = (end - timedelta(days=offset)).isoformat()
        results.append(_collect_day_snapshot(target, include_recent_activities=False))
        time.sleep(0.4)
    return results


AUTO_SYNC_TOKENS = os.getenv("AUTO_SYNC_TOKENS", "0").lower() in {"1", "true", "yes"}
AUTO_SYNC_INTERVAL_SECONDS = max(3600, int(os.getenv("AUTO_SYNC_INTERVAL_SECONDS", "43200")))


def _extract_oauth1_signature(tokens_text: str) -> str | None:
    """Return a stable identifier for the OAuth1 portion, to detect master-token rotations."""
    try:
        parsed = json.loads(tokens_text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    # garth stores oauth1_token as a base64 string or as a nested object with oauth_token/oauth_token_secret.
    oauth1 = parsed.get("oauth1_token")
    if isinstance(oauth1, str):
        return oauth1
    if isinstance(oauth1, dict):
        token = oauth1.get("oauth_token") or ""
        secret = oauth1.get("oauth_token_secret") or ""
        if token or secret:
            return f"{token}:{secret}"
    return None


def _auto_sync_tokens_loop() -> None:
    """Detect rotations of the OAuth1 master token and push them to Railway."""
    last_synced_signature: str | None = _extract_oauth1_signature(GARMIN_TOKENS_JSON) if GARMIN_TOKENS_JSON else None
    while True:
        try:
            time.sleep(AUTO_SYNC_INTERVAL_SECONDS)
            if not TOKEN_FILE.exists():
                continue
            disk_text = TOKEN_FILE.read_text(encoding="utf-8")
            disk_sig = _extract_oauth1_signature(disk_text)
            if not disk_sig or disk_sig == last_synced_signature:
                continue
            if not (RAILWAY_API_TOKEN and RAILWAY_PROJECT_ID and RAILWAY_ENVIRONMENT_ID and RAILWAY_SERVICE_ID):
                continue
            _update_railway_variable("GARMIN_TOKENS_JSON", disk_text)
            last_synced_signature = disk_sig
        except Exception:
            # Never crash the loop; we'll retry on the next interval.
            continue


class _MCPHitTracker:
    """Starlette ASGI middleware that records the last hit to /mcp* paths."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            path = scope.get("path", "")
            if path == "/mcp" or path.startswith("/mcp/"):
                global _LAST_MCP_HIT, _LAST_MCP_CLIENT
                with _LAST_MCP_HIT_LOCK:
                    _LAST_MCP_HIT = time.time()
                    headers = dict(scope.get("headers", []))
                    ua = headers.get(b"user-agent", b"").decode("utf-8", errors="replace")
                    if ua:
                        _LAST_MCP_CLIENT = ua
        await self.app(scope, receive, send)


def _run_server() -> None:
    TOKEN_DIR.mkdir(parents=True, exist_ok=True)
    thread = threading.Thread(target=_background_refresh_loop, daemon=True)
    thread.start()
    if AUTO_SYNC_TOKENS:
        sync_thread = threading.Thread(target=_auto_sync_tokens_loop, daemon=True, name="auto-sync-tokens")
        sync_thread.start()

    # First-run banner so the user finds the setup wizard quickly from Railway logs.
    if _is_first_run():
        print("=" * 60, flush=True)
        print("Garmin Coach MCP — PRIMER ARRANQUE", flush=True)
        print("Abre la URL pública de tu servicio en el navegador y pulsa", flush=True)
        print("'Conectar' para configurar tu cuenta de Garmin.", flush=True)
        print("=" * 60, flush=True)

    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=PORT,
        middleware=[
            Middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]),
            Middleware(_MCPHitTracker),
        ],
    )


# === BEGIN GARMIN METRICS PATCH ===

_GARMIN_PATCH_STRESS_LABEL_ES = {
    "REST": "Descanso",
    "LOW": "Bajo",
    "MEDIUM": "Medio",
    "HIGH": "Alto",
    "BALANCED": "Equilibrado",
}

_GARMIN_PATCH_HRV_STATUS_ES = {
    "BALANCED": "Equilibrado",
    "UNBALANCED": "Desequilibrado",
    "LOW": "Bajo",
    "POOR": "Bajo",
}

_GARMIN_PATCH_TRAINING_READINESS_STATUS_ES = {
    "LOW": "Bajo",
    "MODERATE": "Moderada",
    "HIGH": "Alto",
}

_GARMIN_PATCH_TRAINING_READINESS_MESSAGE_ES = {
    "WORKING_HARD": "Entrenando duro",
    "BALANCE_YOUR_TRAINING_LOAD": "Equilibra tu carga de entrenamiento",
}

_GARMIN_PATCH_ACUTE_LOAD_STATUS_ES = {
    "OPTIMAL": "Óptimo",
    "LOW": "Baja",
    "HIGH": "Alta",
}


def _garmin_patch_first_non_none(*values):
    for v in values:
        if v is not None:
            return v
    return None


def _garmin_patch_put(metrics, key, value):
    if value is not None:
        metrics[key] = value


def _garmin_patch_minutes(seconds):
    if seconds is None:
        return None
    try:
        return int(round(float(seconds) / 60.0))
    except Exception:
        return None


def _garmin_patch_pick_training_readiness(raw_value):
    if isinstance(raw_value, dict):
        entries = [raw_value]
    elif isinstance(raw_value, list):
        entries = [x for x in raw_value if isinstance(x, dict)]
    else:
        entries = []

    if not entries:
        return None

    def rank(entry):
        ts = str(entry.get("timestampLocal") or entry.get("timestamp") or "")
        return (
            1 if entry.get("validSleep") else 0,
            1 if entry.get("inputContext") == "UPDATE_REALTIME_VARIABLES" else 0,
            ts,
        )

    return sorted(entries, key=rank, reverse=True)[0]


_GARMIN_PATCH_ORIGINAL_COLLECT_DAY_SNAPSHOT = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _GARMIN_PATCH_ORIGINAL_COLLECT_DAY_SNAPSHOT(*args, **kwargs)

    raw = snap.get("raw_sources") or {}
    metrics = snap.get("metrics") or {}
    snap["metrics"] = metrics

    summary = raw.get("summary_raw") or {}
    heart = raw.get("heart_raw") or {}
    sleep = raw.get("sleep_raw") or {}
    stress = raw.get("stress_raw") or {}
    hrv = raw.get("hrv_raw") or {}
    training_readiness = _garmin_patch_pick_training_readiness(raw.get("training_readiness_raw"))
    training_status = raw.get("training_status_raw") or {}
    user_profile = raw.get("user_profile_raw") or {}

    _garmin_patch_put(metrics, "body_battery_current", summary.get("bodyBatteryMostRecentValue"))
    _garmin_patch_put(metrics, "body_battery_max", summary.get("bodyBatteryHighestValue"))
    _garmin_patch_put(metrics, "body_battery_min", summary.get("bodyBatteryLowestValue"))

    sleep_dto = sleep.get("dailySleepDTO") or {}
    sleep_seconds = _garmin_patch_first_non_none(
        sleep_dto.get("sleepTimeSeconds"),
        summary.get("sleepingSeconds"),
    )
    _garmin_patch_put(metrics, "sleep_duration_seconds", sleep_seconds)
    _garmin_patch_put(metrics, "sleep_hours", round(sleep_seconds / 3600, 1) if sleep_seconds is not None else None)
    _garmin_patch_put(metrics, "sleep_score", ((sleep_dto.get("sleepScores") or {}).get("overall") or {}).get("value"))
    _garmin_patch_put(metrics, "sleep_deep_min", _garmin_patch_minutes(sleep_dto.get("deepSleepSeconds")))
    _garmin_patch_put(metrics, "sleep_rem_min", _garmin_patch_minutes(sleep_dto.get("remSleepSeconds")))
    _garmin_patch_put(metrics, "sleep_light_min", _garmin_patch_minutes(sleep_dto.get("lightSleepSeconds")))
    _garmin_patch_put(metrics, "sleep_awake_min", _garmin_patch_minutes(sleep_dto.get("awakeSleepSeconds")))

    _garmin_patch_put(
        metrics,
        "resting_heart_rate",
        _garmin_patch_first_non_none(
            heart.get("restingHeartRate"),
            summary.get("restingHeartRate"),
            sleep.get("restingHeartRate"),
        ),
    )
    _garmin_patch_put(
        metrics,
        "resting_heart_rate_7d_avg",
        _garmin_patch_first_non_none(
            heart.get("lastSevenDaysAvgRestingHeartRate"),
            summary.get("lastSevenDaysAvgRestingHeartRate"),
        ),
    )

    stress_label = _garmin_patch_first_non_none(
        summary.get("stressQualifier"),
        stress.get("stressQualifier"),
    )
    _garmin_patch_put(metrics, "stress_avg", _garmin_patch_first_non_none(summary.get("averageStressLevel"), stress.get("avgStressLevel")))
    _garmin_patch_put(metrics, "stress_max", _garmin_patch_first_non_none(summary.get("maxStressLevel"), stress.get("maxStressLevel")))
    _garmin_patch_put(metrics, "stress_label", stress_label)
    if stress_label is not None:
        metrics["stress_label_es"] = _GARMIN_PATCH_STRESS_LABEL_ES.get(stress_label, metrics.get("stress_label_es"))

    hrv_summary = hrv.get("hrvSummary") or {}
    hrv_baseline = hrv_summary.get("baseline") or {}
    hrv_status = hrv_summary.get("status")
    _garmin_patch_put(metrics, "hrv_last_night", hrv_summary.get("lastNightAvg"))
    _garmin_patch_put(metrics, "hrv_weekly_avg", hrv_summary.get("weeklyAvg"))
    _garmin_patch_put(metrics, "hrv_status", hrv_status)
    _garmin_patch_put(metrics, "hrv_baseline_low", hrv_baseline.get("balancedLow"))
    _garmin_patch_put(metrics, "hrv_baseline_high", hrv_baseline.get("balancedUpper"))
    _garmin_patch_put(metrics, "hrv_last_night_5min_high", hrv_summary.get("lastNight5MinHigh"))
    if hrv_status is not None:
        metrics["hrv_status_es"] = _GARMIN_PATCH_HRV_STATUS_ES.get(hrv_status, metrics.get("hrv_status_es"))

    if training_readiness:
        tr_status = training_readiness.get("level")
        tr_message = training_readiness.get("feedbackShort")
        _garmin_patch_put(metrics, "training_readiness_score", training_readiness.get("score"))
        _garmin_patch_put(metrics, "training_readiness_status", tr_status)
        _garmin_patch_put(metrics, "training_readiness_message", tr_message)
        _garmin_patch_put(metrics, "training_readiness_recovery_time", training_readiness.get("recoveryTime"))
        _garmin_patch_put(metrics, "training_readiness_input_context", training_readiness.get("inputContext"))
        if tr_status is not None:
            metrics["training_readiness_status_es"] = _GARMIN_PATCH_TRAINING_READINESS_STATUS_ES.get(
                tr_status,
                metrics.get("training_readiness_status_es"),
            )
        if tr_message is not None:
            metrics["training_readiness_message_es"] = _GARMIN_PATCH_TRAINING_READINESS_MESSAGE_ES.get(
                tr_message,
                metrics.get("training_readiness_message_es"),
            )

    latest_status_data = (((training_status.get("mostRecentTrainingStatus") or {}).get("latestTrainingStatusData")) or {})
    acute = None
    if isinstance(latest_status_data, dict):
        for device_data in latest_status_data.values():
            if isinstance(device_data, dict):
                acute = device_data.get("acuteTrainingLoadDTO")
                if acute:
                    break

    acute_status = None
    if acute:
        acute_status = acute.get("acwrStatus")
        _garmin_patch_put(metrics, "acute_load", acute.get("dailyTrainingLoadAcute"))
        _garmin_patch_put(metrics, "acute_load_ratio", acute.get("dailyAcuteChronicWorkloadRatio"))
        _garmin_patch_put(metrics, "acute_load_status", acute_status)
        if acute_status is not None:
            metrics["acute_load_status_es"] = _GARMIN_PATCH_ACUTE_LOAD_STATUS_ES.get(
                acute_status,
                metrics.get("acute_load_status_es"),
            )

    _garmin_patch_put(metrics, "steps", summary.get("totalSteps"))
    _garmin_patch_put(metrics, "steps_goal", summary.get("dailyStepGoal"))

    vo2_block = ((training_status.get("mostRecentVO2Max") or {}).get("generic")) or {}
    profile_data = (user_profile.get("userData") or {})

    # Fitness age (Edad Física) – puede venir de fitness_age_raw o de vo2_block
    fitness_age_raw = raw.get("fitness_age_raw") or {}
    fitness_age_val = (
        vo2_block.get("fitnessAge")
        or (fitness_age_raw.get("fitnessAge") if isinstance(fitness_age_raw, dict) else None)
        or (fitness_age_raw.get("value") if isinstance(fitness_age_raw, dict) else None)
    )
    if fitness_age_val is not None:
        _garmin_patch_put(metrics, "fitness_age", fitness_age_val)

    _garmin_patch_put(
        metrics,
        "vo2max",
        _garmin_patch_first_non_none(
            vo2_block.get("vo2MaxPreciseValue"),
            vo2_block.get("vo2MaxValue"),
            profile_data.get("vo2MaxRunning"),
        ),
    )

    # VO2 max label (maxMetCategory: 0=Deficiente,1=Bajo,2=Aceptable,3=Bueno,4=Excelente,5=Superior)
    _VO2MAX_CAT_ES = {0: "Deficiente", 1: "Bajo", 2: "Aceptable", 3: "Bueno", 4: "Excelente", 5: "Superior"}
    vo2_cat = vo2_block.get("maxMetCategory")
    if vo2_cat is not None:
        _garmin_patch_put(metrics, "vo2max_label", _VO2MAX_CAT_ES.get(vo2_cat))

    # Respiración
    respiration = raw.get("respiration_raw") or {}
    _garmin_patch_put(metrics, "respiration_waking_avg", respiration.get("avgWakingRespirationValue"))
    _garmin_patch_put(metrics, "respiration_sleep_avg", respiration.get("avgSleepRespirationValue"))
    _garmin_patch_put(metrics, "respiration_min", respiration.get("lowestRespirationValue"))
    _garmin_patch_put(metrics, "respiration_max", respiration.get("highestRespirationValue"))

    # SpO2
    spo2 = raw.get("spo2_raw") or {}
    if isinstance(spo2, dict):
        _garmin_patch_put(metrics, "spo2_latest", spo2.get("latestSpO2"))
        _garmin_patch_put(metrics, "spo2_avg_day", spo2.get("averageSpO2"))
        _garmin_patch_put(metrics, "spo2_avg_sleep", spo2.get("avgSleepSpO2"))
        _garmin_patch_put(metrics, "spo2_min", spo2.get("lowestSpO2"))
        _garmin_patch_put(metrics, "spo2_7d_avg", spo2.get("lastSevenDaysAvgSpO2"))

    return snap

# === END GARMIN METRICS PATCH ===

# === GARMIN_ES_TRANSLATIONS_PATCH_START ===
_GARMIN_STATUS_ES_GENERIC = {
    "BALANCED": "Equilibrado",
    "LOW": "Bajo",
    "MODERATE": "Moderada",
    "HIGH": "Alto",
    "OPTIMAL": "Óptimo",
    "POOR": "Deficiente",
    "UNBALANCED": "Desequilibrado",
    "NORMAL": "Normal",
}

_GARMIN_STATUS_ES_BY_FIELD = {
    "stress_label": {
        "BALANCED": "Equilibrado",
        "LOW": "Bajo",
        "MODERATE": "Moderada",
        "HIGH": "Alto",
    },
    "hrv_status": {
        "BALANCED": "Equilibrada",
        "LOW": "Baja",
        "MODERATE": "Moderada",
        "HIGH": "Alta",
    },
    "training_readiness_status": {
        "BALANCED": "Equilibrada",
        "LOW": "Baja",
        "MODERATE": "Moderada",
        "HIGH": "Alta",
    },
    "acute_load_status": {
        "OPTIMAL": "Óptima",
        "LOW": "Baja",
        "MODERATE": "Moderada",
        "HIGH": "Alta",
        "BALANCED": "Equilibrada",
        "POOR": "Deficiente",
        "UNBALANCED": "Desequilibrada",
    },
}

_GARMIN_TRAINING_READINESS_MESSAGE_ES = {
    "WORKING_HARD": "Entrenando duro",
    "BALANCE_YOUR_TRAINING_LOAD": "Equilibra tu carga de entrenamiento",
    "READY_TO_TRAIN": "Listo para entrenar",
    "RECOVERING": "Recuperando",
    "WELL_RECOVERED": "Bien recuperado",
    "FATIGUED": "Fatigado",
}

_GARMIN_TRAINING_STATUS_ES = {
    "PRODUCTIVE": "Productivo",
    "MAINTAINING": "Mantenimiento",
    "RECOVERY": "Recuperación",
    "PEAKING": "Pico de forma",
    "UNPRODUCTIVE": "No productivo",
    "OVERREACHING": "Sobrecarga",
    "DETRAINING": "Desentrenamiento",
    "NO_STATUS": "Sin estado",
}

def _translate_metric_status_es(field_name, value):
    if not value or not isinstance(value, str):
        return None
    field_map = _GARMIN_STATUS_ES_BY_FIELD.get(field_name) or {}
    return field_map.get(value) or _GARMIN_STATUS_ES_GENERIC.get(value)

def _translate_training_readiness_message_es(value):
    if not value or not isinstance(value, str):
        return None
    return _GARMIN_TRAINING_READINESS_MESSAGE_ES.get(value)

def _translate_training_status_es(value):
    if not value or not isinstance(value, str):
        return None
    base = value.split("_", 1)[0]
    return _GARMIN_TRAINING_STATUS_ES.get(base)

def _extract_training_status_code(raw):
    if not isinstance(raw, dict):
        return None

    latest = ((raw.get("mostRecentTrainingStatus") or {}).get("latestTrainingStatusData") or {})
    if not isinstance(latest, dict) or not latest:
        return None

    entry = None
    for v in latest.values():
        if isinstance(v, dict) and v.get("primaryTrainingDevice"):
            entry = v
            break

    if entry is None:
        entry = next((v for v in latest.values() if isinstance(v, dict)), None)

    if not isinstance(entry, dict):
        return None

    phrase = entry.get("trainingStatusFeedbackPhrase")
    if isinstance(phrase, str) and phrase:
        return phrase.split("_", 1)[0]

    return None

if "_collect_day_snapshot" in globals():
    _GARMIN_COACH_ORIGINAL_COLLECT_DAY_SNAPSHOT = _collect_day_snapshot

    def _collect_day_snapshot(*args, **kwargs):
        snap = _GARMIN_COACH_ORIGINAL_COLLECT_DAY_SNAPSHOT(*args, **kwargs)
        if not isinstance(snap, dict):
            return snap

        metrics = snap.setdefault("metrics", {})
        raw = snap.get("raw_sources") or {}

        for key_en, key_es in (
            ("stress_label", "stress_label_es"),
            ("hrv_status", "hrv_status_es"),
            ("acute_load_status", "acute_load_status_es"),
            ("training_readiness_status", "training_readiness_status_es"),
        ):
            translated = _translate_metric_status_es(key_en, metrics.get(key_en))
            if translated:
                metrics[key_es] = translated

        translated_msg = _translate_training_readiness_message_es(
            metrics.get("training_readiness_message")
        )
        if translated_msg:
            metrics["training_readiness_message_es"] = translated_msg

        training_status = metrics.get("training_status") or _extract_training_status_code(
            raw.get("training_status_raw")
        )
        if training_status:
            metrics["training_status"] = training_status
            translated_training_status = _translate_training_status_es(training_status)
            if translated_training_status:
                metrics["training_status_es"] = translated_training_status

        return snap
# === GARMIN_ES_TRANSLATIONS_PATCH_END ===

# ==== ES_FINAL_TRANSLATIONS_PATCH_START ====

_ES_STATUS_MAP = {
    "BALANCED": "Equilibrado",
    "LOW": "Bajo",
    "MODERATE": "Moderada",
    "HIGH": "Alto",
    "OPTIMAL": "Óptimo",
    "PRODUCTIVE": "Productivo",
    "RECOVERY": "Recuperación",
    "STRAINED": "Sobrecarga",
    "OVERREACHING": "Exceso de carga",
    "DETRAINING": "Desentrenamiento",
    "MAINTAINING": "Mantenimiento",
    "PEAKING": "Pico de forma",
}

_ES_MESSAGE_MAP = {
    "WORKING_HARD": "Entrenando duro",
    "BALANCE_YOUR_TRAINING_LOAD": "Equilibra tu carga de entrenamiento",
}

ES_FIELD_LABELS = {
    "body_battery_current": "Batería corporal actual",
    "body_battery_max": "Batería corporal máxima",
    "body_battery_min": "Batería corporal mínima",
    "body_battery_charged": "Batería corporal cargada",
    "body_battery_drained": "Batería corporal drenada",
    "body_battery_status": "Estado de la batería corporal",
    "sleep_duration_seconds": "Duración del sueño",
    "sleep_hours": "Horas de sueño",
    "sleep_score": "Puntuación de sueño",
    "sleep_deep_min": "Sueño profundo",
    "sleep_rem_min": "Sueño REM",
    "sleep_light_min": "Sueño ligero",
    "sleep_awake_min": "Tiempo despierto",
    "resting_heart_rate": "FC en reposo",
    "resting_heart_rate_7d_avg": "FC en reposo media de 7 días",
    "stress_avg": "Estrés medio",
    "stress_max": "Estrés máximo",
    "stress_label": "Estado del estrés",
    "hrv_last_night": "VFC nocturna",
    "hrv_weekly_avg": "VFC media semanal",
    "hrv_status": "Estado de la VFC",
    "hrv_baseline_low": "Límite inferior equilibrado de la VFC",
    "hrv_baseline_high": "Límite superior equilibrado de la VFC",
    "hrv_last_night_5min_high": "Máximo nocturno de VFC en 5 min",
    "training_readiness_score": "Preparación para entrenar",
    "training_readiness_status": "Estado de preparación para entrenar",
    "training_readiness_message": "Mensaje de preparación para entrenar",
    "training_readiness_recovery_time": "Recuperación restante",
    "training_readiness_input_context": "Contexto de preparación para entrenar",
    "acute_load": "Carga aguda",
    "acute_load_ratio": "Ratio carga aguda/crónica",
    "acute_load_status": "Estado de la carga aguda",
    "steps": "Pasos",
    "steps_goal": "Objetivo de pasos",
    "vo2max": "VO2max",
}

ES_TERM_LABELS = {
    "hr": "FC",
    "rhr": "FC en reposo",
    "hrv": "VFC",
    "vo2max": "VO2max",
    "spo2": "SpO2",
    "rem": "REM",
    "body_battery": "Batería corporal",
}

def _translate_status_es(value):
    if value is None:
        return None
    return _ES_STATUS_MAP.get(str(value).strip().upper(), value)

def _translate_message_es(value):
    if value is None:
        return None
    return _ES_MESSAGE_MAP.get(str(value).strip().upper(), value)

try:
    _collect_day_snapshot_original_es_patch
except NameError:
    _collect_day_snapshot_original_es_patch = _collect_day_snapshot

def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_es_patch(*args, **kwargs)
    metrics = snap.get("metrics") or {}

    metrics["stress_label_es"] = _translate_status_es(metrics.get("stress_label"))
    metrics["hrv_status_es"] = _translate_status_es(metrics.get("hrv_status"))
    metrics["training_readiness_status_es"] = _translate_status_es(metrics.get("training_readiness_status"))
    metrics["training_readiness_message_es"] = _translate_message_es(metrics.get("training_readiness_message"))
    metrics["acute_load_status_es"] = _translate_status_es(metrics.get("acute_load_status"))

    snap["metrics"] = metrics
    return snap

# ==== ES_FINAL_TRANSLATIONS_PATCH_END ====

# === CANONICAL_ES_TRANSLATIONS_START ===
_FINAL_STATUS_ES = {
    "BALANCED": "Equilibrado",
    "UNBALANCED": "Desequilibrado",
    "LOW": "Bajo",
    "MODERATE": "Moderada",
    "HIGH": "Alto",
    "VERY_HIGH": "Muy alto",
    "OPTIMAL": "Óptimo",
    "PRODUCTIVE": "Productivo",
    "RECOVERY": "Recuperación",
    "UNPRODUCTIVE": "No productivo",
    "PEAK": "Pico",
    "MAINTAINING": "Mantenimiento",
    "OVERREACHING": "Exceso de carga",
}

_FINAL_MESSAGE_ES = {
    "WORKING_HARD": "Entrenando duro",
    "BALANCE_YOUR_TRAINING_LOAD": "Equilibra tu carga de entrenamiento",
    "UNKNOWN": "Desconocido",
    "PRODUCTIVE": "Productivo",
    "RECOVERY": "Recuperación",
    "UNPRODUCTIVE": "No productivo",
    "OVERREACHING": "Exceso de carga",
}

def _translate_status_es(value):
    if value is None:
        return None
    value = str(value).strip().upper()
    return _FINAL_STATUS_ES.get(value, value)

def _translate_message_es(value):
    if value is None:
        return None
    value = str(value).strip().upper()
    return _FINAL_MESSAGE_ES.get(value, value)

try:
    _collect_day_snapshot_original_es_final
except NameError:
    _collect_day_snapshot_original_es_final = _collect_day_snapshot

def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_es_final(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})

    metrics["stress_label_es"] = _translate_status_es(metrics.get("stress_label"))
    metrics["hrv_status_es"] = _translate_status_es(metrics.get("hrv_status"))
    metrics["training_readiness_status_es"] = _translate_status_es(metrics.get("training_readiness_status"))
    metrics["training_readiness_message_es"] = _translate_message_es(metrics.get("training_readiness_message"))
    metrics["acute_load_status_es"] = _translate_status_es(metrics.get("acute_load_status"))

    return snap
# === CANONICAL_ES_TRANSLATIONS_END ===


# === TRAINING READINESS RECOVERY GUARDRAILS START ===
_RECOVERY_STATE_ES = {
    "fresh": "Fresco",
    "estimated_from_last_activity": "Estimado desde la última actividad",
    "stale": "Desactualizado",
    "missing_timestamp": "Sin marca temporal",
    "missing": "Sin datos",
}


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except Exception:
        return None


def _parse_garmin_datetime(value: Any) -> datetime | None:
    if value is None:
        return None

    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            ts = float(value)
            if ts > 1_000_000_000_000:
                ts /= 1000.0
            dt = datetime.fromtimestamp(ts, tz=APP_TIMEZONE)
        except Exception:
            return None
    else:
        raw = str(value).strip()
        if not raw:
            return None

        candidates = [raw]
        if " " in raw and "T" not in raw:
            candidates.append(raw.replace(" ", "T", 1))

        dt = None
        for candidate in candidates:
            normalized = candidate
            if normalized.endswith("Z"):
                normalized = normalized[:-1] + "+00:00"
            try:
                dt = datetime.fromisoformat(normalized)
                break
            except ValueError:
                continue

        if dt is None:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M"):
                try:
                    dt = datetime.strptime(raw, fmt)
                    break
                except ValueError:
                    continue

        if dt is None:
            return None

    if dt.tzinfo is None:
        return dt.replace(tzinfo=APP_TIMEZONE)
    return dt.astimezone(APP_TIMEZONE)


def _extract_latest_activity_end_local(raw_sources: Any) -> datetime | None:
    if not isinstance(raw_sources, dict):
        return None

    latest = None
    for key in ("recent_activities_raw", "activities_for_date_raw"):
        activities = raw_sources.get(key)
        if not isinstance(activities, list):
            continue

        for activity in activities:
            if not isinstance(activity, dict):
                continue

            start_dt = _parse_garmin_datetime(
                activity.get("endTimeLocal")
                or activity.get("stopTimeLocal")
                or activity.get("startTimeLocal")
                or activity.get("startTimeGMT")
                or activity.get("beginTimestamp")
            )
            if start_dt is None:
                continue

            end_dt = _parse_garmin_datetime(activity.get("endTimeLocal") or activity.get("stopTimeLocal"))
            if end_dt is None:
                duration_seconds = _safe_float(activity.get("duration"))
                if duration_seconds is not None:
                    end_dt = start_dt + timedelta(seconds=duration_seconds)
                else:
                    end_dt = start_dt

            if latest is None or end_dt > latest:
                latest = end_dt

    return latest


def _extract_recovery_value(entry: dict[str, Any]) -> tuple[float | None, str | None, str | None]:
    for key, unit in (
        ("recoveryMinutes", "minutes"),
        ("recoveryTimeMinutes", "minutes"),
        ("recoveryMin", "minutes"),
        ("recoveryHours", "hours"),
        ("recoveryTime", "hours_assumed"),
    ):
        value = _safe_float(entry.get(key))
        if value is not None:
            return value, unit, key
    return None, None, None


def _build_recovery_metrics(entry: Any, raw_sources: Any) -> dict[str, Any]:
    base_result: dict[str, Any] = {
        "training_readiness_recovery_time_raw": None,
        "training_readiness_recovery_time_raw_key": None,
        "training_readiness_recovery_time_unit": None,
        "training_readiness_recovery_time_unit_is_assumed": False,
        "training_readiness_recovery_reference_source": None,
        "training_readiness_recovery_reference_local": None,
        "training_readiness_recovery_age_minutes": None,
        "training_readiness_recovery_state": "missing",
        "training_readiness_recovery_state_es": _RECOVERY_STATE_ES.get("missing"),
        "training_readiness_recovery_is_stale": True,
        "training_readiness_recovery_minutes_remaining": None,
        "training_readiness_recovery_hours_remaining": None,
        "training_readiness_recovery_time": None,
        "training_readiness_recovery_safe_text": "Sin datos de recuperación",
        "training_readiness_recovery_answer_for_llm": "Sin datos de recuperación en este snapshot",
    }

    if not isinstance(entry, dict):
        return base_result

    raw_value, unit, raw_key = _extract_recovery_value(entry)
    reference_dt = _parse_garmin_datetime(entry.get("timestampLocal") or entry.get("timestamp"))
    reference_source = "training_readiness_timestamp"
    if reference_dt is None:
        reference_dt = _extract_latest_activity_end_local(raw_sources)
        if reference_dt is not None:
            reference_source = "last_activity_end"

    result: dict[str, Any] = {
        "training_readiness_recovery_time_raw": raw_value,
        "training_readiness_recovery_time_raw_key": raw_key,
        "training_readiness_recovery_time_unit": unit,
        "training_readiness_recovery_time_unit_is_assumed": unit == "hours_assumed",
        "training_readiness_recovery_reference_source": reference_source if reference_dt is not None else None,
        "training_readiness_recovery_reference_local": reference_dt.isoformat() if reference_dt is not None else None,
        "training_readiness_recovery_age_minutes": None,
        "training_readiness_recovery_state": "missing",
        "training_readiness_recovery_state_es": _RECOVERY_STATE_ES.get("missing"),
        "training_readiness_recovery_is_stale": True,
        "training_readiness_recovery_minutes_remaining": None,
        "training_readiness_recovery_hours_remaining": None,
        "training_readiness_recovery_time": None,
        "training_readiness_recovery_safe_text": "Sin datos de recuperación",
        "training_readiness_recovery_answer_for_llm": "Sin datos de recuperación en este snapshot",
    }

    if raw_value is None:
        state = "missing"
        age_minutes = None
    elif reference_dt is None:
        state = "missing_timestamp"
        age_minutes = None
    else:
        age_minutes = max(0, int((_now_local() - reference_dt).total_seconds() // 60))
        crossed_local_day = reference_dt.date() < _today_local()
        is_stale = age_minutes > RECOVERY_MAX_FRESH_MINUTES or (crossed_local_day and age_minutes > RECOVERY_CROSS_DAY_STALE_MINUTES)
        if is_stale:
            state = "stale"
        elif reference_source == "last_activity_end":
            state = "estimated_from_last_activity"
        else:
            state = "fresh"

    result["training_readiness_recovery_age_minutes"] = age_minutes
    result["training_readiness_recovery_state"] = state
    result["training_readiness_recovery_state_es"] = _RECOVERY_STATE_ES.get(state, state)
    result["training_readiness_recovery_is_stale"] = state in {"stale", "missing", "missing_timestamp"}

    if raw_value is None or state in {"stale", "missing", "missing_timestamp"} or unit is None:
        result.setdefault("training_readiness_recovery_minutes_remaining", None)
        result.setdefault("training_readiness_recovery_hours_remaining", None)
        result["training_readiness_recovery_time"] = 0 if raw_value == 0 else None

        if state == "stale":
            result["training_readiness_recovery_safe_text"] = "Dato de recuperación desactualizado; no extrapolar"
        elif state == "missing_timestamp":
            result["training_readiness_recovery_safe_text"] = "Sin marca temporal; no extrapolar"
        else:
            result["training_readiness_recovery_safe_text"] = "Sin datos de recuperación"

        result["training_readiness_recovery_answer_for_llm"] = result["training_readiness_recovery_safe_text"]
        return result

    if unit == "minutes":
        base_minutes = raw_value
    else:
        base_minutes = raw_value * 60.0

    remaining_minutes = max(0, int(round(base_minutes - float(age_minutes or 0))))
    remaining_hours = round(remaining_minutes / 60.0, 1)
    result["training_readiness_recovery_minutes_remaining"] = remaining_minutes
    result["training_readiness_recovery_hours_remaining"] = remaining_hours
    result["training_readiness_recovery_time"] = int((remaining_minutes + 59) // 60) if unit in {"hours", "hours_assumed"} else remaining_minutes

    if state == "fresh":
        if remaining_minutes == 0:
            result["training_readiness_recovery_safe_text"] = "0 min restantes"
        elif remaining_minutes < 60:
            result["training_readiness_recovery_safe_text"] = f"{remaining_minutes} min restantes"
        else:
            result["training_readiness_recovery_safe_text"] = f"{remaining_hours} h restantes"
    elif state == "estimated_from_last_activity":
        if remaining_minutes == 0:
            result["training_readiness_recovery_safe_text"] = "Estimación: 0 min restantes"
        elif remaining_minutes < 60:
            result["training_readiness_recovery_safe_text"] = f"Estimación: {remaining_minutes} min restantes"
        else:
            result["training_readiness_recovery_safe_text"] = f"Estimación: {remaining_hours} h restantes"
    elif state == "stale":
        result["training_readiness_recovery_safe_text"] = "Dato de recuperación desactualizado; no extrapolar"
    elif state == "missing_timestamp":
        result["training_readiness_recovery_safe_text"] = "Sin marca temporal; no extrapolar"
    else:
        result["training_readiness_recovery_safe_text"] = "Sin datos de recuperación"

    result["training_readiness_recovery_answer_for_llm"] = result["training_readiness_recovery_safe_text"]
    return result


try:
    _collect_day_snapshot_original_recovery_guardrails
except NameError:
    _collect_day_snapshot_original_recovery_guardrails = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_recovery_guardrails(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})
    raw_sources = snap.get("raw_sources") or {}

    entry = None
    selected_entry = metrics.get("training_readiness_selected_entry")
    if isinstance(selected_entry, dict):
        entry = selected_entry
    else:
        entry = _select_training_readiness_entry(raw_sources.get("training_readiness_raw"))

    recovery_metrics = _build_recovery_metrics(entry, raw_sources)
    metrics.update(recovery_metrics)

    selected_ts = None
    if isinstance(entry, dict):
        selected_ts = entry.get("timestampLocal") or entry.get("timestamp")
    metrics["training_readiness_selected_timestamp_local"] = selected_ts

    return snap


ES_FIELD_LABELS.update({
    "training_readiness_recovery_time_raw": "Recuperación Garmin bruta",
    "training_readiness_recovery_time_unit": "Unidad de recuperación Garmin",
    "training_readiness_recovery_reference_source": "Origen de la referencia de recuperación",
    "training_readiness_recovery_reference_local": "Referencia temporal de recuperación",
    "training_readiness_recovery_age_minutes": "Antigüedad de la recuperación (min)",
    "training_readiness_recovery_state": "Estado de frescura de la recuperación",
    "training_readiness_recovery_state_es": "Estado de frescura de la recuperación (ES)",
    "training_readiness_recovery_is_stale": "Recuperación desactualizada",
    "training_readiness_recovery_minutes_remaining": "Recuperación restante (min)",
    "training_readiness_recovery_hours_remaining": "Recuperación restante (h)",
    "training_readiness_recovery_safe_text": "Texto seguro de recuperación",
    "training_readiness_recovery_answer_for_llm": "Respuesta canónica de recuperación para LLM",
    "training_readiness_selected_timestamp_local": "Timestamp de la preparación para entrenar",
})
# === TRAINING READINESS RECOVERY GUARDRAILS END ===


# === CANONICAL UI/SPANISH FIELDS START ===
def _latest_known_data_timestamp_local(metrics: dict[str, Any]) -> str | None:
    candidates = []
    for key in (
        "body_battery_last_timestamp_local",
        "training_readiness_selected_timestamp_local",
        "training_readiness_recovery_reference_local",
    ):
        value = metrics.get(key)
        dt = _parse_garmin_datetime(value) if value is not None else None
        if dt is not None:
            candidates.append(dt)

    if not candidates:
        return None
    return max(candidates).isoformat()


try:
    _collect_day_snapshot_original_ui_canonical_fields
except NameError:
    _collect_day_snapshot_original_ui_canonical_fields = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_ui_canonical_fields(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})

    metrics["predisposicion_para_entrenar"] = metrics.get("training_readiness_score")
    readiness_status_es = _normalize_readiness_status_es(
        metrics.get("training_readiness_status_es")
        or metrics.get("training_readiness_status")
    )
    metrics["predisposicion_para_entrenar_estado"] = readiness_status_es
    metrics["predisposicion_para_entrenar_texto"] = (
        f'{metrics.get("training_readiness_score")} — {readiness_status_es}'
        if metrics.get("training_readiness_score") is not None and readiness_status_es
        else None
    )

    metrics["estado_vfc"] = metrics.get("hrv_status_es") or metrics.get("hrv_status")
    metrics["vfc_media_noche_ms"] = metrics.get("hrv_last_night")
    metrics["vfc_media_7_dias_ms"] = metrics.get("hrv_weekly_avg")

    readiness_entry = metrics.get("training_readiness_selected_entry") or {}
    if isinstance(readiness_entry, dict) and readiness_entry:
        metrics["predisposicion_factor_vfc_ms"] = readiness_entry.get("hrvWeeklyAverage")
        metrics["predisposicion_factor_sueno_score"] = readiness_entry.get("sleepScore")
        metrics["predisposicion_factor_recuperacion_raw"] = readiness_entry.get("recoveryTime")
        metrics["predisposicion_factor_carga_aguda"] = readiness_entry.get("acuteLoad")
        metrics["predisposicion_factor_feedback_vfc_raw"] = readiness_entry.get("hrvFactorFeedback")
        metrics["predisposicion_factor_feedback_recuperacion_raw"] = readiness_entry.get("recoveryTimeFactorFeedback")
        metrics["predisposicion_factor_feedback_sueno_reciente_raw"] = readiness_entry.get("sleepHistoryFactorFeedback")
        metrics["predisposicion_factor_feedback_estres_reciente_raw"] = readiness_entry.get("stressHistoryFactorFeedback")

    metrics["body_battery_actual"] = metrics.get("body_battery_current")
    metrics["body_battery_ultimo_timestamp_local"] = metrics.get("body_battery_last_timestamp_local")
    metrics["body_battery_texto"] = (
        f'{metrics.get("body_battery_current")} actual'
        if metrics.get("body_battery_current") is not None
        else None
    )

    metrics["puntuacion_de_sueno"] = metrics.get("sleep_score")
    metrics["duracion_de_sueno_texto"] = _format_duration_hm(metrics.get("sleep_duration_seconds"))
    metrics["sueno_texto_seguro"] = _build_sleep_safe_text(
        metrics.get("sleep_score"),
        metrics.get("duracion_de_sueno_texto"),
    )

    metrics["recuperacion_texto_seguro"] = (
        metrics.get("training_readiness_recovery_answer_for_llm")
        or metrics.get("training_readiness_recovery_safe_text")
    )

    metrics["snapshot_obtenido_local"] = _isoish_to_local(snap.get("fetched_at"))
    metrics["datos_hasta_local"] = _latest_known_data_timestamp_local(metrics)

    return snap


ES_FIELD_LABELS.update({
    "predisposicion_para_entrenar": "Predisposición para entrenar",
    "predisposicion_para_entrenar_estado": "Estado de predisposición para entrenar",
    "predisposicion_para_entrenar_texto": "Resumen de predisposición para entrenar",
    "estado_vfc": "Estado de VFC",
    "vfc_media_noche_ms": "VFC media nocturna (ms)",
    "vfc_media_7_dias_ms": "VFC media de 7 días (ms)",
    "body_battery_actual": "Body Battery actual",
    "body_battery_ultimo_timestamp_local": "Último timestamp de Body Battery",
    "body_battery_texto": "Resumen de Body Battery",
    "puntuacion_de_sueno": "Puntuación de sueño",
    "duracion_de_sueno_texto": "Duración de sueño",
    "sueno_texto_seguro": "Resumen de sueño",
    "recuperacion_texto_seguro": "Texto seguro de recuperación",
    "snapshot_obtenido_local": "Momento local de obtención del snapshot",
    "datos_hasta_local": "Datos disponibles hasta",
})
# === CANONICAL UI/SPANISH FIELDS END ===


# === HUMAN SLEEP PHASE FIELDS START ===
def _first_present_value_sleep(mapping: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in mapping and mapping.get(key) is not None:
            return mapping.get(key)
    return None


def _duration_text_from_metric_keys_sleep(metrics: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    value = _first_present_value_sleep(metrics, keys)
    if value is None:
        return None
    return _format_duration_hm(value)


try:
    _collect_day_snapshot_original_human_sleep_phase_fields
except NameError:
    _collect_day_snapshot_original_human_sleep_phase_fields = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_human_sleep_phase_fields(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})

    metrics["sueno_rem_texto"] = _duration_text_from_metric_keys_sleep(metrics, (
        "sleep_rem_seconds",
        "sleep_rem_duration_seconds",
        "sleep_rem_time_seconds",
        "rem_sleep_seconds",
        "remSleepSeconds",
        "remSleepDuration",
        "rem_seconds",
    ))

    metrics["sueno_profundo_texto"] = _duration_text_from_metric_keys_sleep(metrics, (
        "sleep_deep_seconds",
        "sleep_deep_duration_seconds",
        "deep_sleep_seconds",
        "deepSleepSeconds",
        "deepSleepDuration",
        "deep_seconds",
    ))

    metrics["sueno_ligero_texto"] = _duration_text_from_metric_keys_sleep(metrics, (
        "sleep_light_seconds",
        "sleep_light_duration_seconds",
        "light_sleep_seconds",
        "lightSleepSeconds",
        "lightSleepDuration",
        "light_seconds",
    ))

    metrics["sueno_despierto_texto"] = _duration_text_from_metric_keys_sleep(metrics, (
        "sleep_awake_seconds",
        "sleep_awake_duration_seconds",
        "awake_sleep_seconds",
        "awakeSleepSeconds",
        "awakeDuration",
        "sleep_wake_seconds",
        "awake_seconds",
    ))

    sueno_inicio_raw = _first_present_value_sleep(metrics, (
        "sleep_start_local",
        "sleep_start_time_local",
        "sleep_bedtime_local",
        "sleep_start_timestamp_local",
        "sleepStartTimestampLocal",
        "sleepTimeLocal",
        "sleep_start",
    ))
    sueno_fin_raw = _first_present_value_sleep(metrics, (
        "sleep_end_local",
        "sleep_end_time_local",
        "sleep_wake_time_local",
        "wake_time_local",
        "sleep_end_timestamp_local",
        "sleepEndTimestampLocal",
        "wakeTimeLocal",
        "sleep_end",
    ))

    metrics["sueno_inicio_texto"] = _short_local_dt_text(_isoish_to_local(sueno_inicio_raw))
    metrics["sueno_fin_texto"] = _short_local_dt_text(_isoish_to_local(sueno_fin_raw))

    fases = []
    if metrics.get("sueno_rem_texto"):
        fases.append(f'REM {metrics.get("sueno_rem_texto")}')
    if metrics.get("sueno_profundo_texto"):
        fases.append(f'Profundo {metrics.get("sueno_profundo_texto")}')
    if metrics.get("sueno_ligero_texto"):
        fases.append(f'Ligero {metrics.get("sueno_ligero_texto")}')
    if metrics.get("sueno_despierto_texto"):
        fases.append(f'Despierto {metrics.get("sueno_despierto_texto")}')

    metrics["sueno_fases_resumen_humano"] = ", ".join(fases) if fases else None

    return snap


ES_FIELD_LABELS.update({
    "sueno_rem_texto": "Sueño REM",
    "sueno_profundo_texto": "Sueño profundo",
    "sueno_ligero_texto": "Sueño ligero",
    "sueno_despierto_texto": "Tiempo despierto",
    "sueno_inicio_texto": "Inicio del sueño",
    "sueno_fin_texto": "Fin del sueño",
    "sueno_fases_resumen_humano": "Resumen de fases del sueño",
})
# === HUMAN SLEEP PHASE FIELDS START ===


# === RAW SLEEP DTO CANONICALIZATION START ===
def _parse_epoch_millis_to_local_iso(value: Any) -> str | None:
    if value is None:
        return None
    try:
        ts = float(value)
        if ts > 1_000_000_000_000:
            ts /= 1000.0
        dt = datetime.fromtimestamp(ts, tz=APP_TIMEZONE)
        return dt.isoformat()
    except Exception:
        return None


try:
    _collect_day_snapshot_original_raw_sleep_canonicalization
except NameError:
    _collect_day_snapshot_original_raw_sleep_canonicalization = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_raw_sleep_canonicalization(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})
    raw_sources = snap.get("raw_sources") or {}

    # Completar textos humanos que estaban quedando nulos
    if metrics.get("snapshot_obtenido_texto") is None:
        metrics["snapshot_obtenido_texto"] = _short_local_dt_text(metrics.get("snapshot_obtenido_local"))
    if metrics.get("datos_hasta_texto") is None:
        metrics["datos_hasta_texto"] = _short_local_dt_text(metrics.get("datos_hasta_local"))

    if metrics.get("body_battery_resumen_humano") is None:
        bb_actual = metrics.get("body_battery_actual")
        bb_nivel = metrics.get("body_battery_nivel_es")
        if bb_actual is not None and bb_nivel:
            metrics["body_battery_resumen_humano"] = f"{bb_actual} actual, nivel {bb_nivel}"
        elif bb_actual is not None:
            metrics["body_battery_resumen_humano"] = f"{bb_actual} actual"

    if metrics.get("estado_vfc_resumen_humano") is None:
        estado = metrics.get("estado_vfc")
        noche = metrics.get("vfc_media_noche_ms")
        media7 = metrics.get("vfc_media_7_dias_ms")
        if estado and noche is not None and media7 is not None:
            metrics["estado_vfc_resumen_humano"] = f"{estado}, {noche} ms nocturnos, {media7} ms de media 7 días"
        elif estado:
            metrics["estado_vfc_resumen_humano"] = str(estado)

    if metrics.get("sueno_resumen_humano") is None:
        safe = metrics.get("sueno_texto_seguro")
        if safe:
            metrics["sueno_resumen_humano"] = safe

    sleep_raw = raw_sources.get("sleep_raw") or {}
    daily = sleep_raw.get("dailySleepDTO") if isinstance(sleep_raw, dict) else None

    if isinstance(daily, dict):
        score = None
        sleep_scores = daily.get("sleepScores")
        if isinstance(sleep_scores, dict):
            overall = sleep_scores.get("overall")
            if isinstance(overall, dict):
                score = overall.get("value")
        if score is None:
            score = metrics.get("puntuacion_de_sueno")

        duration_seconds = daily.get("sleepTimeSeconds")
        if duration_seconds is None:
            duration_seconds = metrics.get("sleep_duration_seconds")

        rem_seconds = daily.get("remSleepSeconds")
        deep_seconds = daily.get("deepSleepSeconds")
        light_seconds = daily.get("lightSleepSeconds")
        awake_seconds = daily.get("awakeSleepSeconds")

        start_local_iso = (
            _parse_epoch_millis_to_local_iso(daily.get("sleepStartTimestampLocal"))
            or _parse_epoch_millis_to_local_iso(daily.get("sleepStartTimestampGMT"))
        )
        end_local_iso = (
            _parse_epoch_millis_to_local_iso(daily.get("sleepEndTimestampLocal"))
            or _parse_epoch_millis_to_local_iso(daily.get("sleepEndTimestampGMT"))
        )

        metrics["sueno_fecha_calendario"] = daily.get("calendarDate")
        metrics["sueno_origen_canonico"] = "raw_sources.sleep_raw.dailySleepDTO"
        metrics["sleep_score"] = score
        metrics["sleep_duration_seconds"] = duration_seconds

        metrics["puntuacion_de_sueno"] = score
        metrics["duracion_de_sueno_texto"] = _format_duration_hm(duration_seconds)
        metrics["sueno_texto_seguro"] = _build_sleep_safe_text(
            metrics.get("puntuacion_de_sueno"),
            metrics.get("duracion_de_sueno_texto"),
        )
        metrics["sueno_resumen_humano"] = metrics.get("sueno_texto_seguro")

        metrics["sueno_rem_texto"] = _format_duration_hm(rem_seconds)
        metrics["sueno_profundo_texto"] = _format_duration_hm(deep_seconds)
        metrics["sueno_ligero_texto"] = _format_duration_hm(light_seconds)
        metrics["sueno_despierto_texto"] = _format_duration_hm(awake_seconds)

        metrics["sueno_inicio_local"] = start_local_iso
        metrics["sueno_fin_local"] = end_local_iso
        metrics["sueno_inicio_texto"] = _short_local_dt_text(start_local_iso)
        metrics["sueno_fin_texto"] = _short_local_dt_text(end_local_iso)

        metrics["sueno_numero_despertares"] = daily.get("awakeCount")
        metrics["sueno_feedback_raw"] = daily.get("sleepScoreFeedback")
        metrics["sueno_insight_raw"] = daily.get("sleepScoreInsight")
        metrics["sueno_personalized_insight_raw"] = daily.get("sleepScorePersonalizedInsight")

        fases = []
        if metrics.get("sueno_rem_texto"):
            fases.append(f'REM {metrics.get("sueno_rem_texto")}')
        if metrics.get("sueno_profundo_texto"):
            fases.append(f'Profundo {metrics.get("sueno_profundo_texto")}')
        if metrics.get("sueno_ligero_texto"):
            fases.append(f'Ligero {metrics.get("sueno_ligero_texto")}')
        if metrics.get("sueno_despierto_texto"):
            fases.append(f'Despierto {metrics.get("sueno_despierto_texto")}')
        metrics["sueno_fases_resumen_humano"] = ", ".join(fases) if fases else None

        # Si el fin del sueño es más reciente que el "datos_hasta_local" previo, lo actualizamos
        current_datos_hasta = _parse_garmin_datetime(metrics.get("datos_hasta_local")) if metrics.get("datos_hasta_local") else None
        sleep_end_dt = _parse_garmin_datetime(end_local_iso) if end_local_iso else None
        if sleep_end_dt is not None and (current_datos_hasta is None or sleep_end_dt > current_datos_hasta):
            metrics["datos_hasta_local"] = sleep_end_dt.isoformat()
            metrics["datos_hasta_texto"] = _short_local_dt_text(metrics.get("datos_hasta_local"))

    return snap


ES_FIELD_LABELS.update({
    "sueno_fecha_calendario": "Fecha del sueño",
    "sueno_origen_canonico": "Origen canónico del sueño",
    "sueno_inicio_local": "Inicio local del sueño",
    "sueno_fin_local": "Fin local del sueño",
    "sueno_numero_despertares": "Número de despertares",
    "sueno_feedback_raw": "Feedback raw de sueño",
    "sueno_insight_raw": "Insight raw de sueño",
    "sueno_personalized_insight_raw": "Insight personalizado raw de sueño",
})
# === RAW SLEEP DTO CANONICALIZATION END ===


# === SLEEP GMT TIMESTAMP FIX START ===
def _epoch_millis_gmt_to_local_iso(value: Any) -> str | None:
    if value is None:
        return None
    try:
        ts = float(value)
        if ts > 1_000_000_000_000:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=APP_TIMEZONE).isoformat()
    except Exception:
        return None


try:
    _collect_day_snapshot_original_sleep_gmt_timestamp_fix
except NameError:
    _collect_day_snapshot_original_sleep_gmt_timestamp_fix = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_sleep_gmt_timestamp_fix(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})
    raw_sources = snap.get("raw_sources") or {}

    sleep_raw = raw_sources.get("sleep_raw") or {}
    daily = sleep_raw.get("dailySleepDTO") if isinstance(sleep_raw, dict) else None

    if isinstance(daily, dict):
        start_from_gmt = _epoch_millis_gmt_to_local_iso(daily.get("sleepStartTimestampGMT"))
        end_from_gmt = _epoch_millis_gmt_to_local_iso(daily.get("sleepEndTimestampGMT"))

        if start_from_gmt:
            metrics["sueno_inicio_local"] = start_from_gmt
            metrics["sueno_inicio_texto"] = _short_local_dt_text(start_from_gmt)

        if end_from_gmt:
            metrics["sueno_fin_local"] = end_from_gmt
            metrics["sueno_fin_texto"] = _short_local_dt_text(end_from_gmt)

    return snap
# === SLEEP GMT TIMESTAMP FIX END ===


# === SLEEP FRESHNESS GUARDRAILS START ===
def _hours_between_local_datetimes(newer: Any, older: Any) -> float | None:
    newer_dt = _parse_garmin_datetime(newer) if newer is not None else None
    older_dt = _parse_garmin_datetime(older) if older is not None else None
    if newer_dt is None or older_dt is None:
        return None
    try:
        return round((newer_dt - older_dt).total_seconds() / 3600.0, 1)
    except Exception:
        return None


try:
    _collect_day_snapshot_original_sleep_freshness_guardrails
except NameError:
    _collect_day_snapshot_original_sleep_freshness_guardrails = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_sleep_freshness_guardrails(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})

    snapshot_local = metrics.get("snapshot_obtenido_local") or _now_local().isoformat()
    sleep_ref_local = metrics.get("sueno_fin_local") or metrics.get("sueno_referencia_local")
    sleep_ref_dt = _parse_garmin_datetime(sleep_ref_local) if sleep_ref_local is not None else None
    snapshot_dt = _parse_garmin_datetime(snapshot_local) if snapshot_local is not None else None

    state = "missing"
    if sleep_ref_dt is not None and snapshot_dt is not None:
        state = "fresh" if sleep_ref_dt.date() == snapshot_dt.date() else "stale"
    elif sleep_ref_dt is not None:
        state = "unknown"

    age_hours = _hours_between_local_datetimes(snapshot_local, sleep_ref_local)

    metrics["sueno_referencia_local"] = sleep_ref_dt.isoformat() if sleep_ref_dt is not None else None
    metrics["sueno_antiguedad_horas"] = age_hours
    metrics["sueno_estado_frescura"] = state
    metrics["sueno_es_actual"] = state == "fresh"

    summary = metrics.get("sueno_resumen_humano") or metrics.get("sueno_texto_seguro")
    phases = metrics.get("sueno_fases_resumen_humano")

    if state == "fresh":
        metrics["sueno_resumen_para_llm"] = summary
        metrics["sueno_fases_para_llm"] = phases
    elif state == "stale":
        ref_text = _short_local_dt_text(metrics.get("sueno_referencia_local")) or metrics.get("sueno_fecha_calendario")
        metrics["sueno_resumen_para_llm"] = f"Último sueño disponible del conector: {ref_text}; no asumir que corresponde a anoche"
        metrics["sueno_fases_para_llm"] = None
    elif state == "unknown":
        ref_text = _short_local_dt_text(metrics.get("sueno_referencia_local")) or "sin fecha clara"
        metrics["sueno_resumen_para_llm"] = f"Hay un sueño disponible ({ref_text}), pero no se pudo validar si corresponde a hoy"
        metrics["sueno_fases_para_llm"] = None
    else:
        metrics["sueno_resumen_para_llm"] = "No hay sueño usable en el snapshot actual"
        metrics["sueno_fases_para_llm"] = None

    return snap


@mcp.custom_route("/debug/sleep-freshness", methods=["GET"])
async def debug_sleep_freshness(_: Request) -> JSONResponse:
    with CACHE_LOCK:
        snapshot = deepcopy(CACHE.get("snapshot"))
        status = CACHE.get("status")
        last_refresh = CACHE.get("last_refresh")
        last_error = CACHE.get("last_error")

    metrics = {}
    if isinstance(snapshot, dict):
        metrics = snapshot.get("metrics") or {}

    keys = [
        "snapshot_obtenido_local",
        "snapshot_obtenido_texto",
        "sueno_fecha_calendario",
        "sueno_inicio_local",
        "sueno_fin_local",
        "sueno_inicio_texto",
        "sueno_fin_texto",
        "sueno_referencia_local",
        "sueno_antiguedad_horas",
        "sueno_estado_frescura",
        "sueno_es_actual",
        "puntuacion_de_sueno",
        "duracion_de_sueno_texto",
        "sueno_resumen_humano",
        "sueno_resumen_para_llm",
        "sueno_fases_resumen_humano",
        "sueno_fases_para_llm",
    ]

    payload = {
        "status": status,
        "last_refresh": last_refresh,
        "last_refresh_local": _isoish_to_local(last_refresh),
        "last_error": last_error,
        "snapshot_exists": isinstance(snapshot, dict),
        "metrics": {k: metrics.get(k) for k in keys},
    }
    return JSONResponse(payload)


ES_FIELD_LABELS.update({
    "sueno_referencia_local": "Referencia temporal del sueño",
    "sueno_antiguedad_horas": "Antigüedad del sueño (h)",
    "sueno_estado_frescura": "Estado de frescura del sueño",
    "sueno_es_actual": "Sueño actual",
    "sueno_resumen_para_llm": "Resumen seguro de sueño para LLM",
    "sueno_fases_para_llm": "Fases de sueño seguras para LLM",
})
# === SLEEP FRESHNESS GUARDRAILS END ===


# === MULTI_DAY_SLEEP_SELECTION START ===
def _find_sleep_client_in_args(*args, **kwargs):
    candidates = list(args) + list(kwargs.values())
    for obj in candidates:
        if hasattr(obj, "get_sleep_data") and callable(getattr(obj, "get_sleep_data")):
            return obj
    return None


def _sleep_candidate_from_raw(sleep_raw: Any) -> dict[str, Any] | None:
    if not isinstance(sleep_raw, dict):
        return None
    daily = sleep_raw.get("dailySleepDTO")
    if not isinstance(daily, dict):
        return None

    sleep_seconds = daily.get("sleepTimeSeconds")
    if sleep_seconds in (None, 0):
        return None

    end_local = (
        _epoch_millis_gmt_to_local_iso(daily.get("sleepEndTimestampGMT"))
        or _parse_epoch_millis_to_local_iso(daily.get("sleepEndTimestampLocal"))
    )
    start_local = (
        _epoch_millis_gmt_to_local_iso(daily.get("sleepStartTimestampGMT"))
        or _parse_epoch_millis_to_local_iso(daily.get("sleepStartTimestampLocal"))
    )

    end_dt = _parse_garmin_datetime(end_local) if end_local else None
    start_dt = _parse_garmin_datetime(start_local) if start_local else None

    if end_dt is None:
        return None

    return {
        "raw": sleep_raw,
        "daily": daily,
        "calendar_date": daily.get("calendarDate"),
        "sleep_seconds": sleep_seconds,
        "start_local": start_local,
        "end_local": end_local,
        "start_dt": start_dt,
        "end_dt": end_dt,
    }


def _pick_latest_sleep_from_client(client: Any, snapshot_local_iso: str | None) -> dict[str, Any] | None:
    snapshot_dt = _parse_garmin_datetime(snapshot_local_iso) if snapshot_local_iso else _now_local()
    if snapshot_dt is None:
        snapshot_dt = _now_local()

    checked = []
    candidates = []

    for delta_days in (0, 1, 2):
        day = (snapshot_dt.date() - timedelta(days=delta_days)).isoformat()
        try:
            raw = client.get_sleep_data(day)
        except Exception as exc:
            checked.append({
                "requested_date": day,
                "ok": False,
                "error": str(exc),
            })
            continue

        candidate = _sleep_candidate_from_raw(raw)
        checked.append({
            "requested_date": day,
            "ok": candidate is not None,
            "calendar_date": candidate.get("calendar_date") if candidate else None,
            "end_local": candidate.get("end_local") if candidate else None,
            "sleep_seconds": candidate.get("sleep_seconds") if candidate else None,
        })

        if candidate is None:
            continue

        if candidate["end_dt"] <= snapshot_dt:
            candidates.append(candidate)

    if not candidates:
        return {
            "selected": None,
            "checked": checked,
        }

    selected = max(candidates, key=lambda c: c["end_dt"])
    return {
        "selected": selected,
        "checked": checked,
    }


def _apply_sleep_candidate_to_metrics(metrics: dict[str, Any], candidate: dict[str, Any], source_label: str) -> None:
    daily = candidate["daily"]

    score = None
    sleep_scores = daily.get("sleepScores")
    if isinstance(sleep_scores, dict):
        overall = sleep_scores.get("overall")
        if isinstance(overall, dict):
            score = overall.get("value")

    duration_seconds = daily.get("sleepTimeSeconds")
    rem_seconds = daily.get("remSleepSeconds")
    deep_seconds = daily.get("deepSleepSeconds")
    light_seconds = daily.get("lightSleepSeconds")
    awake_seconds = daily.get("awakeSleepSeconds")

    start_local_iso = candidate.get("start_local")
    end_local_iso = candidate.get("end_local")

    metrics["sueno_fecha_calendario"] = daily.get("calendarDate")
    metrics["sueno_origen_canonico"] = source_label
    metrics["sleep_score"] = score
    metrics["sleep_duration_seconds"] = duration_seconds

    metrics["puntuacion_de_sueno"] = score
    metrics["duracion_de_sueno_texto"] = _format_duration_hm(duration_seconds)
    metrics["sueno_texto_seguro"] = _build_sleep_safe_text(
        metrics.get("puntuacion_de_sueno"),
        metrics.get("duracion_de_sueno_texto"),
    )
    metrics["sueno_resumen_humano"] = metrics.get("sueno_texto_seguro")

    metrics["sueno_rem_texto"] = _format_duration_hm(rem_seconds)
    metrics["sueno_profundo_texto"] = _format_duration_hm(deep_seconds)
    metrics["sueno_ligero_texto"] = _format_duration_hm(light_seconds)
    metrics["sueno_despierto_texto"] = _format_duration_hm(awake_seconds)

    metrics["sueno_inicio_local"] = start_local_iso
    metrics["sueno_fin_local"] = end_local_iso
    metrics["sueno_inicio_texto"] = _short_local_dt_text(start_local_iso)
    metrics["sueno_fin_texto"] = _short_local_dt_text(end_local_iso)

    metrics["sueno_numero_despertares"] = daily.get("awakeCount")
    metrics["sueno_feedback_raw"] = daily.get("sleepScoreFeedback")
    metrics["sueno_insight_raw"] = daily.get("sleepScoreInsight")
    metrics["sueno_personalized_insight_raw"] = daily.get("sleepScorePersonalizedInsight")

    fases = []
    if metrics.get("sueno_rem_texto"):
        fases.append(f'REM {metrics.get("sueno_rem_texto")}')
    if metrics.get("sueno_profundo_texto"):
        fases.append(f'Profundo {metrics.get("sueno_profundo_texto")}')
    if metrics.get("sueno_ligero_texto"):
        fases.append(f'Ligero {metrics.get("sueno_ligero_texto")}')
    if metrics.get("sueno_despierto_texto"):
        fases.append(f'Despierto {metrics.get("sueno_despierto_texto")}')
    metrics["sueno_fases_resumen_humano"] = ", ".join(fases) if fases else None

    current_datos_hasta = _parse_garmin_datetime(metrics.get("datos_hasta_local")) if metrics.get("datos_hasta_local") else None
    sleep_end_dt = _parse_garmin_datetime(end_local_iso) if end_local_iso else None
    if sleep_end_dt is not None and (current_datos_hasta is None or sleep_end_dt > current_datos_hasta):
        metrics["datos_hasta_local"] = sleep_end_dt.isoformat()
        metrics["datos_hasta_texto"] = _short_local_dt_text(metrics.get("datos_hasta_local"))


def _recompute_sleep_freshness_fields(metrics: dict[str, Any]) -> None:
    snapshot_local = metrics.get("snapshot_obtenido_local") or _now_local().isoformat()
    sleep_ref_local = metrics.get("sueno_fin_local") or metrics.get("sueno_referencia_local")
    sleep_ref_dt = _parse_garmin_datetime(sleep_ref_local) if sleep_ref_local is not None else None
    snapshot_dt = _parse_garmin_datetime(snapshot_local) if snapshot_local is not None else None

    state = "missing"
    if sleep_ref_dt is not None and snapshot_dt is not None:
        state = "fresh" if sleep_ref_dt.date() == snapshot_dt.date() else "stale"
    elif sleep_ref_dt is not None:
        state = "unknown"

    age_hours = _hours_between_local_datetimes(snapshot_local, sleep_ref_local)

    metrics["sueno_referencia_local"] = sleep_ref_dt.isoformat() if sleep_ref_dt is not None else None
    metrics["sueno_antiguedad_horas"] = age_hours
    metrics["sueno_estado_frescura"] = state
    metrics["sueno_es_actual"] = state == "fresh"

    summary = metrics.get("sueno_resumen_humano") or metrics.get("sueno_texto_seguro")
    phases = metrics.get("sueno_fases_resumen_humano")

    if state == "fresh":
        metrics["sueno_resumen_para_llm"] = summary
        metrics["sueno_fases_para_llm"] = phases
    elif state == "stale":
        ref_text = _short_local_dt_text(metrics.get("sueno_referencia_local")) or metrics.get("sueno_fecha_calendario")
        metrics["sueno_resumen_para_llm"] = f"Último sueño disponible del conector: {ref_text}; no asumir que corresponde a anoche"
        metrics["sueno_fases_para_llm"] = None
    elif state == "unknown":
        ref_text = _short_local_dt_text(metrics.get("sueno_referencia_local")) or "sin fecha clara"
        metrics["sueno_resumen_para_llm"] = f"Hay un sueño disponible ({ref_text}), pero no se pudo validar si corresponde a hoy"
        metrics["sueno_fases_para_llm"] = None
    else:
        metrics["sueno_resumen_para_llm"] = "No hay sueño usable en el snapshot actual"
        metrics["sueno_fases_para_llm"] = None


try:
    _collect_day_snapshot_original_multi_day_sleep_selection
except NameError:
    _collect_day_snapshot_original_multi_day_sleep_selection = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_multi_day_sleep_selection(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})
    raw_sources = snap.setdefault("raw_sources", {})

    client = _find_sleep_client_in_args(*args, **kwargs)
    snapshot_local_iso = metrics.get("snapshot_obtenido_local") or _isoish_to_local(snap.get("fetched_at")) or _now_local().isoformat()

    selection = None
    if client is not None:
        selection = _pick_latest_sleep_from_client(client, snapshot_local_iso)

    if isinstance(selection, dict):
        raw_sources["sleep_selection_debug"] = selection.get("checked")

    selected = selection.get("selected") if isinstance(selection, dict) else None
    if selected is not None:
        raw_sources["sleep_raw"] = selected["raw"]
        source_label = f'garmin.get_sleep_data({selected["calendar_date"]})'
        _apply_sleep_candidate_to_metrics(metrics, selected, source_label)
        _recompute_sleep_freshness_fields(metrics)

    return snap


@mcp.custom_route("/debug/sleep-selection", methods=["GET"])
async def debug_sleep_selection(_: Request) -> JSONResponse:
    with CACHE_LOCK:
        snapshot = deepcopy(CACHE.get("snapshot"))
        status = CACHE.get("status")
        last_refresh = CACHE.get("last_refresh")
        last_error = CACHE.get("last_error")

    metrics = {}
    raw_sources = {}
    if isinstance(snapshot, dict):
        metrics = snapshot.get("metrics") or {}
        raw_sources = snapshot.get("raw_sources") or {}

    payload = {
        "status": status,
        "last_refresh": last_refresh,
        "last_refresh_local": _isoish_to_local(last_refresh),
        "last_error": last_error,
        "snapshot_exists": isinstance(snapshot, dict),
        "selected_sleep": {
            "sueno_fecha_calendario": metrics.get("sueno_fecha_calendario"),
            "sueno_origen_canonico": metrics.get("sueno_origen_canonico"),
            "sueno_inicio_texto": metrics.get("sueno_inicio_texto"),
            "sueno_fin_texto": metrics.get("sueno_fin_texto"),
            "sueno_estado_frescura": metrics.get("sueno_estado_frescura"),
            "sueno_es_actual": metrics.get("sueno_es_actual"),
            "sueno_antiguedad_horas": metrics.get("sueno_antiguedad_horas"),
            "sueno_resumen_para_llm": metrics.get("sueno_resumen_para_llm"),
            "sueno_fases_para_llm": metrics.get("sueno_fases_para_llm"),
        },
        "selection_debug": raw_sources.get("sleep_selection_debug"),
    }
    return JSONResponse(payload)
# === MULTI_DAY_SLEEP_SELECTION END ===


# === GARMIN GET_SLEEP_DATA MULTI-DAY WRAPPER START ===
_SLEEP_SELECTION_DEBUG_LAST = None


def _parse_iso_date_or_today(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if value is None:
        return _today_local()
    raw = str(value).strip()
    if not raw:
        return _today_local()
    try:
        return date.fromisoformat(raw[:10])
    except Exception:
        return _today_local()


def _sleep_candidate_from_raw_for_wrapper(requested_date_iso: str, sleep_raw: Any) -> dict[str, Any] | None:
    if not isinstance(sleep_raw, dict):
        return None
    daily = sleep_raw.get("dailySleepDTO")
    if not isinstance(daily, dict):
        return None

    sleep_seconds = daily.get("sleepTimeSeconds")
    if sleep_seconds in (None, 0):
        return None

    end_local = (
        _epoch_millis_gmt_to_local_iso(daily.get("sleepEndTimestampGMT"))
        or _parse_epoch_millis_to_local_iso(daily.get("sleepEndTimestampLocal"))
    )
    start_local = (
        _epoch_millis_gmt_to_local_iso(daily.get("sleepStartTimestampGMT"))
        or _parse_epoch_millis_to_local_iso(daily.get("sleepStartTimestampLocal"))
    )

    end_dt = _parse_garmin_datetime(end_local) if end_local else None
    start_dt = _parse_garmin_datetime(start_local) if start_local else None
    if end_dt is None:
        return None

    return {
        "requested_date": requested_date_iso,
        "calendar_date": daily.get("calendarDate"),
        "sleep_seconds": sleep_seconds,
        "start_local": start_local,
        "end_local": end_local,
        "start_dt": start_dt,
        "end_dt": end_dt,
        "raw": sleep_raw,
    }


try:
    _Garmin_get_sleep_data_original_multi_day
except NameError:
    try:
        _Garmin_get_sleep_data_original_multi_day = Garmin.get_sleep_data
    except Exception:
        _Garmin_get_sleep_data_original_multi_day = None


def _Garmin_get_sleep_data_multi_day(self, cdate):
    global _SLEEP_SELECTION_DEBUG_LAST

    if _Garmin_get_sleep_data_original_multi_day is None:
        raise RuntimeError("No se pudo capturar Garmin.get_sleep_data original")

    requested_date = _parse_iso_date_or_today(cdate)
    now_local = _now_local()

    checked = []
    candidates = []

    # Probamos el día pedido, ayer y anteayer
    offsets = (-1, 0, -2) if requested_date == _today_local() else (0, -1, -2)
    for offset in offsets:
        day = (requested_date + timedelta(days=offset)).isoformat()
        try:
            raw = _Garmin_get_sleep_data_original_multi_day(self, day)
        except Exception as exc:
            checked.append({
                "requested_date": day,
                "ok": False,
                "error": str(exc),
            })
            continue

        candidate = _sleep_candidate_from_raw_for_wrapper(day, raw)
        checked.append({
            "requested_date": day,
            "ok": candidate is not None,
            "calendar_date": candidate.get("calendar_date") if candidate else None,
            "end_local": candidate.get("end_local") if candidate else None,
            "sleep_seconds": candidate.get("sleep_seconds") if candidate else None,
        })

        if candidate is None:
            continue

        if candidate["end_dt"] <= now_local:
            candidates.append(candidate)

    selected = None
    if candidates:
        selected = max(candidates, key=lambda c: c["end_dt"])

    _SLEEP_SELECTION_DEBUG_LAST = {
        "requested_input": str(cdate),
        "requested_date_base": requested_date.isoformat(),
        "checked": checked,
        "selected": {
            "requested_date": selected.get("requested_date"),
            "calendar_date": selected.get("calendar_date"),
            "start_local": selected.get("start_local"),
            "end_local": selected.get("end_local"),
            "sleep_seconds": selected.get("sleep_seconds"),
        } if selected else None,
    }

    if selected is not None:
        return selected["raw"]

    return _Garmin_get_sleep_data_original_multi_day(self, requested_date.isoformat())


if _Garmin_get_sleep_data_original_multi_day is not None:
    try:
        Garmin.get_sleep_data = _Garmin_get_sleep_data_multi_day
    except Exception:
        pass


try:
    _collect_day_snapshot_original_sleep_selection_debug_bridge
except NameError:
    _collect_day_snapshot_original_sleep_selection_debug_bridge = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_sleep_selection_debug_bridge(*args, **kwargs)
    raw_sources = snap.setdefault("raw_sources", {})
    metrics = snap.setdefault("metrics", {})

    if _SLEEP_SELECTION_DEBUG_LAST is not None:
        raw_sources["sleep_selection_debug"] = deepcopy(_SLEEP_SELECTION_DEBUG_LAST)
        selected = _SLEEP_SELECTION_DEBUG_LAST.get("selected") or {}
        if selected:
            requested_date = selected.get("requested_date")
            calendar_date = selected.get("calendar_date")
            metrics["sueno_origen_canonico"] = f"garmin.get_sleep_data multi-day ({requested_date} -> {calendar_date})"

    return snap
# === GARMIN GET_SLEEP_DATA MULTI-DAY WRAPPER END ===



# === GARMIN GET_HRV_DATA MULTI-DAY WRAPPER START ===
_HRV_SELECTION_DEBUG_LAST = None


def _hrv_candidate_from_raw_for_wrapper(requested_date_iso: str, hrv_raw: Any) -> dict[str, Any] | None:
    if not isinstance(hrv_raw, dict):
        return None

    summary = hrv_raw.get("hrvSummary")
    if not isinstance(summary, dict):
        return None

    last_night = _pick_first_present(summary, ("lastNight", "lastNightAvg", "lastNightAverage"))
    weekly_avg = _pick_first_present(summary, ("weeklyAvg", "sevenDayAvg", "baselineAvg"))
    status = _pick_first_present(summary, ("hrvStatus", "status"))

    if last_night is None and weekly_avg is None and status is None:
        return None

    return {
        "requested_date": requested_date_iso,
        "last_night": last_night,
        "weekly_avg": weekly_avg,
        "status": status,
        "raw": hrv_raw,
    }


try:
    _Garmin_get_hrv_data_original_multi_day
except NameError:
    try:
        _Garmin_get_hrv_data_original_multi_day = Garmin.get_hrv_data
    except Exception:
        _Garmin_get_hrv_data_original_multi_day = None


def _Garmin_get_hrv_data_multi_day(self, cdate):
    global _HRV_SELECTION_DEBUG_LAST

    if _Garmin_get_hrv_data_original_multi_day is None:
        raise RuntimeError("No se pudo capturar Garmin.get_hrv_data original")

    requested_date = _parse_iso_date_or_today(cdate)
    checked = []
    selected = None

    for offset in (-1, 0, -2):
        day = (requested_date + timedelta(days=offset)).isoformat()
        try:
            raw = _Garmin_get_hrv_data_original_multi_day(self, day)
        except Exception as exc:
            checked.append({
                "requested_date": day,
                "ok": False,
                "error": str(exc),
            })
            continue

        candidate = _hrv_candidate_from_raw_for_wrapper(day, raw)
        checked.append({
            "requested_date": day,
            "ok": candidate is not None,
            "last_night": candidate.get("last_night") if candidate else None,
            "weekly_avg": candidate.get("weekly_avg") if candidate else None,
            "status": candidate.get("status") if candidate else None,
        })

        if candidate is not None:
            selected = candidate
            break

    _HRV_SELECTION_DEBUG_LAST = {
        "requested_input": str(cdate),
        "requested_date_base": requested_date.isoformat(),
        "checked": checked,
        "selected": {
            "requested_date": selected.get("requested_date"),
            "last_night": selected.get("last_night"),
            "weekly_avg": selected.get("weekly_avg"),
            "status": selected.get("status"),
        } if selected else None,
    }

    if selected is not None:
        return selected["raw"]

    return _Garmin_get_hrv_data_original_multi_day(self, requested_date.isoformat())


if _Garmin_get_hrv_data_original_multi_day is not None:
    try:
        Garmin.get_hrv_data = _Garmin_get_hrv_data_multi_day
    except Exception:
        pass


try:
    _collect_day_snapshot_original_hrv_selection_debug_bridge
except NameError:
    _collect_day_snapshot_original_hrv_selection_debug_bridge = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _collect_day_snapshot_original_hrv_selection_debug_bridge(*args, **kwargs)
    raw_sources = snap.setdefault("raw_sources", {})
    metrics = snap.setdefault("metrics", {})

    if _HRV_SELECTION_DEBUG_LAST is not None:
        raw_sources["hrv_selection_debug"] = deepcopy(_HRV_SELECTION_DEBUG_LAST)
        selected = _HRV_SELECTION_DEBUG_LAST.get("selected") or {}
        if selected:
            requested_date_base = _HRV_SELECTION_DEBUG_LAST.get("requested_date_base")
            source_date = selected.get("requested_date")
            metrics["vfc_fecha_api_garmin"] = source_date
            metrics["vfc_origen_canonico"] = f"garmin.get_hrv_data multi-day ({requested_date_base} -> {source_date})"
            try:
                intuitive_date = (date.fromisoformat(source_date) + timedelta(days=1)).isoformat()
            except Exception:
                intuitive_date = None
            metrics["vfc_noche_termina_en_fecha"] = intuitive_date

    if metrics.get("vfc_referencia_texto") is None:
        ref = metrics.get("vfc_noche_termina_en_fecha")
        if ref:
            try:
                ref_text = date.fromisoformat(ref).strftime("%d/%m/%Y")
            except Exception:
                ref_text = str(ref)
            fecha_api = metrics.get("vfc_fecha_api_garmin")
            if fecha_api and fecha_api != ref:
                metrics["vfc_referencia_texto"] = f"VFC nocturna de la noche que termina el {ref_text} (fecha API Garmin: {fecha_api})"
            else:
                metrics["vfc_referencia_texto"] = f"VFC nocturna de la noche que termina el {ref_text}"

    return snap


ES_FIELD_LABELS.update({
    "vfc_fecha_api_garmin": "Fecha API Garmin de VFC",
    "vfc_noche_termina_en_fecha": "Noche de VFC que termina en fecha",
    "vfc_origen_canonico": "Origen canónico de VFC",
    "vfc_referencia_texto": "Referencia humana de VFC",
})
# === GARMIN GET_HRV_DATA MULTI-DAY WRAPPER END ===


# === GARMIN PRESENTATION CLEANUP PATCH START ===
def _presentation_join(parts):
    return " · ".join([str(p) for p in parts if p not in (None, "", [], {})])


try:
    _GARMIN_PRESENTATION_CLEANUP_ORIGINAL_COLLECT_DAY_SNAPSHOT
except NameError:
    _GARMIN_PRESENTATION_CLEANUP_ORIGINAL_COLLECT_DAY_SNAPSHOT = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _GARMIN_PRESENTATION_CLEANUP_ORIGINAL_COLLECT_DAY_SNAPSHOT(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})
    raw = snap.setdefault("raw_sources", {})

    # Body Battery: texto humano más útil
    bb_actual = metrics.get("body_battery_actual")
    bb_max = metrics.get("body_battery_max")
    bb_min = metrics.get("body_battery_min")
    bb_charged = metrics.get("body_battery_charged")
    bb_drained = metrics.get("body_battery_drained")

    bb_parts = []
    if bb_actual is not None:
        bb_parts.append(f"Body Battery {bb_actual}")
    if bb_max is not None:
        bb_parts.append(f"máx {bb_max}")
    if bb_min is not None:
        bb_parts.append(f"mín {bb_min}")
    if bb_charged is not None:
        bb_parts.append(f"carga {bb_charged}")
    if bb_drained is not None:
        bb_parts.append(f"descarga {bb_drained}")

    bb_text = _presentation_join(bb_parts)
    if bb_text:
        metrics["body_battery_texto"] = bb_text
        metrics["body_battery_resumen_humano"] = bb_text

    # Predisposición: resumen humano de factores
    pred_parts = []
    pred_score = metrics.get("predisposicion_para_entrenar")
    pred_estado = metrics.get("predisposicion_para_entrenar_estado")
    pred_sueno = metrics.get("predisposicion_factor_sueno_score")
    pred_rec = metrics.get("predisposicion_factor_recuperacion_raw")
    pred_vfc = metrics.get("predisposicion_factor_vfc_ms")
    pred_carga = metrics.get("predisposicion_factor_carga_aguda")

    if pred_score is not None or pred_estado:
        head = _presentation_join([pred_score, pred_estado]).replace(" · ", " — ")
        if head:
            pred_parts.append(head)
    if pred_sueno is not None:
        pred_parts.append(f"sueño {pred_sueno}")
    if pred_rec is not None:
        pred_parts.append(f"recuperación raw {pred_rec}")
    if pred_vfc is not None:
        pred_parts.append(f"VFC factor {pred_vfc}")
    if pred_carga is not None:
        pred_parts.append(f"carga aguda {pred_carga}")

    pred_text = _presentation_join(pred_parts)
    if pred_text:
        metrics["predisposicion_factores_resumen_humano"] = pred_text

    # Peso: indicar fuente real
    body = raw.get("body_composition_raw") or {}
    user = ((raw.get("user_profile_raw") or {}).get("userData")) or {}
    total_average = body.get("totalAverage") or {}

    daily_weight = total_average.get("weight")
    profile_weight = user.get("weight")

    if daily_weight is not None:
        metrics["peso_referencia_texto"] = "Peso de composición corporal del día"
    elif profile_weight is not None:
        metrics["peso_referencia_texto"] = "Peso tomado del perfil de Garmin (sin medición corporal del día)"

    # Edad física: aclarar procedencia
    fitness_age_raw = raw.get("fitness_age_raw") or {}
    bmi_component = (fitness_age_raw.get("components") or {}).get("bmi") or {}
    bmi_last_measurement = bmi_component.get("lastMeasurementDate")

    if metrics.get("fitness_age") is not None:
        txt = "Edad física calculada por Garmin"
        if bmi_last_measurement:
            txt += f" · IMC con última medición {bmi_last_measurement}"
        metrics["fitness_age_referencia_texto"] = txt

    return snap


if "ES_FIELD_LABELS" in globals():
    ES_FIELD_LABELS.update({
        "predisposicion_factores_resumen_humano": "Resumen humano de factores de Predisposición",
        "peso_referencia_texto": "Referencia del peso",
        "fitness_age_referencia_texto": "Referencia de edad física",
    })
# === GARMIN PRESENTATION CLEANUP PATCH END ===


# === GARMIN ACCLIMATACION SPO2 PATCH START ===
def _first_non_none_local(*values):
    for v in values:
        if v is not None:
            return v
    return None


try:
    _GARMIN_ACCLIMATACION_SPO2_ORIGINAL_COLLECT_DAY_SNAPSHOT
except NameError:
    _GARMIN_ACCLIMATACION_SPO2_ORIGINAL_COLLECT_DAY_SNAPSHOT = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _GARMIN_ACCLIMATACION_SPO2_ORIGINAL_COLLECT_DAY_SNAPSHOT(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})
    raw = snap.setdefault("raw_sources", {})

    sleep_raw = raw.get("sleep_raw") or {}
    daily_sleep = sleep_raw.get("dailySleepDTO") or {}
    sleep_spo2_summary = sleep_raw.get("wellnessSpO2SleepSummaryDTO") or {}
    spo2_raw = raw.get("spo2_raw") or {}
    summary_raw = raw.get("summary_raw") or {}

    promedio_spo2 = _first_non_none_local(
        sleep_spo2_summary.get("averageSPO2"),
        daily_sleep.get("averageSpO2Value"),
        spo2_raw.get("avgSleepSpO2"),
    )
    spo2_minima = _first_non_none_local(
        sleep_spo2_summary.get("lowestSPO2"),
        daily_sleep.get("lowestSpO2Value"),
        spo2_raw.get("lowestSpO2"),
    )
    spo2_ultima = _first_non_none_local(
        spo2_raw.get("latestSpO2"),
        summary_raw.get("latestSpo2"),
    )
    spo2_media_general = _first_non_none_local(
        spo2_raw.get("averageSpO2"),
        summary_raw.get("averageSpo2"),
    )
    altitud_media = summary_raw.get("averageMonitoringEnvironmentAltitude")

    metrics["aclimatacion_spo2_promedio"] = promedio_spo2
    metrics["aclimatacion_spo2_minima"] = spo2_minima
    metrics["aclimatacion_spo2_ultima"] = spo2_ultima
    metrics["aclimatacion_spo2_media_general"] = spo2_media_general
    metrics["aclimatacion_altitud_media_entorno"] = altitud_media
    metrics["aclimatacion_spo2_hora_ultima_local"] = spo2_raw.get("latestSpO2TimestampLocal")
    metrics["aclimatacion_spo2_sueno_inicio_local"] = _first_non_none_local(
        spo2_raw.get("sleepStartTimestampLocal"),
        sleep_spo2_summary.get("sleepMeasurementStartGMT"),
    )
    metrics["aclimatacion_spo2_sueno_fin_local"] = _first_non_none_local(
        spo2_raw.get("sleepEndTimestampLocal"),
        sleep_spo2_summary.get("sleepMeasurementEndGMT"),
    )

    parts = []
    if promedio_spo2 is not None:
        parts.append(f"Promedio de SpO₂ {int(round(promedio_spo2))}%")
    if spo2_minima is not None:
        parts.append(f"mínimo {int(round(spo2_minima))}%")
    if spo2_ultima is not None:
        parts.append(f"última {int(round(spo2_ultima))}%")
    if altitud_media is not None:
        parts.append(f"altitud media {int(round(altitud_media))} m")

    resumen = " · ".join(parts)
    if resumen:
        metrics["aclimatacion_spo2_resumen_humano"] = resumen

    return snap


if "ES_FIELD_LABELS" in globals():
    ES_FIELD_LABELS.update({
        "aclimatacion_spo2_promedio": "Promedio de SpO₂ de aclimatación",
        "aclimatacion_spo2_minima": "SpO₂ mínima de aclimatación",
        "aclimatacion_spo2_ultima": "Última SpO₂ de aclimatación",
        "aclimatacion_spo2_media_general": "SpO₂ media general",
        "aclimatacion_altitud_media_entorno": "Altitud media del entorno",
        "aclimatacion_spo2_hora_ultima_local": "Hora local de la última SpO₂",
        "aclimatacion_spo2_sueno_inicio_local": "Inicio local de sueño para SpO₂",
        "aclimatacion_spo2_sueno_fin_local": "Fin local de sueño para SpO₂",
        "aclimatacion_spo2_resumen_humano": "Resumen humano de aclimatación por pulsioximetría",
    })
# === GARMIN ACCLIMATACION SPO2 PATCH END ===


# === GARMIN LACTATO PARCIAL PATCH START ===
try:
    _GARMIN_LACTATO_PARCIAL_ORIGINAL_COLLECT_DAY_SNAPSHOT
except NameError:
    _GARMIN_LACTATO_PARCIAL_ORIGINAL_COLLECT_DAY_SNAPSHOT = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _GARMIN_LACTATO_PARCIAL_ORIGINAL_COLLECT_DAY_SNAPSHOT(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})
    raw = snap.setdefault("raw_sources", {})

    user = ((raw.get("user_profile_raw") or {}).get("userData")) or {}

    lact_hr = user.get("lactateThresholdHeartRate")
    lact_speed = user.get("lactateThresholdSpeed")
    lact_auto = user.get("thresholdHeartRateAutoDetected")

    metrics["umbral_lactato_fc_ppm"] = lact_hr
    metrics["umbral_lactato_autodetectado"] = lact_auto
    metrics["umbral_lactato_ritmo_disponible"] = False
    metrics["umbral_lactato_potencia_disponible"] = False
    metrics["umbral_lactato_wkg_disponible"] = False
    metrics["umbral_lactato_speed_raw"] = lact_speed

    parts = []
    if lact_hr is not None:
        parts.append(f"{int(round(lact_hr))} ppm")
    if lact_auto is True:
        parts.append("autodetectado")
    elif lact_auto is False:
        parts.append("no autodetectado")
    parts.append("ritmo/potencia/W/kg no disponibles con las fuentes actuales")

    metrics["umbral_lactato_resumen_humano"] = " · ".join(parts)

    return snap


if "ES_FIELD_LABELS" in globals():
    ES_FIELD_LABELS.update({
        "umbral_lactato_fc_ppm": "Umbral de lactato (frecuencia cardiaca)",
        "umbral_lactato_autodetectado": "Umbral de lactato autodetectado",
        "umbral_lactato_ritmo_disponible": "Ritmo de umbral disponible",
        "umbral_lactato_potencia_disponible": "Potencia de umbral disponible",
        "umbral_lactato_wkg_disponible": "Potencia relativa de umbral disponible",
        "umbral_lactato_speed_raw": "Velocidad bruta de umbral de lactato",
        "umbral_lactato_resumen_humano": "Resumen humano de umbral de lactato",
    })
# === GARMIN LACTATO PARCIAL PATCH END ===


# === GARMIN UI TEXTS PATCH START ===
def _gfmt_int(v):
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except Exception:
        return None

def _gfmt_km(v):
    try:
        return f"{float(v):.1f}".replace(".", ",") + " km"
    except Exception:
        return None

def _gsec_to_text(seconds):
    try:
        seconds = int(seconds)
    except Exception:
        return None
    h = seconds // 3600
    m = (seconds % 3600) // 60
    if h and m:
        return f"{h}h {m}min"
    if h:
        return f"{h}h"
    return f"{m}min"


try:
    _GARMIN_UI_TEXTS_ORIGINAL_COLLECT_DAY_SNAPSHOT
except NameError:
    _GARMIN_UI_TEXTS_ORIGINAL_COLLECT_DAY_SNAPSHOT = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _GARMIN_UI_TEXTS_ORIGINAL_COLLECT_DAY_SNAPSHOT(*args, **kwargs)
    metrics = snap.setdefault("metrics", {})
    raw = snap.setdefault("raw_sources", {})

    summary = raw.get("summary_raw") or {}
    load_balance_map = (((raw.get("training_status_raw") or {}).get("mostRecentTrainingLoadBalance") or {}).get("metricsTrainingLoadBalanceDTOMap")) or {}
    load_balance = None
    if isinstance(load_balance_map, dict):
        for block in load_balance_map.values():
            if isinstance(block, dict):
                load_balance = block
                break
    load_balance = load_balance or {}

    # Calorías
    active_kcal = metrics.get("active_kcal")
    total_kcal = metrics.get("total_kcal")
    rest_kcal = summary.get("bmrKilocalories")
    if rest_kcal is None and active_kcal is not None and total_kcal is not None:
        rest_kcal = float(total_kcal) - float(active_kcal)

    metrics["calorias_activas"] = active_kcal
    metrics["calorias_en_reposo"] = rest_kcal
    metrics["calorias_totales"] = total_kcal

    if active_kcal is not None and rest_kcal is not None and total_kcal is not None:
        metrics["calorias_resumen_humano"] = (
            f"{_gfmt_int(active_kcal)} Calorías activas + "
            f"{_gfmt_int(rest_kcal)} Calorías en reposo = "
            f"{_gfmt_int(total_kcal)} Total de calorías quemadas"
        )

    # Pasos
    steps = metrics.get("steps")
    steps_goal = metrics.get("steps_goal")
    distance_km = metrics.get("distance_km")
    pasos_parts = []
    if steps is not None:
        pasos_parts.append(f"{_gfmt_int(steps)} pasos")
    if steps_goal is not None:
        pasos_parts.append(f"objetivo {_gfmt_int(steps_goal)}")
    if distance_km is not None:
        pasos_parts.append(f"distancia {_gfmt_km(distance_km)}")
    if pasos_parts:
        metrics["pasos_resumen_humano"] = " · ".join(pasos_parts)

    # Pisos
    floors_up = summary.get("floorsAscended")
    floors_down = summary.get("floorsDescended")
    floors_goal = summary.get("userFloorsAscendedGoal")
    metrics["pisos_subidos"] = floors_up
    metrics["pisos_bajados"] = floors_down
    metrics["pisos_objetivo"] = floors_goal
    pisos_parts = []
    if floors_up is not None:
        pisos_parts.append(f"{_gfmt_int(floors_up)} subidos")
    if floors_down is not None:
        pisos_parts.append(f"{_gfmt_int(floors_down)} bajados")
    if floors_goal is not None:
        pisos_parts.append(f"objetivo {_gfmt_int(floors_goal)}")
    if pisos_parts:
        metrics["pisos_resumen_humano"] = " · ".join(pisos_parts)

    # Minutos de intensidad
    intensity = raw.get("intensity_minutes_raw") or {}
    weekly_total = intensity.get("weeklyTotal")
    weekly_mod = intensity.get("weeklyModerate")
    weekly_vig = intensity.get("weeklyVigorous")
    week_goal = intensity.get("weekGoal") or summary.get("intensityMinutesGoal")

    metrics["minutos_intensidad_total_semanal"] = weekly_total
    metrics["minutos_intensidad_moderados_semanal"] = weekly_mod
    metrics["minutos_intensidad_altos_semanal"] = weekly_vig
    metrics["minutos_intensidad_objetivo_semanal"] = week_goal

    im_parts = []
    if weekly_total is not None:
        im_parts.append(f"{_gfmt_int(weekly_total)} minutos de intensidad")
    if weekly_mod is not None:
        im_parts.append(f"{_gfmt_int(weekly_mod)} moderados")
    if weekly_vig is not None:
        im_parts.append(f"{_gfmt_int(weekly_vig)} altos")
    if week_goal is not None:
        im_parts.append(f"objetivo semanal {_gfmt_int(week_goal)}")
    if im_parts:
        metrics["minutos_intensidad_resumen_humano"] = " · ".join(im_parts)

    # Estrés
    stress_avg = metrics.get("stress_avg")
    rest_dur = _gsec_to_text(summary.get("restStressDuration"))
    low_dur = _gsec_to_text(summary.get("lowStressDuration"))
    med_dur = _gsec_to_text(summary.get("mediumStressDuration"))
    high_dur = _gsec_to_text(summary.get("highStressDuration"))

    estres_parts = []
    if stress_avg is not None:
        estres_parts.append(f"Nivel de estrés {_gfmt_int(stress_avg)}")
    if rest_dur:
        estres_parts.append(f"Descanso {rest_dur}")
    if low_dur:
        estres_parts.append(f"Bajo {low_dur}")
    if med_dur:
        estres_parts.append(f"Medio {med_dur}")
    if high_dur:
        estres_parts.append(f"Alta {high_dur}")
    if estres_parts:
        metrics["estres_resumen_humano"] = " · ".join(estres_parts)

    # Foco de carga
    foco = None
    al = load_balance.get("monthlyLoadAerobicLow")
    ah = load_balance.get("monthlyLoadAerobicHigh")
    an = load_balance.get("monthlyLoadAnaerobic")
    al_max = load_balance.get("monthlyLoadAerobicLowTargetMax")
    ah_max = load_balance.get("monthlyLoadAerobicHighTargetMax")
    an_max = load_balance.get("monthlyLoadAnaerobicTargetMax")

    try:
        if None not in (al, ah, an, al_max, ah_max, an_max):
            if al > al_max and ah > ah_max and an > an_max:
                foco = "Por encima de los objetivos"
    except Exception:
        pass

    if foco:
        metrics["foco_de_carga_texto"] = foco

    # Estado de entreno: resumen más Garmin
    training_status_es = metrics.get("training_status_es")
    vo2 = metrics.get("vo2max")
    vo2_label = metrics.get("vo2max_label")
    vfc_factor = metrics.get("predisposicion_factor_vfc_ms")
    acute = metrics.get("acute_load")
    acute_es = metrics.get("acute_load_status_es")

    et_parts = []
    if training_status_es:
        et_parts.append(training_status_es)
    if vo2 is not None:
        vo2_txt = f"VO2 máximo {int(round(float(vo2)))}"
        if vo2_label:
            vo2_txt += f" ({vo2_label})"
        et_parts.append(vo2_txt)
    if vfc_factor is not None:
        estado_vfc = metrics.get("estado_vfc")
        vfc_txt = f"Estado de VFC {int(round(float(vfc_factor)))} ms"
        if estado_vfc:
            vfc_txt += f" ({estado_vfc})"
        et_parts.append(vfc_txt)
    if acute is not None:
        acute_txt = f"Carga aguda {int(round(float(acute)))}"
        if acute_es:
            acute_txt += f" ({acute_es})"
        et_parts.append(acute_txt)
    if foco:
        et_parts.append(f"Foco de carga {foco}")
    if et_parts:
        metrics["estado_entreno_resumen_humano"] = " · ".join(et_parts)

    # Labels visibles
    if "ES_FIELD_LABELS" in globals():
        ES_FIELD_LABELS.update({
            "calorias_activas": "Calorías activas",
            "calorias_en_reposo": "Calorías en reposo",
            "calorias_totales": "Total de calorías quemadas",
            "calorias_resumen_humano": "Resumen humano de calorías",
            "pasos_resumen_humano": "Resumen humano de pasos",
            "pisos_subidos": "Subidos",
            "pisos_bajados": "Bajados",
            "pisos_objetivo": "Objetivo de pisos",
            "pisos_resumen_humano": "Resumen humano de pisos",
            "minutos_intensidad_total_semanal": "Minutos de intensidad semanales",
            "minutos_intensidad_moderados_semanal": "Minutos moderados semanales",
            "minutos_intensidad_altos_semanal": "Minutos altos semanales",
            "minutos_intensidad_objetivo_semanal": "Objetivo semanal de minutos de intensidad",
            "minutos_intensidad_resumen_humano": "Resumen humano de minutos de intensidad",
            "estres_resumen_humano": "Resumen humano de estrés",
            "foco_de_carga_texto": "Foco de carga",
            "estado_entreno_resumen_humano": "Resumen humano de estado de entreno",
        })

    return snap
# === GARMIN UI TEXTS PATCH END ===


# === MCPX ACTIVITY DEEP PATCH START ===
_ACTIVITY_SUMMARY_KEYS = [
    "distance",
    "duration",
    "elapsedDuration",
    "movingDuration",
    "calories",
    "activityTrainingLoad",
    "trainingEffect",
    "anaerobicTrainingEffect",
    "trainingEffectLabel",
    "aerobicTrainingEffectMessage",
    "anaerobicTrainingEffectMessage",
    "averageHR",
    "maxHR",
    "minHR",
    "averageSpeed",
    "recoveryHeartRate",
    "averageMovingSpeed",
    "maxSpeed",
    "avgGradeAdjustedSpeed",
    "averagePower",
    "maxPower",
    "minPower",
    "normalizedPower",
    "totalWork",
    "averageRunCadence",
    "maxRunCadence",
    "groundContactTime",
    "verticalOscillation",
    "verticalRatio",
    "strideLength",
    "steps",
    "averageTemperature",
    "maxTemperature",
    "minTemperature",
    "avgElevation",
    "maxElevation",
    "minElevation",
    "elevationGain",
    "elevationLoss",
    "beginPotentialStamina",
    "endPotentialStamina",
    "minAvailableStamina",
    "differenceBodyBattery",
    "waterEstimated",
    "moderateIntensityMinutes",
    "vigorousIntensityMinutes",
]

_ACTIVITY_TRANSPORT_TYPES = {"motorcycling", "driving", "car", "automotive"}
_ACTIVITY_ENDURANCE_TYPES = {"running", "treadmill_running", "walking", "hiking", "trail_running", "track_running"}
_ACTIVITY_STRENGTH_TYPES = {"strength_training"}
_ACTIVITY_CYCLING_TYPES = {"cycling", "indoor_cycling", "mountain_biking", "road_biking", "virtual_ride"}
_ACTIVITY_SWIM_TYPES = {"lap_swimming", "open_water_swimming", "swimming"}


def _activity_type_key_from_payload(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None
    for key in ("activityTypeDTO", "activityType"):
        value = payload.get(key)
        if isinstance(value, dict) and value.get("typeKey"):
            return str(value.get("typeKey"))
    return None


def _activity_family(activity_type: str | None) -> str:
    if not activity_type:
        return "other"
    if activity_type in _ACTIVITY_ENDURANCE_TYPES:
        return "endurance"
    if activity_type in _ACTIVITY_STRENGTH_TYPES:
        return "strength"
    if activity_type in _ACTIVITY_CYCLING_TYPES:
        return "cycling"
    if activity_type in _ACTIVITY_SWIM_TYPES:
        return "swimming"
    if activity_type in _ACTIVITY_TRANSPORT_TYPES:
        return "transport"
    return activity_type


def _pick_activity_summary(summary: Any) -> dict[str, Any]:
    if not isinstance(summary, dict):
        return {}
    return {key: summary.get(key) for key in _ACTIVITY_SUMMARY_KEYS if summary.get(key) is not None}


def _pick_activity_metadata(metadata: Any) -> dict[str, Any]:
    if not isinstance(metadata, dict):
        return {}
    keys = [
        "lapCount",
        "hasChartData",
        "hasPolyline",
        "hasHrTimeInZones",
        "hasPowerTimeInZones",
        "hasSplits",
        "hasIntensityIntervals",
        "manufacturer",
        "fileFormat",
        "elevationCorrected",
        "trimmed",
        "personalRecord",
        "favorite",
        "associatedWorkoutId",
        "videoUrl",
    ]
    return {key: metadata.get(key) for key in keys if metadata.get(key) is not None}


def _extract_metric_descriptors(details: Any) -> list[dict[str, Any]]:
    if not isinstance(details, dict):
        return []
    out: list[dict[str, Any]] = []
    for descriptor in details.get("metricDescriptors") or []:
        if not isinstance(descriptor, dict):
            continue
        unit = descriptor.get("unit") or {}
        out.append({
            "metrics_index": descriptor.get("metricsIndex"),
            "key": descriptor.get("key"),
            "unit": unit.get("key") if isinstance(unit, dict) else None,
        })
    return out


def _extract_detail_counts(details: Any) -> dict[str, Any]:
    if not isinstance(details, dict):
        return {}
    polyline = None
    geo = details.get("geoPolylineDTO")
    if isinstance(geo, dict):
        polyline = geo.get("polyline")
    return {
        "details_available": details.get("detailsAvailable"),
        "measurement_count": details.get("measurementCount"),
        "metrics_count": details.get("metricsCount"),
        "total_metrics_count": details.get("totalMetricsCount"),
        "heart_rate_samples": len(details.get("heartRateDTOs") or []) if isinstance(details.get("heartRateDTOs"), list) else 0,
        "polyline_points": len(polyline) if isinstance(polyline, list) else 0,
    }


def _extract_metric_values_from_row(row: Any) -> list[Any]:
    if isinstance(row, dict):
        metrics = row.get("metrics")
        return metrics if isinstance(metrics, list) else []
    return row if isinstance(row, list) else []


def _compact_activity_time_series(details: Any, max_samples: int = 200) -> dict[str, Any]:
    if not isinstance(details, dict):
        return {
            "metric_descriptors": [],
            "sample_count": 0,
            "samples_returned": 0,
            "samples": [],
        }

    max_samples = max(1, min(2000, int(max_samples)))
    descriptors = _extract_metric_descriptors(details)
    rows = details.get("activityDetailMetrics") or []
    samples: list[dict[str, Any]] = []

    for row in rows[:max_samples]:
        values = _extract_metric_values_from_row(row)
        mapped: dict[str, Any] = {}
        for descriptor in descriptors:
            raw_index = descriptor.get("metrics_index")
            try:
                index = int(raw_index)
            except Exception:
                continue
            if index < 0 or index >= len(values):
                continue
            value = values[index]
            if value is None:
                continue
            key = descriptor.get("key") or f"metric_{index}"
            mapped[key] = value
        if mapped:
            samples.append(mapped)

    return {
        "metric_descriptors": descriptors,
        "sample_count": len(rows) if isinstance(rows, list) else 0,
        "samples_returned": len(samples),
        "samples": samples,
    }


def _extract_split_counts(splits: Any, typed_splits: Any, split_summaries: Any) -> dict[str, Any]:
    lap_count = 0
    typed_count = 0
    split_summary_count = 0

    if isinstance(splits, dict) and isinstance(splits.get("lapDTOs"), list):
        lap_count = len(splits.get("lapDTOs") or [])
    if isinstance(typed_splits, dict) and isinstance(typed_splits.get("splits"), list):
        typed_count = len(typed_splits.get("splits") or [])
    if isinstance(split_summaries, dict) and isinstance(split_summaries.get("splitSummaries"), list):
        split_summary_count = len(split_summaries.get("splitSummaries") or [])

    return {
        "laps": lap_count,
        "typed_splits": typed_count,
        "split_summaries": split_summary_count,
    }


def _exercise_set_count(exercise_sets: Any) -> int:
    if isinstance(exercise_sets, dict) and isinstance(exercise_sets.get("exerciseSets"), list):
        return len(exercise_sets.get("exerciseSets") or [])
    return 0


def _to_float_or_none(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except Exception:
        return None


def _normalize_strength_weight_to_kg(value: Any) -> float | None:
    raw = _to_float_or_none(value)
    if raw is None:
        return None
    # En Garmin fuerza suele venir en gramos: 45000 -> 45.0 kg
    if raw >= 1000:
        return raw / 1000.0
    return raw


def _best_exercise_guess(item: dict[str, Any]) -> tuple[str, float | None]:
    exercises = item.get("exercises") or []
    if not isinstance(exercises, list) or not exercises:
        return ("UNKNOWN", None)

    best = None
    best_prob = None
    for ex in exercises:
        if not isinstance(ex, dict):
            continue
        cat = ex.get("category") or ex.get("name") or "UNKNOWN"
        prob = _to_float_or_none(ex.get("probability"))
        if best is None:
            best = cat
            best_prob = prob
            continue
        if prob is not None and (best_prob is None or prob > best_prob):
            best = cat
            best_prob = prob

    return (best or "UNKNOWN", best_prob)


def _summarize_strength_sets(exercise_sets_payload: Any) -> dict[str, Any] | None:
    if not isinstance(exercise_sets_payload, dict):
        return None

    exercise_sets = exercise_sets_payload.get("exerciseSets") or []
    total_sets_raw = exercise_sets_payload.get("totalSets")
    active_sets_raw = exercise_sets_payload.get("activeSets")

    per_set = []
    grouped: dict[str, dict[str, Any]] = {}

    total_reps = 0.0
    total_volume_kg = 0.0
    max_weight_kg = None
    active_sets_count = 0
    active_time_s = 0.0
    rest_time_s = 0.0

    if isinstance(exercise_sets, list):
        for idx, item in enumerate(exercise_sets):
            if not isinstance(item, dict):
                continue

            reps = _to_float_or_none(item.get("repetitionCount")) or 0.0
            weight_kg = _normalize_strength_weight_to_kg(item.get("weight")) or 0.0
            duration_s = _to_float_or_none(item.get("duration"))
            set_type = item.get("setType")
            start_time = item.get("startTime")
            guess, prob = _best_exercise_guess(item)
            volume_kg = reps * weight_kg

            if set_type == "ACTIVE":
                active_sets_count += 1
                if duration_s is not None:
                    active_time_s += duration_s
            elif set_type == "REST":
                if duration_s is not None:
                    rest_time_s += duration_s

            total_reps += reps
            total_volume_kg += volume_kg
            if max_weight_kg is None or weight_kg > max_weight_kg:
                max_weight_kg = weight_kg

            per_set.append({
                "set_index": idx,
                "exercise_guess": guess,
                "exercise_guess_probability": prob,
                "set_type": set_type,
                "start_time": start_time,
                "duration_s": duration_s,
                "reps": reps,
                "weight_kg": weight_kg,
                "volume_kg": volume_kg,
                "exercise_candidates": item.get("exercises"),
            })

            if set_type == "ACTIVE":
                row = grouped.setdefault(guess, {
                    "exercise": guess,
                    "sets": 0,
                    "active_sets": 0,
                    "reps": 0.0,
                    "max_weight_kg": None,
                    "volume_kg": 0.0,
                })
                row["sets"] += 1
                row["active_sets"] += 1
                row["reps"] += reps
                row["volume_kg"] += volume_kg
                if row["max_weight_kg"] is None or weight_kg > row["max_weight_kg"]:
                    row["max_weight_kg"] = weight_kg

    top_exercises = sorted(
        grouped.values(),
        key=lambda x: (x.get("volume_kg") or 0.0, x.get("sets") or 0),
        reverse=True,
    )

    return {
        "exercise_set_count": _exercise_set_count(exercise_sets_payload),
        "total_sets_raw": total_sets_raw,
        "active_sets_raw": active_sets_raw,
        "active_sets_count_estimated": active_sets_count,
        "active_time_s_estimated": active_time_s,
        "rest_time_s_estimated": rest_time_s,
        "total_reps_estimated": total_reps,
        "total_volume_kg_estimated": total_volume_kg,
        "max_weight_kg_seen": max_weight_kg,
        "top_exercises": top_exercises[:15],
        "per_set": per_set,
    }


def _sleep_with_jitter(base_seconds: float) -> None:
    import random
    import time
    time.sleep(base_seconds + random.uniform(0, 0.35))


def _call_with_retries(api: Garmin, method_name: str, *args: Any, retries: int = 2, **kwargs: Any) -> tuple[Any, str | None]:
    last_err: str | None = None

    for attempt in range(retries + 1):
        value, err = _optional_call_first(api, (method_name,), *args, **kwargs)
        if value is not None:
            return value, None

        last_err = err
        err_text = (err or "").lower()

        retryable = any(token in err_text for token in [
            "502",
            "503",
            "504",
            "bad gateway",
            "gateway timeout",
            "cloudflare",
            "temporarily unavailable",
            "connection",
            "timeout",
        ])

        if not retryable or attempt >= retries:
            return value, last_err

        _sleep_with_jitter(0.8 * (attempt + 1))

    return None, last_err


def _fetch_activity_bundle(api: Garmin, activity_id: str, include_time_series: bool = False, max_samples: int = 200) -> dict[str, Any]:
    activity, activity_err = _call_with_retries(api, "get_activity", activity_id, retries=1)
    details, details_err = _call_with_retries(api, "get_activity_details", activity_id, retries=2)
    splits, splits_err = _call_with_retries(api, "get_activity_splits", activity_id, retries=1)
    typed_splits, typed_splits_err = _call_with_retries(api, "get_activity_typed_splits", activity_id, retries=1)
    split_summaries, split_summaries_err = _call_with_retries(api, "get_activity_split_summaries", activity_id, retries=1)
    weather, weather_err = _call_with_retries(api, "get_activity_weather", activity_id, retries=1)
    hr_zones, hr_zones_err = _call_with_retries(api, "get_activity_hr_in_timezones", activity_id, retries=1)
    power_zones, power_zones_err = _call_with_retries(api, "get_activity_power_in_timezones", activity_id, retries=1)
    exercise_sets, exercise_sets_err = _call_with_retries(api, "get_activity_exercise_sets", activity_id, retries=1)
    gear, gear_err = _call_with_retries(api, "get_activity_gear", activity_id, retries=1)

    activity_type = _activity_type_key_from_payload(activity or {})
    summary = (activity or {}).get("summaryDTO") if isinstance(activity, dict) else {}
    metadata = (activity or {}).get("metadataDTO") if isinstance(activity, dict) else {}

    bundle: dict[str, Any] = {
        "activity_id": activity_id,
        "activity_name": (activity or {}).get("activityName") if isinstance(activity, dict) else None,
        "activity_type": activity_type,
        "activity_family": _activity_family(activity_type),
        "start_time_local": (summary or {}).get("startTimeLocal") or ((activity or {}).get("startTimeLocal") if isinstance(activity, dict) else None),
        "summary": _pick_activity_summary(summary),
        "metadata": _pick_activity_metadata(metadata),
        "detail_metric_descriptors": _extract_metric_descriptors(details),
        "detail_counts": _extract_detail_counts(details),
        "split_counts": _extract_split_counts(splits, typed_splits, split_summaries),
        "laps": (splits or {}).get("lapDTOs") if isinstance(splits, dict) else None,
        "events": (splits or {}).get("eventDTOs") if isinstance(splits, dict) else None,
        "typed_splits": (typed_splits or {}).get("splits") if isinstance(typed_splits, dict) else None,
        "split_summaries": (split_summaries or {}).get("splitSummaries") if isinstance(split_summaries, dict) else None,
        "weather": weather if isinstance(weather, dict) else None,
        "hr_time_in_zones": hr_zones if isinstance(hr_zones, list) else None,
        "power_time_in_zones": power_zones if isinstance(power_zones, list) else None,
        "exercise_sets": (exercise_sets or {}).get("exerciseSets") if isinstance(exercise_sets, dict) else None,
        "exercise_set_count": _exercise_set_count(exercise_sets),
        "strength_summary": _summarize_strength_sets(exercise_sets),
        "gear": gear if isinstance(gear, list) else None,
        "gear_count": len(gear) if isinstance(gear, list) else 0,
        "available_sections": {
            "activity": activity is not None,
            "details": details is not None,
            "splits": splits is not None,
            "typed_splits": typed_splits is not None,
            "split_summaries": split_summaries is not None,
            "weather": weather is not None,
            "hr_zones": hr_zones is not None,
            "power_zones": power_zones is not None,
            "exercise_sets": exercise_sets is not None,
            "gear": gear is not None,
        },
        "source_errors": {
            "activity": activity_err,
            "details": details_err,
            "splits": splits_err,
            "typed_splits": typed_splits_err,
            "split_summaries": split_summaries_err,
            "weather": weather_err,
            "hr_zones": hr_zones_err,
            "power_zones": power_zones_err,
            "exercise_sets": exercise_sets_err,
            "gear": gear_err,
        },
    }

    if include_time_series:
        bundle["time_series"] = _compact_activity_time_series(details, max_samples=max_samples)

    return bundle


@mcp.tool
def get_activity_full(activity_id: str, include_time_series: bool = False, max_samples: int = 200) -> dict[str, Any]:
    """Actividad completa con resumen, vueltas, clima, zonas, material y series temporales opcionales."""
    max_samples = max(1, min(2000, int(max_samples)))
    with FETCH_LOCK:
        api = _get_api()
        return _fetch_activity_bundle(api, str(activity_id), include_time_series=include_time_series, max_samples=max_samples)


@mcp.tool
def get_activity_time_series(activity_id: str, max_samples: int = 300) -> dict[str, Any]:
    """Serie temporal compacta de una actividad con métricas por muestra."""
    max_samples = max(1, min(2000, int(max_samples)))
    with FETCH_LOCK:
        api = _get_api()
        details, err = _call_with_retries(api, "get_activity_details", str(activity_id), retries=2)
        if details is None:
            raise RuntimeError(err or "No pude leer los detalles de la actividad")
        result = _compact_activity_time_series(details, max_samples=max_samples)
        result["activity_id"] = str(activity_id)
        result["detail_counts"] = _extract_detail_counts(details)
        return result


@mcp.tool
def get_recent_activities_full(limit: int = 8) -> list[dict[str, Any]]:
    """Actividades recientes con resumen completo, vueltas, clima, zonas, material y sets."""
    limit = max(1, min(12, int(limit)))
    with FETCH_LOCK:
        api = _get_api()
        activities, err = _optional_call_first(api, ("get_activities",), 0, limit)
        if activities is None:
            raise RuntimeError(err or "No pude leer las actividades recientes")

        activity_ids: list[str] = []
        for activity in activities[:limit]:
            if not isinstance(activity, dict):
                continue
            activity_id = activity.get("activityId")
            if activity_id is None:
                continue
            activity_ids.append(str(activity_id))

        return [_fetch_activity_bundle(api, activity_id, include_time_series=False) for activity_id in activity_ids]
# === MCPX ACTIVITY DEEP PATCH END ===


# === MCPX ALL SPORTS RAW TOOLS START ===

def _available_summary_keys(activity: Any) -> list[str]:
    if not isinstance(activity, dict):
        return []
    summary = activity.get("summaryDTO") or {}
    if not isinstance(summary, dict):
        return []
    return sorted(summary.keys())


def _available_metadata_keys(activity: Any) -> list[str]:
    if not isinstance(activity, dict):
        return []
    metadata = activity.get("metadataDTO") or {}
    if not isinstance(metadata, dict):
        return []
    return sorted(metadata.keys())


def _available_detail_metric_keys(details: Any) -> list[str]:
    out: list[str] = []
    if not isinstance(details, dict):
        return out
    for d in details.get("metricDescriptors") or []:
        if not isinstance(d, dict):
            continue
        key = d.get("key")
        if key:
            out.append(str(key))
    return sorted(out)


def _fetch_activity_all_data(api: Garmin, activity_id: str, include_time_series: bool = False, max_samples: int = 500) -> dict[str, Any]:
    activity, activity_err = _call_with_retries(api, "get_activity", activity_id, retries=1)
    details, details_err = _call_with_retries(api, "get_activity_details", activity_id, retries=2)
    splits, splits_err = _call_with_retries(api, "get_activity_splits", activity_id, retries=1)
    typed_splits, typed_splits_err = _call_with_retries(api, "get_activity_typed_splits", activity_id, retries=1)
    split_summaries, split_summaries_err = _call_with_retries(api, "get_activity_split_summaries", activity_id, retries=1)
    weather, weather_err = _call_with_retries(api, "get_activity_weather", activity_id, retries=1)
    hr_zones, hr_zones_err = _call_with_retries(api, "get_activity_hr_in_timezones", activity_id, retries=1)
    power_zones, power_zones_err = _call_with_retries(api, "get_activity_power_in_timezones", activity_id, retries=1)
    exercise_sets, exercise_sets_err = _call_with_retries(api, "get_activity_exercise_sets", activity_id, retries=1)
    gear, gear_err = _call_with_retries(api, "get_activity_gear", activity_id, retries=1)

    compact = _fetch_activity_bundle(api, activity_id, include_time_series=include_time_series, max_samples=max_samples)

    compact["available_summary_keys"] = _available_summary_keys(activity)
    compact["available_metadata_keys"] = _available_metadata_keys(activity)
    compact["available_detail_metric_keys"] = _available_detail_metric_keys(details)

    compact["raw_payloads"] = {
        "activity_raw": activity,
        "details_raw": details,
        "splits_raw": splits,
        "typed_splits_raw": typed_splits,
        "split_summaries_raw": split_summaries,
        "weather_raw": weather,
        "hr_time_in_zones_raw": hr_zones,
        "power_time_in_zones_raw": power_zones,
        "exercise_sets_raw": exercise_sets,
        "gear_raw": gear,
    }

    compact["raw_payload_errors"] = {
        "activity": activity_err,
        "details": details_err,
        "splits": splits_err,
        "typed_splits": typed_splits_err,
        "split_summaries": split_summaries_err,
        "weather": weather_err,
        "hr_zones": hr_zones_err,
        "power_zones": power_zones_err,
        "exercise_sets": exercise_sets_err,
        "gear": gear_err,
    }

    return compact


@mcp.tool
def get_activity_all_data(activity_id: str, include_time_series: bool = False, max_samples: int = 500) -> dict[str, Any]:
    """Devuelve todos los payloads crudos y el bundle compacto de una actividad, sin filtrar por deporte."""
    max_samples = max(1, min(2000, int(max_samples)))
    with FETCH_LOCK:
        api = _get_api()
        return _fetch_activity_all_data(api, str(activity_id), include_time_series=include_time_series, max_samples=max_samples)


@mcp.tool
def get_recent_activities_catalog(limit: int = 12) -> list[dict[str, Any]]:
    """Catálogo reciente de actividades para elegir activity_id y deporte."""
    limit = max(1, min(30, int(limit)))
    with FETCH_LOCK:
        api = _get_api()
        activities, err = _optional_call_first(api, ("get_activities",), 0, limit)
        if activities is None:
            raise RuntimeError(err or "No pude leer las actividades recientes")

        out: list[dict[str, Any]] = []
        for activity in activities[:limit]:
            if not isinstance(activity, dict):
                continue
            activity_type = activity.get("activityType") or activity.get("activityTypeDTO") or {}
            out.append({
                "activity_id": activity.get("activityId"),
                "activity_name": activity.get("activityName"),
                "activity_type": activity_type.get("typeKey"),
                "activity_family": _activity_family(activity_type.get("typeKey")),
                "start_time_local": activity.get("startTimeLocal"),
            })
        return out


@mcp.tool
def get_recent_activities_all_data(limit: int = 3, include_time_series: bool = False, max_samples: int = 300) -> list[dict[str, Any]]:
    """Devuelve todos los payloads crudos para varias actividades recientes. Úsalo con límites pequeños."""
    limit = max(1, min(8, int(limit)))
    max_samples = max(1, min(2000, int(max_samples)))
    with FETCH_LOCK:
        api = _get_api()
        activities, err = _optional_call_first(api, ("get_activities",), 0, limit)
        if activities is None:
            raise RuntimeError(err or "No pude leer las actividades recientes")

        out: list[dict[str, Any]] = []
        for activity in activities[:limit]:
            if not isinstance(activity, dict):
                continue
            activity_id = activity.get("activityId")
            if activity_id is None:
                continue
            out.append(_fetch_activity_all_data(api, str(activity_id), include_time_series=include_time_series, max_samples=max_samples))
        return out

# === MCPX ALL SPORTS RAW TOOLS END ===


# === MCPX SPORT PROFILE TOOLS START ===

def _pick_keys(source: Any, keys: list[str]) -> dict[str, Any]:
    if not isinstance(source, dict):
        return {}
    return {k: source.get(k) for k in keys if source.get(k) is not None}


def _sport_profile_running_like(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    return {
        "sport_profile_type": "running_like",
        "primary_metrics": _pick_keys(summary, [
            "distance",
            "duration",
            "elapsedDuration",
            "movingDuration",
            "averageHR",
            "maxHR",
            "averageSpeed",
            "averageMovingSpeed",
            "maxSpeed",
            "averagePower",
            "maxPower",
            "normalizedPower",
            "averageRunCadence",
            "maxRunCadence",
            "groundContactTime",
            "verticalOscillation",
            "verticalRatio",
            "strideLength",
            "steps",
            "elevationGain",
            "elevationLoss",
            "avgElevation",
            "averageTemperature",
            "maxTemperature",
            "minTemperature",
            "activityTrainingLoad",
            "trainingEffect",
            "anaerobicTrainingEffect",
            "trainingEffectLabel",
            "beginPotentialStamina",
            "endPotentialStamina",
            "minAvailableStamina",
            "moderateIntensityMinutes",
            "vigorousIntensityMinutes",
            "waterEstimated",
        ]),
        "detail_metric_keys": bundle.get("available_detail_metric_keys") or [],
        "detail_counts": bundle.get("detail_counts") or {},
        "split_counts": bundle.get("split_counts") or {},
        "hr_time_in_zones": bundle.get("hr_time_in_zones"),
        "power_time_in_zones": bundle.get("power_time_in_zones"),
        "weather": bundle.get("weather"),
        "gear": bundle.get("gear"),
    }


def _sport_profile_strength(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    strength_summary = bundle.get("strength_summary") or {}
    return {
        "sport_profile_type": "strength",
        "primary_metrics": _pick_keys(summary, [
            "duration",
            "elapsedDuration",
            "movingDuration",
            "averageHR",
            "maxHR",
            "averageTemperature",
            "maxTemperature",
            "minTemperature",
            "activityTrainingLoad",
            "trainingEffect",
            "anaerobicTrainingEffect",
            "trainingEffectLabel",
            "moderateIntensityMinutes",
            "vigorousIntensityMinutes",
            "calories",
            "waterEstimated",
            "steps",
        ]),
        "strength_summary": strength_summary,
        "hr_time_in_zones": bundle.get("hr_time_in_zones"),
        "weather": bundle.get("weather"),
    }


def _sport_profile_cycling(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    return {
        "sport_profile_type": "cycling",
        "primary_metrics": _pick_keys(summary, [
            "distance",
            "duration",
            "elapsedDuration",
            "movingDuration",
            "averageHR",
            "maxHR",
            "averageSpeed",
            "averageMovingSpeed",
            "maxSpeed",
            "averagePower",
            "maxPower",
            "normalizedPower",
            "totalWork",
            "elevationGain",
            "elevationLoss",
            "avgElevation",
            "averageTemperature",
            "activityTrainingLoad",
            "trainingEffect",
            "anaerobicTrainingEffect",
            "trainingEffectLabel",
            "moderateIntensityMinutes",
            "vigorousIntensityMinutes",
            "waterEstimated",
        ]),
        "detail_metric_keys": bundle.get("available_detail_metric_keys") or [],
        "hr_time_in_zones": bundle.get("hr_time_in_zones"),
        "power_time_in_zones": bundle.get("power_time_in_zones"),
        "weather": bundle.get("weather"),
        "gear": bundle.get("gear"),
    }


def _sport_profile_swimming(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    return {
        "sport_profile_type": "swimming",
        "primary_metrics": _pick_keys(summary, [
            "distance",
            "duration",
            "elapsedDuration",
            "movingDuration",
            "averageHR",
            "maxHR",
            "averageSpeed",
            "maxSpeed",
            "calories",
            "activityTrainingLoad",
            "trainingEffect",
            "anaerobicTrainingEffect",
            "trainingEffectLabel",
            "moderateIntensityMinutes",
            "vigorousIntensityMinutes",
        ]),
        "detail_metric_keys": bundle.get("available_detail_metric_keys") or [],
        "hr_time_in_zones": bundle.get("hr_time_in_zones"),
    }


def _sport_profile_transport(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    return {
        "sport_profile_type": "transport",
        "primary_metrics": _pick_keys(summary, [
            "distance",
            "duration",
            "elapsedDuration",
            "movingDuration",
            "averageSpeed",
            "maxSpeed",
            "calories",
            "steps",
        ]),
        "note": "Actividad informativa, no perfil principal de entrenamiento."
    }


def _sport_profile_other(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    return {
        "sport_profile_type": "other",
        "primary_metrics": summary,
        "detail_metric_keys": bundle.get("available_detail_metric_keys") or [],
        "hr_time_in_zones": bundle.get("hr_time_in_zones"),
        "power_time_in_zones": bundle.get("power_time_in_zones"),
        "weather": bundle.get("weather"),
        "gear": bundle.get("gear"),
    }


def _build_sport_profile(bundle: dict[str, Any]) -> dict[str, Any]:
    activity_type = bundle.get("activity_type")
    family = bundle.get("activity_family")

    if family == "strength":
        return _sport_profile_strength(bundle)
    if family == "cycling":
        return _sport_profile_cycling(bundle)
    if family == "swimming":
        return _sport_profile_swimming(bundle)
    if family == "transport":
        return _sport_profile_transport(bundle)
    if family == "endurance" or activity_type in {"walking", "cardio", "elliptical", "treadmill_running", "running", "hiking"}:
        return _sport_profile_running_like(bundle)
    return _sport_profile_other(bundle)


@mcp.tool
def get_activity_sport_profile(activity_id: str, include_time_series: bool = False, max_samples: int = 300) -> dict[str, Any]:
    """Perfil interpretado por deporte usando todos los datos disponibles de la actividad."""
    max_samples = max(1, min(2000, int(max_samples)))
    with FETCH_LOCK:
        api = _get_api()
        bundle = _fetch_activity_all_data(api, str(activity_id), include_time_series=include_time_series, max_samples=max_samples)
        profile = _build_sport_profile(bundle)
        return {
            "activity_id": bundle.get("activity_id"),
            "activity_name": bundle.get("activity_name"),
            "activity_type": bundle.get("activity_type"),
            "activity_family": bundle.get("activity_family"),
            "start_time_local": bundle.get("start_time_local"),
            "sport_profile": profile,
            "source_errors": bundle.get("source_errors"),
            "raw_payload_errors": bundle.get("raw_payload_errors"),
        }


@mcp.tool
def get_recent_activity_sport_profiles(limit: int = 8) -> list[dict[str, Any]]:
    """Perfiles interpretados por deporte para actividades recientes."""
    limit = max(1, min(12, int(limit)))
    with FETCH_LOCK:
        api = _get_api()
        activities, err = _optional_call_first(api, ("get_activities",), 0, limit)
        if activities is None:
            raise RuntimeError(err or "No pude leer las actividades recientes")

        out: list[dict[str, Any]] = []
        for activity in activities[:limit]:
            if not isinstance(activity, dict):
                continue
            activity_id = activity.get("activityId")
            if activity_id is None:
                continue
            bundle = _fetch_activity_all_data(api, str(activity_id), include_time_series=False, max_samples=300)
            out.append({
                "activity_id": bundle.get("activity_id"),
                "activity_name": bundle.get("activity_name"),
                "activity_type": bundle.get("activity_type"),
                "activity_family": bundle.get("activity_family"),
                "start_time_local": bundle.get("start_time_local"),
                "sport_profile": _build_sport_profile(bundle),
                "source_errors": bundle.get("source_errors"),
                "raw_payload_errors": bundle.get("raw_payload_errors"),
            })
        return out

# === MCPX SPORT PROFILE TOOLS END ===


# === MCPX VISIBLE METRICS PATCH START ===

def _raw_summary_from_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    raw_payloads = bundle.get("raw_payloads") or {}
    activity_raw = raw_payloads.get("activity_raw") or {}
    summary = activity_raw.get("summaryDTO") or {}
    return summary if isinstance(summary, dict) else {}


def _format_speed_as_pace(value: Any) -> str | None:
    try:
        mps = float(value)
        if mps <= 0:
            return None
        total_seconds = 1000.0 / mps
        minutes = int(total_seconds // 60)
        seconds = int(round(total_seconds % 60))
        if seconds == 60:
            minutes += 1
            seconds = 0
        return f"{minutes}:{seconds:02d} /km"
    except Exception:
        return None


def _format_celsius(value: Any) -> str | None:
    try:
        return f"{float(value):.1f} °C"
    except Exception:
        return None


def _format_meters(value: Any) -> str | None:
    try:
        return f"{float(value):.2f} m"
    except Exception:
        return None


def _format_centimeters(value: Any) -> str | None:
    try:
        return f"{float(value):.2f} cm"
    except Exception:
        return None


def _format_milliseconds(value: Any) -> str | None:
    try:
        return f"{float(value):.1f} ms"
    except Exception:
        return None


def _format_spm(value: Any) -> str | None:
    try:
        return f"{float(value):.1f} spm"
    except Exception:
        return None


def _format_watts(value: Any) -> str | None:
    try:
        return f"{float(value):.0f} W"
    except Exception:
        return None


def _format_kilograms(value: Any) -> str | None:
    try:
        return f"{float(value):.0f} kg"
    except Exception:
        return None


def _format_ppm(value: Any) -> str | None:
    try:
        return f"{float(value):.0f} ppm"
    except Exception:
        return None


def _format_percent_plain(value: Any) -> str | None:
    try:
        return f"{float(value):.2f}"
    except Exception:
        return None


def _drop_none_deep(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            cleaned = _drop_none_deep(v)
            if cleaned is None:
                continue
            if cleaned == {} or cleaned == []:
                continue
            out[k] = cleaned
        return out
    if isinstance(value, list):
        out = []
        for item in value:
            cleaned = _drop_none_deep(item)
            if cleaned is None:
                continue
            out.append(cleaned)
        return out
    return value


def _training_label_es(value: Any) -> Any:
    mapping = {
        "VO2MAX": "VO2 máximo",
        "LACTATE_THRESHOLD": "Umbral de lactato",
        "TEMPO": "Tempo",
        "ANAEROBIC_CAPACITY": "Capacidad anaeróbica",
        "AEROBIC_BASE": "Base aeróbica",
        "RECOVERY": "Recuperación",
        "THRESHOLD": "Umbral",
    }
    if value is None:
        return None
    return mapping.get(str(value), value)


def _format_seconds_mmss(value: Any) -> str | None:
    try:
        total = int(round(float(value)))
    except Exception:
        return None
    m = total // 60
    s = total % 60
    return f"{m}:{s:02d}"


def _format_percentage(value: Any) -> str | None:
    try:
        return f"{float(value):.0f}%"
    except Exception:
        return None


def _hr_zone_label_es(zone_number: Any) -> str | None:
    mapping = {
        1: "Calentamiento",
        2: "Suave",
        3: "Aeróbica",
        4: "Umbral",
        5: "Máximo",
    }
    try:
        return mapping.get(int(zone_number))
    except Exception:
        return None


def _power_zone_label_es(zone_number: Any) -> str | None:
    mapping = {
        1: "Fácil",
        2: "Moderado",
        3: "Tempo",
        4: "Intervalo largo",
        5: "Intervalo corto",
    }
    try:
        return mapping.get(int(zone_number))
    except Exception:
        return None


def _format_zone_rows(rows: Any, zone_type: str = "hr") -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        return []

    total_secs = 0.0
    for row in rows:
        if isinstance(row, dict):
            try:
                total_secs += float(row.get("secsInZone") or 0)
            except Exception:
                pass

    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue

        zone_number = row.get("zoneNumber")
        secs = row.get("secsInZone")
        low = row.get("zoneLowBoundary")

        try:
            pct = (float(secs) / total_secs * 100.0) if total_secs > 0 else 0.0
        except Exception:
            pct = None

        label = _hr_zone_label_es(zone_number) if zone_type == "hr" else _power_zone_label_es(zone_number)

        out.append({
            "Zona": f"Zona {zone_number}" if zone_number is not None else None,
            "Límite inferior": low,
            "Etiqueta": label,
            "Tiempo": _format_seconds_mmss(secs),
            "Porcentaje": _format_percentage(pct) if pct is not None else None,
            "secs_raw": secs,
        })

    return out


def _format_distance_km(value: Any) -> str | None:
    try:
        return f"{float(value)/1000.0:.2f} km"
    except Exception:
        return None


def _format_distance_km_plain(value: Any) -> float | None:
    try:
        return round(float(value) / 1000.0, 2)
    except Exception:
        return None


def _safe_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except Exception:
        return None


def _extract_lap_list(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    laps = bundle.get("laps")
    return laps if isinstance(laps, list) else []


def _visible_laps_or_segments(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    laps = _extract_lap_list(bundle)
    out = []

    for idx, lap in enumerate(laps, 1):
        if not isinstance(lap, dict):
            continue

        out.append({
            "Vuelta": idx,
            "Tiempo": _format_seconds_mmss(lap.get("duration")),
            "Tiempo acumulado": _format_seconds_mmss(lap.get("elapsedDuration")),
            "Distancia": _format_distance_km(lap.get("distance")),
            "Ritmo medio": _format_speed_as_pace(lap.get("averageSpeed")),
            "GAP medio": _format_speed_as_pace(lap.get("averageGradeAdjustedSpeed")),
            "Frecuencia cardiaca media": _format_ppm(lap.get("averageHR")),
            "FC máxima": _format_ppm(lap.get("maxHR")),
            "Ascenso total": _format_meters(lap.get("elevationGain")),
            "Descenso total": _format_meters(lap.get("elevationLoss")),
            "Potencia media": _format_watts(lap.get("averagePower")),
            "Potencia máxima": _format_watts(lap.get("maxPower")),
            "Cadencia de carrera media": _format_spm(lap.get("averageRunCadence")),
            "Cadencia de carrera máxima": _format_spm(lap.get("maxRunCadence")),
        })

    return _drop_none_deep(out)


def _seconds_to_hms(seconds: Any) -> str | None:
    try:
        total = int(round(float(seconds)))
    except Exception:
        return None
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _weighted_intensity_total(moderate: Any, vigorous: Any) -> float | None:
    try:
        mod = float(moderate or 0)
        vig = float(vigorous or 0)
        return mod + (vig * 2)
    except Exception:
        return None


def _visible_metrics_running_like(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    result = {
        "Altura": {
            "Altura media": _format_meters(summary.get("avgElevation")),
            "Altura máxima": _format_meters(summary.get("maxElevation")),
            "Altura mínima": _format_meters(summary.get("minElevation")),
            "Ascenso total": _format_meters(summary.get("elevationGain")),
            "Descenso total": _format_meters(summary.get("elevationLoss")),
        },
        "Ritmo": {
            "Ritmo medio": _format_speed_as_pace(summary.get("averageSpeed")),
            "Ritmo en movimiento": _format_speed_as_pace(summary.get("averageMovingSpeed")),
            "Ritmo máximo": _format_speed_as_pace(summary.get("maxSpeed")),
            "Ritmo ajustado por pendiente": _format_speed_as_pace(summary.get("avgGradeAdjustedSpeed")),
        },
        "Frecuencia cardiaca": {
            "Frecuencia cardiaca media": _format_ppm(summary.get("averageHR")),
            "Frecuencia cardiaca máxima": _format_ppm(summary.get("maxHR")),
            "Frecuencia cardiaca mínima": _format_ppm(summary.get("minHR")),
            "Tiempo de las zonas": _format_zone_rows(bundle.get("hr_time_in_zones"), zone_type="hr"),
        },
        "Condición de rendimiento": {
            "Serie temporal disponible": "directPerformanceCondition" in (bundle.get("available_detail_metric_keys") or []),
        },
        "Longitud de zancada": {
            "Longitud de zancada media": _format_centimeters(summary.get("strideLength")),
        },
        "Cadencia de carrera": {
            "Cadencia de carrera media": _format_spm(summary.get("averageRunCadence")),
            "Cadencia de carrera máxima": _format_spm(summary.get("maxRunCadence")),
        },
        "Potencia: Vatios": {
            "Potencia media": _format_watts(summary.get("averagePower")),
            "Potencia máxima": _format_watts(summary.get("maxPower")),
            "Potencia normalizada": _format_watts(summary.get("normalizedPower")),
            "Trabajo total": summary.get("totalWork"),
            "Tiempo de las zonas": _format_zone_rows(bundle.get("power_time_in_zones"), zone_type="power"),
        },
        "Ratio vertical": {
            "Ratio vertical medio": _format_percent_plain(summary.get("verticalRatio")),
        },
        "Tiempo de contacto con el suelo": {
            "Tiempo de contacto con el suelo medio": _format_milliseconds(summary.get("groundContactTime")),
        },
        "Temperatura": {
            "Temperatura media": _format_celsius(summary.get("averageTemperature")),
            "Temperatura mínima": _format_celsius(summary.get("minTemperature")),
            "Temperatura máxima": _format_celsius(summary.get("maxTemperature")),
        },
        "Energía disponible": {
            "Energía disponible mínima": summary.get("minAvailableStamina"),
        },
        "Energía disponible potencial": {
            "Energía disponible potencial al inicio": summary.get("beginPotentialStamina"),
            "Energía disponible potencial al final": summary.get("endPotentialStamina"),
        },
        "Vueltas": _visible_laps_or_segments(bundle),
    }
    return _drop_none_deep(result)


def _visible_metrics_strength(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    raw_summary = _raw_summary_from_bundle(bundle)
    strength_summary = bundle.get("strength_summary") or {}

    moderate = summary.get("moderateIntensityMinutes")
    vigorous = summary.get("vigorousIntensityMinutes")
    intensity_total = _weighted_intensity_total(moderate, vigorous)

    total_time_s = summary.get("duration")
    active_time_s = strength_summary.get("active_time_s_estimated")
    rest_time_s = strength_summary.get("rest_time_s_estimated")

    total_calories = raw_summary.get("calories", summary.get("calories"))
    resting_calories = raw_summary.get("bmrCalories")
    active_calories = None
    try:
        if total_calories is not None and resting_calories is not None:
            active_calories = float(total_calories) - float(resting_calories)
    except Exception:
        active_calories = None

    result = {
        "Tiempo": {
            "Tiempo total": _seconds_to_hms(total_time_s),
            "Tiempo de trabajo": _seconds_to_hms(active_time_s),
            "Tiempo de descanso": _seconds_to_hms(rest_time_s),
        },
        "Efecto de entrenamiento": {
            "Beneficio principal": _training_label_es(summary.get("trainingEffectLabel")),
            "Aeróbica": summary.get("trainingEffect"),
            "Anaeróbica": summary.get("anaerobicTrainingEffect"),
            "Carga de ejercicio": round(float(summary.get("activityTrainingLoad")), 0) if summary.get("activityTrainingLoad") is not None else None,
        },
        "Frecuencia cardiaca": {
            "Frecuencia cardiaca media": _format_ppm(summary.get("averageHR")),
            "FC máxima": _format_ppm(summary.get("maxHR")),
            "Tiempo de las zonas": _format_zone_rows(bundle.get("hr_time_in_zones"), zone_type="hr"),
        },
        "Detalles de la sesión de entrenamiento": {
            "Repeticiones totales": round(float(strength_summary.get("total_reps_estimated")), 0) if strength_summary.get("total_reps_estimated") is not None else None,
            "Series totales": strength_summary.get("active_sets_count_estimated"),
            "Volumen": _format_kilograms(strength_summary.get("total_volume_kg_estimated")),
            "Peso máximo visto": _format_kilograms(strength_summary.get("max_weight_kg_seen")),
            "Bloques de trabajo": [
                {
                    "series": item.get("active_sets") or item.get("sets"),
                    "repeticiones": round(float(item.get("reps")), 0) if item.get("reps") is not None else None,
                    "peso máximo": _format_kilograms(item.get("max_weight_kg")),
                    "volumen": _format_kilograms(item.get("volume_kg")),
                }
                for item in (strength_summary.get("top_exercises") or [])
            ],
        },
        "Temperatura": {
            "Temperatura media": _format_celsius(summary.get("averageTemperature")),
            "Temperatura mínima": _format_celsius(summary.get("minTemperature")),
            "Temperatura máxima": _format_celsius(summary.get("maxTemperature")),
        },
        "Minutos de intensidad": {
            "Moderado": moderate,
            "Alta": vigorous,
            "Total": intensity_total,
        },
        "Body Battery": {
            "Impacto neto": summary.get("differenceBodyBattery"),
        },
        "Nutrición e hidratación": {
            "Calorías en reposo": resting_calories,
            "Calorías activas": active_calories,
            "Total de calorías quemadas": total_calories,
            "Pérdida estimada de líquidos": summary.get("waterEstimated"),
        },
    }
    return _drop_none_deep(result)


def _visible_metrics_cycling(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    return {
        "Altura": {
            "Altura media": summary.get("avgElevation"),
            "Altura máxima": summary.get("maxElevation"),
            "Altura mínima": summary.get("minElevation"),
            "Ascenso total": summary.get("elevationGain"),
            "Descenso total": summary.get("elevationLoss"),
        },
        "Velocidad": {
            "Velocidad media": summary.get("averageSpeed"),
            "Velocidad en movimiento": summary.get("averageMovingSpeed"),
            "Velocidad máxima": summary.get("maxSpeed"),
        },
        "Frecuencia cardiaca": {
            "Frecuencia cardiaca media": summary.get("averageHR"),
            "Frecuencia cardiaca máxima": summary.get("maxHR"),
            "Tiempo de las zonas": bundle.get("hr_time_in_zones"),
        },
        "Potencia: Vatios": {
            "Potencia media": summary.get("averagePower"),
            "Potencia máxima": summary.get("maxPower"),
            "Potencia normalizada": summary.get("normalizedPower"),
            "Trabajo total": summary.get("totalWork"),
            "Tiempo de las zonas": bundle.get("power_time_in_zones"),
        },
        "Temperatura": {
            "Temperatura media": summary.get("averageTemperature"),
            "Temperatura mínima": summary.get("minTemperature"),
            "Temperatura máxima": summary.get("maxTemperature"),
        },
    }


def _visible_metrics_swimming(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    return {
        "Ritmo": {
            "Ritmo medio": summary.get("averageSpeed"),
            "Ritmo máximo": summary.get("maxSpeed"),
        },
        "Frecuencia cardiaca": {
            "Frecuencia cardiaca media": summary.get("averageHR"),
            "Frecuencia cardiaca máxima": summary.get("maxHR"),
            "Tiempo de las zonas": bundle.get("hr_time_in_zones"),
        },
        "Carga": {
            "Carga de ejercicio": summary.get("activityTrainingLoad"),
            "Efecto de entrenamiento aeróbico": summary.get("trainingEffect"),
            "Efecto de entrenamiento anaeróbico": summary.get("anaerobicTrainingEffect"),
            "Beneficio principal": summary.get("trainingEffectLabel"),
        },
    }


def _format_km(value: Any) -> str | None:
    try:
        return f"{float(value)/1000.0:.2f} km"
    except Exception:
        return None


def _format_kmh(value: Any) -> str | None:
    try:
        return f"{float(value)*3.6:.1f} km/h"
    except Exception:
        return None


def _format_plain_minutes(value: Any) -> Any:
    try:
        return int(round(float(value)))
    except Exception:
        return value


def _get_first_typed_split_of_type(bundle: dict[str, Any], split_type: str) -> dict[str, Any] | None:
    typed = bundle.get("typed_splits")
    if not isinstance(typed, list):
        return None
    for item in typed:
        if not isinstance(item, dict):
            continue
        if str(item.get("splitType") or "").upper() == split_type.upper():
            return item
    return None


def _sum_typed_split_duration(bundle: dict[str, Any], split_type: str) -> float | None:
    typed = bundle.get("typed_splits")
    if not isinstance(typed, list):
        return None
    total = 0.0
    found = False
    for item in typed:
        if not isinstance(item, dict):
            continue
        if str(item.get("splitType") or "").upper() != split_type.upper():
            continue
        try:
            total += float(item.get("duration") or 0)
            found = True
        except Exception:
            pass
    return total if found else None


def _raw_activity_from_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    raw_payloads = bundle.get("raw_payloads") or {}
    activity_raw = raw_payloads.get("activity_raw") or {}
    return activity_raw if isinstance(activity_raw, dict) else {}


def _format_execution_score(raw_activity: dict[str, Any]) -> Any:
    for key in ("userProficiency", "executionScore", "skillLevel"):
        if raw_activity.get(key) is not None:
            return raw_activity.get(key)
    return None


_SELF_ASSESSMENT_FEEL_ES = {0: "Muy mal", 25: "Cansado", 50: "Normal", 75: "Bien", 100: "Fuerte"}


def _self_assessment_rpe(raw_summary: dict[str, Any]) -> Any:
    """RPE 0-10 desde summaryDTO.directWorkoutRpe (Garmin lo guarda x10; 0 = sin valorar)."""
    raw = raw_summary.get("directWorkoutRpe")
    if isinstance(raw, (int, float)) and raw > 0:
        return round(raw / 10, 1)
    return None


def _self_assessment_feel(raw_summary: dict[str, Any]) -> Any:
    """Sensación desde summaryDTO.directWorkoutFeel (0/25/50/75/100); None = sin valorar."""
    raw = raw_summary.get("directWorkoutFeel")
    if raw is None:
        return None
    return _SELF_ASSESSMENT_FEEL_ES.get(raw, raw)


def _visible_metrics_endurance_full(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    raw_summary = _raw_summary_from_bundle(bundle).get("summaryDTO") or {}
    raw_activity = _raw_activity_from_bundle(bundle)

    total_calories = raw_summary.get("calories", summary.get("calories"))
    resting_calories = raw_summary.get("bmrCalories")
    active_calories = None
    net_calories = None
    try:
        if total_calories is not None and resting_calories is not None:
            active_calories = float(total_calories) - float(resting_calories)
            net_calories = -float(total_calories)
    except Exception:
        pass

    liquid_loss = summary.get("waterEstimated")
    liquid_net = None
    try:
        if liquid_loss is not None:
            liquid_net = -float(liquid_loss)
    except Exception:
        pass

    moderate = summary.get("moderateIntensityMinutes")
    vigorous = summary.get("vigorousIntensityMinutes")
    intensity_total = _weighted_intensity_total(moderate, vigorous)

    running_time = _sum_typed_split_duration(bundle, "RUN")
    walking_time = _sum_typed_split_duration(bundle, "WALK")
    inactive_time = _sum_typed_split_duration(bundle, "INACTIVE")

    interval_run = _get_first_typed_split_of_type(bundle, "INTERVAL_ACTIVE")
    if interval_run is None:
        interval_run = _get_first_typed_split_of_type(bundle, "RUN")

    result = {
        "Distancia": {
            "Distancia": _format_km(summary.get("distance")),
        },
        "Nutrición e hidratación": {
            "Calorías en reposo": resting_calories,
            "Calorías activas": active_calories,
            "Total de calorías quemadas": total_calories,
            "Calorías consumidas": None,
            "Calorías netas": net_calories,
            "Pérdida estimada de líquidos": liquid_loss,
            "Líquido ingerido": None,
            "Líquido neto": liquid_net,
        },
        "Puntuación de ejecución": {
            "Puntuación": _format_execution_score(raw_activity),
        },
        "Autoevaluación": {
            "Cómo te has sentido": _self_assessment_feel(_raw_summary_from_bundle(bundle)),
            "Nivel de esfuerzo percibido": _self_assessment_rpe(_raw_summary_from_bundle(bundle)),
        },
        "Energía disponible": {
            "Potencial inicial": summary.get("beginPotentialStamina"),
            "Potencial final": summary.get("endPotentialStamina"),
            "Energía disponible mín.": summary.get("minAvailableStamina"),
        },
        "Efecto de entrenamiento": {
            "Beneficio principal": _training_label_es(summary.get("trainingEffectLabel")),
            "Aeróbica": summary.get("trainingEffect"),
            "Anaeróbica": summary.get("anaerobicTrainingEffect"),
            "Carga de ejercicio": round(float(summary.get("activityTrainingLoad")), 0) if summary.get("activityTrainingLoad") is not None else None,
        },
        "Potencia": {
            "Potencia media": _format_watts(summary.get("averagePower")),
            "Potencia máxima": _format_watts(summary.get("maxPower")),
            "Datos del viento": "Activado" if raw_activity.get("metadataDTO", {}).get("hasRunPowerWindData") else "Desactivado",
        },
        "Altura": {
            "Ascenso total": _format_meters(summary.get("elevationGain")),
            "Descenso total": _format_meters(summary.get("elevationLoss")),
            "Altura mínima": _format_meters(summary.get("minElevation")),
            "Altura máxima": _format_meters(summary.get("maxElevation")),
        },
        "Frecuencia cardiaca": {
            "ppM": {
                "Frecuencia cardiaca media": _format_ppm(summary.get("averageHR")),
                "FC máxima": _format_ppm(summary.get("maxHR")),
            },
            "% de máxima": {
                "Frecuencia cardiaca media": None,
                "FC máxima": None,
            },
            "Zonas": _format_zone_rows(bundle.get("hr_time_in_zones"), zone_type="hr"),
        },
        "Tiempo": {
            "Tiempo": _seconds_to_hms(summary.get("duration")),
            "Tiempo en movimiento": _seconds_to_hms(summary.get("movingDuration")),
            "Tiempo transcurrido": _seconds_to_hms(summary.get("elapsedDuration")),
        },
        "Detección de carrera/caminar": {
            "Tiempo de carrera": _seconds_to_hms(running_time),
            "Tiempo de caminar": _seconds_to_hms(walking_time),
            "Tiempo de inactividad": _seconds_to_hms(inactive_time),
        },
        "Ritmo/velocidad": {
            "Ritmo": {
                "Ritmo medio": _format_speed_as_pace(summary.get("averageSpeed")),
                "Ritmo medio en movimiento": _format_speed_as_pace(summary.get("averageMovingSpeed")),
                "Ritmo óptimo": _format_speed_as_pace(summary.get("maxSpeed")),
                "Ritmo medio adaptado a la pendiente": _format_speed_as_pace(summary.get("avgGradeAdjustedSpeed")),
            },
            "Velocidad": {
                "Velocidad media": _format_kmh(summary.get("averageSpeed")),
                "Velocidad media en movimiento": _format_kmh(summary.get("averageMovingSpeed")),
                "Velocidad máxima": _format_kmh(summary.get("maxSpeed")),
                "Velocidad media adaptada a la pendiente": _format_kmh(summary.get("avgGradeAdjustedSpeed")),
            },
        },
        "Intervalos de entrenamiento": {
            "Tiempo: Carrera": _seconds_to_hms(interval_run.get("duration") if isinstance(interval_run, dict) else None),
            "Distancia: Carrera": _format_km(interval_run.get("distance") if isinstance(interval_run, dict) else None),
            "Carrera Ritmo": _format_speed_as_pace(interval_run.get("averageSpeed") if isinstance(interval_run, dict) else None),
        },
        "Dinámica de carrera": {
            "Cadencia de carrera media": _format_spm(summary.get("averageRunCadence")),
            "Cadencia de carrera máxima": _format_spm(summary.get("maxRunCadence")),
            "Longitud media de zancada": _format_centimeters(summary.get("strideLength")),
            "Relación vertical media": _format_percent_plain(summary.get("verticalRatio")),
            "Oscilación vertical media": _format_centimeters(summary.get("verticalOscillation")),
            "Tiempo medio de contacto con el suelo": _format_milliseconds(summary.get("groundContactTime")),
        },
        "Temperatura": {
            "Temperatura media": _format_celsius(summary.get("averageTemperature")),
            "Temperatura mínima": _format_celsius(summary.get("minTemperature")),
            "Temperatura máxima": _format_celsius(summary.get("maxTemperature")),
        },
        "Minutos de intensidad": {
            "Moderado": moderate,
            "Alta": vigorous,
            "Total": intensity_total,
        },
        "Body Battery": {
            "Impacto neto": summary.get("differenceBodyBattery"),
        },
        "Vueltas": _visible_laps_or_segments(bundle),
        "Zonas de potencia": _format_zone_rows(bundle.get("power_time_in_zones"), zone_type="power"),
    }

    return _drop_none_deep(result)


def _build_visible_metrics(bundle: dict[str, Any]) -> dict[str, Any]:
    family = bundle.get("activity_family")
    activity_type = bundle.get("activity_type")

    if family == "strength":
        return _visible_metrics_strength(bundle)
    if family == "cycling":
        return _visible_metrics_cycling(bundle)
    if family == "swimming":
        return _visible_metrics_swimming(bundle)
    if family == "endurance" or activity_type in {"running", "treadmill_running", "walking", "hiking", "cardio", "elliptical"}:
        return _visible_metrics_endurance_full(bundle)
    return {}


@mcp.tool
def get_activity_visible_profile(activity_id: str, include_time_series: bool = False, max_samples: int = 300) -> dict[str, Any]:
    """Perfil con nombres visibles estilo Garmin Connect según el tipo de actividad."""
    max_samples = max(1, min(2000, int(max_samples)))
    with FETCH_LOCK:
        api = _get_api()
        bundle = _fetch_activity_all_data(api, str(activity_id), include_time_series=include_time_series, max_samples=max_samples)
        return {
            "activity_id": bundle.get("activity_id"),
            "activity_name": bundle.get("activity_name"),
            "activity_type": bundle.get("activity_type"),
            "activity_family": bundle.get("activity_family"),
            "start_time_local": bundle.get("start_time_local"),
            "visible_metrics": _build_visible_metrics(bundle),
            "source_errors": bundle.get("source_errors"),
            "raw_payload_errors": bundle.get("raw_payload_errors"),
        }

# === MCPX VISIBLE METRICS PATCH END ===


# === MCPX HYBRID OVERVIEW TOOL START ===

def _num_or_none(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except Exception:
        return None


def _round_or_none(value: Any, ndigits: int = 1) -> float | None:
    num = _num_or_none(value)
    if num is None:
        return None
    return round(num, ndigits)


def _duration_min_from_summary(summary: dict[str, Any]) -> float | None:
    if not isinstance(summary, dict):
        return None
    duration = _num_or_none(summary.get("duration"))
    if duration is None:
        return None
    return round(duration / 60.0, 1)


def _distance_km_from_summary(summary: dict[str, Any]) -> float | None:
    if not isinstance(summary, dict):
        return None
    distance = _num_or_none(summary.get("distance"))
    if distance is None:
        return None
    return round(distance / 1000.0, 2)


def _bundle_hybrid_session(bundle: dict[str, Any]) -> dict[str, Any]:
    summary = bundle.get("summary") or {}
    strength_summary = bundle.get("strength_summary") or {}

    return {
        "activity_id": bundle.get("activity_id"),
        "activity_name": bundle.get("activity_name"),
        "activity_type": bundle.get("activity_type"),
        "activity_family": bundle.get("activity_family"),
        "start_time_local": bundle.get("start_time_local"),
        "duration_min": _duration_min_from_summary(summary),
        "distance_km": _distance_km_from_summary(summary),
        "training_load": _round_or_none(summary.get("activityTrainingLoad"), 1),
        "training_effect_aerobic": _round_or_none(summary.get("trainingEffect"), 1),
        "training_effect_anaerobic": _round_or_none(summary.get("anaerobicTrainingEffect"), 1),
        "training_effect_label": summary.get("trainingEffectLabel"),
        "average_hr": _round_or_none(summary.get("averageHR"), 0),
        "max_hr": _round_or_none(summary.get("maxHR"), 0),
        "average_power": _round_or_none(summary.get("averagePower"), 0),
        "normalized_power": _round_or_none(summary.get("normalizedPower"), 0),
        "average_run_cadence": _round_or_none(summary.get("averageRunCadence"), 1),
        "ground_contact_time_ms": _round_or_none(summary.get("groundContactTime"), 1),
        "vertical_oscillation_cm": _round_or_none(summary.get("verticalOscillation"), 2),
        "vertical_ratio": _round_or_none(summary.get("verticalRatio"), 2),
        "stride_length_cm": _round_or_none(summary.get("strideLength"), 2),
        "stamina_begin": _round_or_none(summary.get("beginPotentialStamina"), 0),
        "stamina_end": _round_or_none(summary.get("endPotentialStamina"), 0),
        "stamina_min": _round_or_none(summary.get("minAvailableStamina"), 0),
        "moderate_intensity_minutes": _round_or_none(summary.get("moderateIntensityMinutes"), 0),
        "vigorous_intensity_minutes": _round_or_none(summary.get("vigorousIntensityMinutes"), 0),
        "exercise_set_count": bundle.get("exercise_set_count"),
        "active_sets_estimated": strength_summary.get("active_sets_count_estimated"),
        "total_reps_estimated": _round_or_none(strength_summary.get("total_reps_estimated"), 0),
        "total_volume_kg_estimated": _round_or_none(strength_summary.get("total_volume_kg_estimated"), 0),
        "max_weight_kg_seen": _round_or_none(strength_summary.get("max_weight_kg_seen"), 0),
        "source_errors": bundle.get("source_errors"),
    }


def _accumulate_type_totals(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    by_type: dict[str, dict[str, Any]] = {}

    for item in sessions:
        activity_type = item.get("activity_type") or "unknown"
        row = by_type.setdefault(activity_type, {
            "activity_type": activity_type,
            "activity_family": item.get("activity_family"),
            "sessions": 0,
            "total_duration_min": 0.0,
            "total_distance_km": 0.0,
            "total_training_load": 0.0,
        })

        row["sessions"] += 1
        row["total_duration_min"] += float(item.get("duration_min") or 0.0)
        row["total_distance_km"] += float(item.get("distance_km") or 0.0)
        row["total_training_load"] += float(item.get("training_load") or 0.0)

    out = []
    for row in by_type.values():
        out.append({
            "activity_type": row["activity_type"],
            "activity_family": row["activity_family"],
            "sessions": row["sessions"],
            "total_duration_min": round(row["total_duration_min"], 1),
            "total_distance_km": round(row["total_distance_km"], 2),
            "total_training_load": round(row["total_training_load"], 1),
        })

    out.sort(key=lambda x: (-x["total_training_load"], x["activity_type"]))
    return {
        "by_type": out,
        "total_sessions": sum(x["sessions"] for x in out),
        "total_duration_min": round(sum(x["total_duration_min"] for x in out), 1),
        "total_distance_km": round(sum(x["total_distance_km"] for x in out), 2),
        "total_training_load": round(sum(x["total_training_load"] for x in out), 1),
    }


@mcp.tool
def get_hybrid_recent_overview(limit: int = 12) -> dict[str, Any]:
    """Resumen agregado reciente para entrenamiento híbrido usando actividades completas."""
    limit = max(1, min(20, int(limit)))

    with FETCH_LOCK:
        api = _get_api()
        activities, err = _optional_call_first(api, ("get_activities",), 0, limit)
        if activities is None:
            raise RuntimeError(err or "No pude leer las actividades recientes")

        bundles: list[dict[str, Any]] = []
        for activity in activities[:limit]:
            if not isinstance(activity, dict):
                continue
            activity_id = activity.get("activityId")
            if activity_id is None:
                continue
            bundles.append(_fetch_activity_bundle(api, str(activity_id), include_time_series=False))

    sessions = [_bundle_hybrid_session(bundle) for bundle in bundles]

    running_like = [x for x in sessions if x.get("activity_type") in {"running", "treadmill_running", "walking", "hiking", "cardio", "elliptical"}]
    strength = [x for x in sessions if x.get("activity_type") == "strength_training"]

    return {
        "overview": _accumulate_type_totals(sessions),
        "sessions": sessions,
        "running_like_sessions": running_like,
        "strength_sessions": strength,
    }

# === MCPX HYBRID OVERVIEW TOOL END ===


# === MCPX HYBRID COACH SNAPSHOT START ===

def _coach_num(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except Exception:
        return None


def _coach_round(value: Any, ndigits: int = 1) -> float | None:
    num = _coach_num(value)
    if num is None:
        return None
    return round(num, ndigits)


def _coach_pick_latest_by_type(sessions: list[dict[str, Any]], activity_type: str) -> dict[str, Any] | None:
    for item in sessions:
        if item.get("activity_type") == activity_type:
            return item
    return None


def _coach_pick_latest_running_like(sessions: list[dict[str, Any]]) -> dict[str, Any] | None:
    wanted = {"running", "treadmill_running", "walking", "hiking", "cardio", "elliptical"}
    for item in sessions:
        if item.get("activity_type") in wanted:
            return item
    return None


def _coach_first_present(d: dict[str, Any], *keys: str) -> Any:
    if not isinstance(d, dict):
        return None
    for key in keys:
        if d.get(key) is not None:
            return d.get(key)
    return None


def _coach_status_es(value: Any) -> Any:
    mapping = {
        "BALANCED": "Equilibrado",
        "LOW": "Bajo",
        "MODERATE": "Moderada",
        "HIGH": "Alto",
        "OPTIMAL": "Óptimo",
        "MAINTAINING": "Mantenimiento",
        "PRODUCTIVE": "Productivo",
        "RECOVERY": "Recuperación",
        "UNBALANCED": "Desequilibrado",
        "VO2MAX": "VO2 máximo",
        "LACTATE_THRESHOLD": "Umbral de lactato",
        "ANAEROBIC_CAPACITY": "Capacidad anaeróbica",
        "TEMPO": "Tempo",
        "AEROBIC_BASE": "Base aeróbica",
    }
    if value is None:
        return None
    return mapping.get(str(value), value)


def _coach_clean_session_fields(session: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(session, dict):
        return session

    out = dict(session)
    activity_type = out.get("activity_type")

    if activity_type != "strength_training":
        for key in [
            "exercise_set_count",
            "active_sets_estimated",
            "total_reps_estimated",
            "total_volume_kg_estimated",
            "max_weight_kg_seen",
        ]:
            if out.get(key) in (0, 0.0):
                out[key] = None

    if activity_type == "strength_training":
        for key in [
            "average_power",
            "normalized_power",
            "average_run_cadence",
            "ground_contact_time_ms",
            "vertical_oscillation_cm",
            "vertical_ratio",
            "stride_length_cm",
            "stamina_begin",
            "stamina_end",
            "stamina_min",
        ]:
            out[key] = None

    out["training_effect_label_es"] = _coach_status_es(out.get("training_effect_label"))
    return out


def _coach_build_takeaways(overview: dict[str, Any], day_metrics: dict[str, Any], latest_run: dict[str, Any] | None, latest_strength: dict[str, Any] | None) -> list[str]:
    tips: list[str] = []

    total_load = _coach_num((overview.get("overview") or {}).get("total_training_load"))
    if total_load is not None:
        tips.append(f"Carga reciente total: {round(total_load, 1)}")

    bb = _coach_num(day_metrics.get("body_battery_current"))
    readiness = _coach_num(day_metrics.get("training_readiness"))
    sleep_score = _coach_num(day_metrics.get("sleep_score"))
    hrv_last = _coach_num(day_metrics.get("hrv_last_night"))
    stress_avg = _coach_num(day_metrics.get("stress_avg"))

    if bb is not None:
        tips.append(f"Body Battery actual: {round(bb)}")
    if readiness is not None:
        tips.append(f"Predisposición para entrenar: {round(readiness)}")
    if sleep_score is not None:
        tips.append(f"Puntuación de sueño: {round(sleep_score)}")
    if hrv_last is not None:
        tips.append(f"VFC nocturna: {round(hrv_last)} ms")
    if stress_avg is not None:
        tips.append(f"Estrés medio diario: {round(stress_avg)}")

    if latest_run:
        run_load = latest_run.get("training_load")
        run_te = latest_run.get("training_effect_aerobic")
        run_gct = latest_run.get("ground_contact_time_ms")
        run_vr = latest_run.get("vertical_ratio")
        run_stamina_end = latest_run.get("stamina_end")
        run_type = latest_run.get("activity_type")
        if run_load is not None:
            tips.append(f"Última sesión endurance ({run_type}) carga: {run_load}")
        if run_te is not None:
            tips.append(f"Último TE aeróbico endurance: {run_te}")
        if run_gct is not None:
            tips.append(f"Último GCT endurance: {run_gct} ms")
        if run_vr is not None:
            tips.append(f"Último ratio vertical endurance: {run_vr}")
        if run_stamina_end is not None:
            tips.append(f"Energía disponible final de la última sesión endurance: {run_stamina_end}")

    if latest_strength:
        strength_load = latest_strength.get("training_load")
        reps = latest_strength.get("total_reps_estimated")
        volume = latest_strength.get("total_volume_kg_estimated")
        sets_ = latest_strength.get("active_sets_estimated")
        if strength_load is not None:
            tips.append(f"Última fuerza carga: {strength_load}")
        if sets_ is not None:
            tips.append(f"Última fuerza sets activos: {sets_}")
        if reps is not None:
            tips.append(f"Última fuerza repeticiones estimadas: {reps}")
        if volume is not None:
            tips.append(f"Última fuerza volumen estimado: {volume} kg")

    return tips


@mcp.tool
def get_hybrid_coach_snapshot(limit: int = 12, target_date: str | None = None) -> dict[str, Any]:
    """Resumen híbrido listo para coaching con carga reciente + contexto diario."""
    limit = max(1, min(20, int(limit)))

    if not target_date:
        target_date = date.today().isoformat()

    recent = get_hybrid_recent_overview(limit)
    sessions = recent.get("sessions") or []

    latest_run = _coach_pick_latest_running_like(sessions)
    latest_strength = _coach_pick_latest_by_type(sessions, "strength_training")

    try:
        daily = _collect_day_snapshot(target_date, include_recent_activities=False)
    except Exception as exc:
        daily = {
            "target_date": target_date,
            "metrics": {},
            "raw_sources": {},
            "error": str(exc),
        }

    metrics = daily.get("metrics") or {}

    daily_context = {
        "training_readiness": _coach_first_present(
            metrics,
            "training_readiness",
            "predisposicion_para_entrenar",
        ),
        "training_readiness_label": _coach_first_present(
            metrics,
            "training_readiness_label",
            "predisposicion_para_entrenar_estado",
        ),
        "sleep_score": _coach_first_present(metrics, "sleep_score"),
        "sleep_duration_h": _coach_first_present(metrics, "sleep_duration_h"),
        "hrv_last_night": _coach_first_present(metrics, "hrv_last_night"),
        "hrv_weekly_avg": _coach_first_present(metrics, "hrv_weekly_avg"),
        "body_battery_current": _coach_first_present(metrics, "body_battery_current", "body_battery_actual"),
        "body_battery_max": _coach_first_present(metrics, "body_battery_max"),
        "body_battery_min": _coach_first_present(metrics, "body_battery_min"),
        "resting_hr": _coach_first_present(metrics, "resting_hr"),
        "resting_hr_7d": _coach_first_present(metrics, "resting_hr_7d_avg", "resting_hr_7d"),
        "stress_avg": _coach_first_present(metrics, "stress_avg"),
        "stress_label": _coach_status_es(_coach_first_present(metrics, "stress_label")),
        "active_kcal": _coach_first_present(metrics, "active_kcal", "calorias_activas"),
        "total_kcal": _coach_first_present(metrics, "total_kcal", "calorias_totales"),
        "steps": _coach_first_present(metrics, "steps"),
        "distance_km": _coach_first_present(metrics, "distance_km"),
        "intensity_minutes_weekly": _coach_first_present(
            metrics,
            "intensity_minutes_weekly_total",
            "minutos_intensidad_total_semanal",
        ),
        "training_status": _coach_first_present(metrics, "training_status"),
        "training_status_es": _coach_first_present(metrics, "training_status_es"),
        "vo2max": _coach_first_present(metrics, "vo2max"),
        "vo2max_label": _coach_first_present(metrics, "vo2max_label"),
        "acute_load": _coach_first_present(metrics, "acute_load"),
        "acute_load_status": _coach_first_present(metrics, "acute_load_status"),
        "acute_load_status_es": _coach_first_present(metrics, "acute_load_status_es"),
    }

    result = {
        "target_date": target_date,
        "overview": recent.get("overview"),
        "latest_sessions": {
            "running_like": _coach_clean_session_fields(latest_run),
            "strength": _coach_clean_session_fields(latest_strength),
        },
        "daily_context": daily_context,
        "coach_takeaways": _coach_build_takeaways(
            recent,
            daily_context,
            _coach_clean_session_fields(latest_run),
            _coach_clean_session_fields(latest_strength),
        ),
    }

    return result

# === MCPX HYBRID COACH SNAPSHOT END ===


# === MCPX HYBRID COACH DECISION START ===

def _decision_num(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except Exception:
        return None


def _decision_pick_primary_driver(ctx: dict[str, Any], latest_run: dict[str, Any] | None, latest_strength: dict[str, Any] | None) -> str:
    readiness = _decision_num(ctx.get("training_readiness"))
    bb = _decision_num(ctx.get("body_battery_current"))
    sleep = _decision_num(ctx.get("sleep_score"))
    hrv = _decision_num(ctx.get("hrv_last_night"))
    acute = _decision_num(ctx.get("acute_load"))

    if readiness is not None and readiness <= 45:
        return "Predisposición para entrenar baja o moderada-baja"
    if bb is not None and bb <= 35:
        return "Body Battery bajo"
    if sleep is not None and sleep <= 65:
        return "Sueño mejorable"
    if latest_run and _decision_num(latest_run.get("training_load")) and _decision_num(latest_run.get("training_load")) >= 220:
        return "La última sesión endurance fue exigente"
    if latest_strength and _decision_num(latest_strength.get("training_load")) and _decision_num(latest_strength.get("training_load")) >= 60:
        return "La última sesión de fuerza dejó carga relevante"
    if acute is not None:
        return "Carga aguda reciente"
    if hrv is not None:
        return "Contexto de VFC reciente"
    return "Contexto general de recuperación"


def _decision_collect_reasons(ctx: dict[str, Any], latest_run: dict[str, Any] | None, latest_strength: dict[str, Any] | None) -> list[str]:
    reasons: list[str] = []

    readiness = _decision_num(ctx.get("training_readiness"))
    bb = _decision_num(ctx.get("body_battery_current"))
    sleep = _decision_num(ctx.get("sleep_score"))
    hrv = _decision_num(ctx.get("hrv_last_night"))
    stress = _decision_num(ctx.get("stress_avg"))
    acute = _decision_num(ctx.get("acute_load"))
    acute_status_es = ctx.get("acute_load_status_es")
    training_status_es = ctx.get("training_status_es")

    if readiness is not None:
        reasons.append(f"Predisposición para entrenar: {round(readiness)}")
    if bb is not None:
        reasons.append(f"Body Battery actual: {round(bb)}")
    if sleep is not None:
        reasons.append(f"Puntuación de sueño: {round(sleep)}")
    if hrv is not None:
        reasons.append(f"VFC nocturna: {round(hrv)} ms")
    if stress is not None:
        reasons.append(f"Estrés medio: {round(stress)}")
    if acute is not None:
        if acute_status_es:
            reasons.append(f"Carga aguda: {round(acute)} ({acute_status_es})")
        else:
            reasons.append(f"Carga aguda: {round(acute)}")
    if training_status_es:
        reasons.append(f"Estado de entreno: {training_status_es}")

    if latest_run:
        run_load = _decision_num(latest_run.get("training_load"))
        run_te = _decision_num(latest_run.get("training_effect_aerobic"))
        run_stamina_end = _decision_num(latest_run.get("stamina_end"))
        if run_load is not None:
            reasons.append(f"Última sesión endurance carga: {round(run_load, 1)}")
        if run_te is not None:
            reasons.append(f"Último TE aeróbico endurance: {round(run_te, 1)}")
        if run_stamina_end is not None:
            reasons.append(f"Energía disponible final endurance: {round(run_stamina_end)}")

    if latest_strength:
        strength_load = _decision_num(latest_strength.get("training_load"))
        sets_ = _decision_num(latest_strength.get("active_sets_estimated"))
        volume = _decision_num(latest_strength.get("total_volume_kg_estimated"))
        if strength_load is not None:
            reasons.append(f"Última fuerza carga: {round(strength_load, 1)}")
        if sets_ is not None:
            reasons.append(f"Última fuerza sets activos: {round(sets_)}")
        if volume is not None:
            reasons.append(f"Última fuerza volumen estimado: {round(volume)} kg")

    return reasons


def _decision_collect_risks(ctx: dict[str, Any], latest_run: dict[str, Any] | None, latest_strength: dict[str, Any] | None) -> list[str]:
    risks: list[str] = []

    readiness = _decision_num(ctx.get("training_readiness"))
    bb = _decision_num(ctx.get("body_battery_current"))
    sleep = _decision_num(ctx.get("sleep_score"))
    stress = _decision_num(ctx.get("stress_avg"))

    if readiness is not None and readiness <= 45:
        risks.append("La predisposición para entrenar no es alta.")
    if bb is not None and bb <= 35:
        risks.append("El Body Battery es bajo para meter calidad agresiva.")
    if sleep is not None and sleep <= 65:
        risks.append("El sueño no ha sido especialmente reparador.")
    if stress is not None and stress >= 40:
        risks.append("El estrés medio diario no es bajo.")

    if latest_run:
        gct = _decision_num(latest_run.get("ground_contact_time_ms"))
        vr = _decision_num(latest_run.get("vertical_ratio"))
        run_load = _decision_num(latest_run.get("training_load"))
        if run_load is not None and run_load >= 220:
            risks.append("La última sesión endurance dejó una carga alta.")
        if gct is not None and gct >= 295:
            risks.append("El tiempo de contacto con el suelo reciente es relativamente alto.")
        if vr is not None and vr >= 9.0:
            risks.append("La relación vertical reciente es exigente para sostener más intensidad.")

    if latest_strength:
        sets_ = _decision_num(latest_strength.get("active_sets_estimated"))
        volume = _decision_num(latest_strength.get("total_volume_kg_estimated"))
        if sets_ is not None and sets_ >= 18:
            risks.append("La última sesión de fuerza tuvo bastante volumen de trabajo.")
        if volume is not None and volume >= 10000:
            risks.append("El volumen total de fuerza reciente es alto.")

    return risks


def _decision_level(ctx: dict[str, Any], latest_run: dict[str, Any] | None, latest_strength: dict[str, Any] | None) -> tuple[str, str, str]:
    readiness = _decision_num(ctx.get("training_readiness"))
    bb = _decision_num(ctx.get("body_battery_current"))
    sleep = _decision_num(ctx.get("sleep_score"))

    latest_run_load = _decision_num((latest_run or {}).get("training_load"))
    latest_strength_load = _decision_num((latest_strength or {}).get("training_load"))

    if (readiness is not None and readiness <= 45) or (bb is not None and bb <= 28) or (sleep is not None and sleep <= 50):
        return (
            "descanso_recuperacion",
            "Descanso o recuperación",
            "Hoy priorizaría recuperación, movilidad o paseo suave."
        )

    if (
        (readiness is not None and readiness <= 60)
        or (bb is not None and bb <= 45)
        or (sleep is not None and sleep <= 65)
        or (latest_run_load is not None and latest_run_load >= 220)
        or (latest_strength_load is not None and latest_strength_load >= 60)
    ):
        return (
            "suave_controlado",
            "Día suave o controlado",
            "Hoy encaja mejor una sesión suave, técnica o trabajo aeróbico controlado."
        )

    return (
        "intensidad_controlada",
        "Intensidad controlada",
        "Hoy podrías meter calidad, pero con control de volumen y sin encadenar fatiga innecesaria."
    )


def _decision_recommendation_text(level_key: str, latest_run: dict[str, Any] | None, latest_strength: dict[str, Any] | None) -> str:
    if level_key == "descanso_recuperacion":
        return (
            "Haz descanso, movilidad o paseo muy suave de 20-40 min. "
            "Nada de calidad ni fuerza dura."
        )

    if level_key == "suave_controlado":
        if latest_run and latest_strength:
            return (
                "Haz endurance suave en Z2 real 30-45 min o una fuerza ligera/técnica recortando volumen. "
                "Evita combinar fuerza pesada con trabajo intenso de carrera."
            )
        return (
            "Haz una sesión suave y controlada, priorizando técnica, base aeróbica o fuerza ligera."
        )

    return (
        "Puedes hacer una sesión de calidad controlada. "
        "Mejor una sola pieza principal: tempo/umbral en cinta o carrera, o fuerza principal con volumen contenido."
    )


@mcp.tool
def get_hybrid_coach_decision(limit: int = 12, target_date: str | None = None) -> dict[str, Any]:
    """Devuelve una decisión diaria lista para entrenador a partir del snapshot híbrido."""
    snap = get_hybrid_coach_snapshot(limit=limit, target_date=target_date)

    ctx = snap.get("daily_context") or {}
    latest = snap.get("latest_sessions") or {}
    latest_run = latest.get("running_like")
    latest_strength = latest.get("strength")

    level_key, level_title, summary_text = _decision_level(ctx, latest_run, latest_strength)

    result = {
        "target_date": snap.get("target_date"),
        "decision": {
            "level_key": level_key,
            "level_title": level_title,
            "summary": summary_text,
            "primary_driver": _decision_pick_primary_driver(ctx, latest_run, latest_strength),
            "recommended_action": _decision_recommendation_text(level_key, latest_run, latest_strength),
        },
        "reasons": _decision_collect_reasons(ctx, latest_run, latest_strength),
        "risks": _decision_collect_risks(ctx, latest_run, latest_strength),
        "daily_context": ctx,
        "latest_sessions": latest,
        "overview": snap.get("overview"),
    }

    return result

# === MCPX HYBRID COACH DECISION END ===


# === MCPX HYBRID USER BRIEFING START ===

def _brief_num(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except Exception:
        return None


def _brief_int(value: Any) -> int | None:
    num = _brief_num(value)
    if num is None:
        return None
    return int(round(num))


def _brief_primary_message(decision: dict[str, Any], ctx: dict[str, Any]) -> str:
    title = decision.get("level_title") or "Día sin clasificar"
    readiness = _brief_int(ctx.get("training_readiness"))
    bb = _brief_int(ctx.get("body_battery_current"))
    sleep = _brief_int(ctx.get("sleep_score"))

    parts = [title]
    if readiness is not None:
        parts.append(f"predisposición {readiness}")
    if bb is not None:
        parts.append(f"Body Battery {bb}")
    if sleep is not None:
        parts.append(f"sueño {sleep}")
    return " · ".join(parts)


def _brief_plan(decision: dict[str, Any], ctx: dict[str, Any], latest_run: dict[str, Any] | None, latest_strength: dict[str, Any] | None) -> dict[str, Any]:
    level_key = decision.get("level_key")
    acute = _brief_int(ctx.get("acute_load"))
    acute_es = ctx.get("acute_load_status_es")
    latest_run_load = _brief_num((latest_run or {}).get("training_load"))
    latest_strength_load = _brief_num((latest_strength or {}).get("training_load"))

    if level_key == "descanso_recuperacion":
        return {
            "tipo": "recuperación",
            "objetivo": "bajar fatiga y facilitar recuperación",
            "duracion_recomendada_min": "20-40",
            "intensidad": "muy suave",
            "sesion_sugerida": "movilidad, paseo suave o descanso completo",
            "detalle": [
                "Nada de series ni fuerza dura.",
                "Si haces algo, que sea fácil de cortar y sin perseguir métricas.",
                "Prioriza llegar fresco a mañana."
            ],
            "contexto_carga": f"Carga aguda {acute} ({acute_es})" if acute is not None and acute_es else acute,
        }

    if level_key == "suave_controlado":
        sesion = "endurance suave en Z2 real 30-45 min"
        if latest_run_load is not None and latest_run_load >= 220:
            sesion = "rodaje muy controlado o cinta suave 30-40 min"
        elif latest_strength_load is not None and latest_strength_load >= 60:
            sesion = "fuerza técnica ligera o endurance suave sin meter calidad"

        return {
            "tipo": "suave_controlado",
            "objetivo": "sumar trabajo útil sin añadir fatiga innecesaria",
            "duracion_recomendada_min": "30-45",
            "intensidad": "suave / controlada",
            "sesion_sugerida": sesion,
            "detalle": [
                "Mantén margen respiratorio claro.",
                "No conviertas una sesión suave en una sesión media.",
                "Mejor una sola pieza principal y terminar con sensación de reserva."
            ],
            "contexto_carga": f"Carga aguda {acute} ({acute_es})" if acute is not None and acute_es else acute,
        }

    return {
        "tipo": "intensidad_controlada",
        "objetivo": "aprovechar el día sin desbordar la recuperación",
        "duracion_recomendada_min": "35-60",
        "intensidad": "calidad controlada",
        "sesion_sugerida": "tempo/umbral controlado o fuerza principal con volumen contenido",
        "detalle": [
            "Haz una sola parte exigente.",
            "Controla el volumen más que la intensidad pico.",
            "No mezcles fuerza pesada con una carrera dura el mismo día."
        ],
        "contexto_carga": f"Carga aguda {acute} ({acute_es})" if acute is not None and acute_es else acute,
    }


def _brief_avoid_list(decision: dict[str, Any], latest_run: dict[str, Any] | None, latest_strength: dict[str, Any] | None) -> list[str]:
    level_key = decision.get("level_key")
    out: list[str] = []

    if level_key == "descanso_recuperacion":
        out.extend([
            "series intensas",
            "fuerza pesada",
            "doble sesión",
        ])
    elif level_key == "suave_controlado":
        out.extend([
            "encadenar fuerza pesada con carrera intensa",
            "rodaje que se te vaya a Z4-Z5",
            "más volumen del previsto por sensaciones de inicio",
        ])
    else:
        out.extend([
            "hacer dos sesiones duras en el mismo día",
            "alargar volumen por encima de lo planificado",
        ])

    run_load = _brief_num((latest_run or {}).get("training_load"))
    if run_load is not None and run_load >= 220:
        out.append("repetir otra sesión endurance muy exigente demasiado pronto")

    strength_vol = _brief_num((latest_strength or {}).get("total_volume_kg_estimated"))
    if strength_vol is not None and strength_vol >= 10000:
        out.append("meter otra fuerza de mucho volumen sin recorte")

    dedup = []
    seen = set()
    for item in out:
        if item not in seen:
            seen.add(item)
            dedup.append(item)
    return dedup


def _brief_nutrition_recovery(decision: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    level_key = decision.get("level_key")
    bb = _brief_int(ctx.get("body_battery_current"))
    sleep = _brief_int(ctx.get("sleep_score"))
    active_kcal = _brief_int(ctx.get("active_kcal"))

    if level_key == "descanso_recuperacion":
        return {
            "pre": "Comida normal y estable, sin necesidad de cargar hidratos de forma agresiva.",
            "post": "Prioriza proteína suficiente y una comida completa si haces movilidad o paseo.",
            "hidratacion": "Bebe de forma regular durante el día; no hace falta estrategia agresiva.",
            "sueno": "Prioridad alta a dormir antes y mejor.",
            "nota": f"Body Battery {bb}" if bb is not None else None,
        }

    if level_key == "suave_controlado":
        return {
            "pre": "Llega con algo de energía disponible; evita entrenar vacío si la sesión cae en una franja larga.",
            "post": "Proteína + hidrato moderado tras la sesión para recuperar sin castigar el sueño.",
            "hidratacion": "Rehidrata de forma simple y constante; si sudas mucho, mete sodio.",
            "sueno": "Hoy el sueño es un objetivo del plan, no un detalle.",
            "nota": f"Sueño {sleep} / kcal activas {active_kcal}" if sleep is not None or active_kcal is not None else None,
        }

    return {
        "pre": "Llega alimentado y sin ayunos largos si vas a meter calidad.",
        "post": "Proteína + hidratos dentro de la primera hora si la sesión ha sido seria.",
        "hidratacion": "Rehidrata y repón sales si la sesión es larga o calurosa.",
        "sueno": "Protege el sueño para consolidar la carga.",
        "nota": f"Body Battery {bb} · sueño {sleep}" if bb is not None or sleep is not None else None,
    }


@mcp.tool
def get_hybrid_user_briefing(limit: int = 12, target_date: str | None = None) -> dict[str, Any]:
    """Resumen listo para usuario final: qué toca hoy, por qué, qué evitar y cómo recuperar."""
    decision_pack = get_hybrid_coach_decision(limit=limit, target_date=target_date)

    decision = decision_pack.get("decision") or {}
    ctx = decision_pack.get("daily_context") or {}
    latest = decision_pack.get("latest_sessions") or {}
    latest_run = latest.get("running_like")
    latest_strength = latest.get("strength")

    return {
        "target_date": decision_pack.get("target_date"),
        "mensaje_principal": _brief_primary_message(decision, ctx),
        "que_toca_hoy": _brief_plan(decision, ctx, latest_run, latest_strength),
        "por_que": decision_pack.get("reasons") or [],
        "riesgos_a_vigilar": decision_pack.get("risks") or [],
        "evitar_hoy": _brief_avoid_list(decision, latest_run, latest_strength),
        "nutricion_y_recuperacion": _brief_nutrition_recovery(decision, ctx),
        "driver_principal": decision.get("primary_driver"),
        "accion_recomendada": decision.get("recommended_action"),
        "resumen_decision": decision.get("summary"),
    }

# === MCPX HYBRID USER BRIEFING END ===


# === MCPX HYBRID NUTRITION BRIEFING START ===

def _nutrition_num(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except Exception:
        return None


def _nutrition_int(value: Any) -> int | None:
    num = _nutrition_num(value)
    if num is None:
        return None
    return int(round(num))


def _nutrition_reference_for_activity(activity_id: Any) -> dict[str, Any] | None:
    if not activity_id:
        return None
    try:
        full = get_activity_full(str(activity_id), include_time_series=False)
    except Exception:
        return None

    summary = full.get("summary") or {}
    return {
        "activity_id": str(activity_id),
        "water_estimated_ml": _nutrition_int(summary.get("waterEstimated")),
        "calories_total": _nutrition_int(summary.get("calories")),
        "duration_min": round(float(summary.get("duration") or 0) / 60.0, 1) if summary.get("duration") is not None else None,
        "training_load": _nutrition_num(summary.get("activityTrainingLoad")),
        "activity_type": full.get("activity_type"),
        "activity_name": full.get("activity_name"),
    }


def _nutrition_focus(decision: dict[str, Any], ctx: dict[str, Any], latest_strength: dict[str, Any] | None) -> str:
    level_key = decision.get("level_key")
    bb = _nutrition_int(ctx.get("body_battery_current"))
    sleep = _nutrition_int(ctx.get("sleep_score"))
    strength_volume = _nutrition_num((latest_strength or {}).get("total_volume_kg_estimated"))

    if level_key == "descanso_recuperacion":
        return "recuperación y sueño"
    if strength_volume is not None and strength_volume >= 10000:
        return "recuperación muscular + recarga moderada"
    if (bb is not None and bb <= 40) or (sleep is not None and sleep <= 65):
        return "disponibilidad energética estable y recuperación"
    return "energía útil para entrenar sin pasarte"


def _nutrition_pre_training(decision: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    level_key = decision.get("level_key")
    bb = _nutrition_int(ctx.get("body_battery_current"))
    sleep = _nutrition_int(ctx.get("sleep_score"))

    if level_key == "descanso_recuperacion":
        return {
            "objetivo": "llegar estable al día sin buscar una carga agresiva",
            "recomendacion": "Haz una comida normal y completa. No hace falta estrategia específica preentreno si solo haces movilidad o paseo.",
            "ejemplos": [
                "yogur o queso fresco + fruta",
                "tostadas con jamón, pavo o huevos",
                "comida normal con arroz/patata y proteína"
            ],
        }

    if level_key == "suave_controlado":
        extra = "Evita entrenar completamente vacío." if (bb is not None and bb <= 40) or (sleep is not None and sleep <= 65) else "No necesitas una carga alta de hidratos."
        return {
            "objetivo": "tener energía disponible sin pesadez",
            "recomendacion": "Si entrenas tras muchas horas sin comer, mete 20-40 g de hidratos y algo fácil de digerir 30-90 min antes.",
            "ejemplos": [
                "plátano + yogur",
                "tostada con miel o mermelada",
                "fruta + batido o vaso de leche"
            ],
            "nota": extra,
        }

    return {
        "objetivo": "llegar con glucógeno disponible para calidad",
        "recomendacion": "Mete 30-60 g de hidratos 1-3 h antes y evita ayunos largos si la sesión va a ser exigente.",
        "ejemplos": [
            "arroz o avena + proteína ligera",
            "pan o tostadas + fruta",
            "yogur + cereales + fruta"
        ],
    }


def _nutrition_post_training(decision: dict[str, Any], latest_run_ref: dict[str, Any] | None, latest_strength_ref: dict[str, Any] | None) -> dict[str, Any]:
    level_key = decision.get("level_key")

    if level_key == "descanso_recuperacion":
        return {
            "objetivo": "recuperar sin sobrecompensar",
            "recomendacion": "Con una comida completa rica en proteína y vegetales suele bastar si el trabajo es muy suave.",
            "ejemplos": [
                "tortilla o pollo con patata/arroz",
                "yogur alto en proteína + fruta",
                "legumbre + proteína + verduras"
            ],
        }

    if level_key == "suave_controlado":
        note = None
        if latest_run_ref and latest_run_ref.get("water_estimated_ml"):
            note = f"Tu última sesión endurance estimó {latest_run_ref['water_estimated_ml']} ml de pérdida."
        return {
            "objetivo": "recuperar sin castigar el sueño ni meter déficit",
            "recomendacion": "Después entrena con 25-35 g de proteína y 30-60 g de hidratos si la sesión finalmente tiene algo de volumen.",
            "ejemplos": [
                "batido o yogur alto en proteína + fruta + cereales",
                "arroz/patata/pan + pollo, atún o huevos",
                "queso fresco batido + fruta + avena"
            ],
            "nota": note,
        }

    note = None
    if latest_strength_ref and latest_strength_ref.get("calories_total"):
        note = f"La última fuerza gastó ~{latest_strength_ref['calories_total']} kcal totales."
    return {
        "objetivo": "reponer glucógeno y facilitar recuperación",
        "recomendacion": "Después de calidad prioriza 25-40 g de proteína y 60-90 g de hidratos dentro de la primera hora o en la comida siguiente.",
        "ejemplos": [
            "arroz/pasta/patata + proteína magra",
            "batido + fruta + pan o cereales",
            "comida completa con hidrato principal y proteína suficiente"
        ],
        "nota": note,
    }


def _nutrition_hydration(decision: dict[str, Any], latest_run_ref: dict[str, Any] | None, latest_strength_ref: dict[str, Any] | None) -> dict[str, Any]:
    level_key = decision.get("level_key")

    refs = []
    for item in (latest_run_ref, latest_strength_ref):
        if isinstance(item, dict) and item.get("water_estimated_ml") is not None:
            refs.append(int(item["water_estimated_ml"]))

    ref_text = None
    if refs:
        ref_text = f"Pérdidas recientes estimadas: {max(refs)} ml en una sesión."

    if level_key == "descanso_recuperacion":
        return {
            "recomendacion": "Hidrátate de forma estable durante el día. No hace falta estrategia agresiva.",
            "sodio": "Útil si sudas mucho o vienes de días de calor.",
            "referencia": ref_text,
        }

    if level_key == "suave_controlado":
        return {
            "recomendacion": "Suma agua de forma constante antes y después. Si sudas bastante, añade sodio o una bebida con sales.",
            "sodio": "Moderado-alto si la sesión se alarga o hace calor.",
            "referencia": ref_text,
        }

    return {
        "recomendacion": "Llega bien hidratado y repón agua + sodio después, especialmente si hay calor o sudor alto.",
        "sodio": "Recomendable si la sesión es exigente o larga.",
        "referencia": ref_text,
    }


def _nutrition_avoid_today(decision: dict[str, Any], ctx: dict[str, Any]) -> list[str]:
    level_key = decision.get("level_key")
    bb = _nutrition_int(ctx.get("body_battery_current"))
    sleep = _nutrition_int(ctx.get("sleep_score"))

    out = []

    if level_key in {"descanso_recuperacion", "suave_controlado"}:
        out.append("entrenar en ayunas si llegas vacío o con poca energía")
        out.append("recortar demasiado hidratos y luego pedirle calidad al cuerpo")

    out.append("hacer una sesión mejor de lo planificado y no comer después")
    out.append("dejar la hidratación para el final del día")

    if bb is not None and bb <= 40:
        out.append("acumular déficit energético con Body Battery bajo")
    if sleep is not None and sleep <= 65:
        out.append("cenar pobre en proteína o hidratos tras un día ya tocado por el sueño")

    dedup = []
    seen = set()
    for item in out:
        if item not in seen:
            seen.add(item)
            dedup.append(item)
    return dedup


def _nutrition_reasoning(ctx: dict[str, Any], latest_run: dict[str, Any] | None, latest_strength: dict[str, Any] | None) -> list[str]:
    out = []

    readiness = _nutrition_int(ctx.get("training_readiness"))
    bb = _nutrition_int(ctx.get("body_battery_current"))
    sleep = _nutrition_int(ctx.get("sleep_score"))
    active_kcal = _nutrition_int(ctx.get("active_kcal"))
    weekly_intensity = _nutrition_int(ctx.get("intensity_minutes_weekly"))

    if readiness is not None:
        out.append(f"Predisposición para entrenar {readiness}")
    if bb is not None:
        out.append(f"Body Battery {bb}")
    if sleep is not None:
        out.append(f"Sueño {sleep}")
    if active_kcal is not None:
        out.append(f"Calorías activas del día {active_kcal}")
    if weekly_intensity is not None:
        out.append(f"Minutos de intensidad semanales {weekly_intensity}")

    if latest_run and latest_run.get("training_load") is not None:
        out.append(f"Última sesión endurance carga {latest_run['training_load']}")
    if latest_strength and latest_strength.get("total_volume_kg_estimated") is not None:
        out.append(f"Última fuerza volumen {int(round(float(latest_strength['total_volume_kg_estimated'])))} kg")

    return out


@mcp.tool
def get_hybrid_nutrition_briefing(limit: int = 12, target_date: str | None = None) -> dict[str, Any]:
    """Plan nutricional diario práctico usando la decisión híbrida y el contexto reciente."""
    decision_pack = get_hybrid_coach_decision(limit=limit, target_date=target_date)

    decision = decision_pack.get("decision") or {}
    ctx = decision_pack.get("daily_context") or {}
    latest = decision_pack.get("latest_sessions") or {}
    latest_run = latest.get("running_like")
    latest_strength = latest.get("strength")

    latest_run_ref = _nutrition_reference_for_activity((latest_run or {}).get("activity_id"))
    latest_strength_ref = _nutrition_reference_for_activity((latest_strength or {}).get("activity_id"))

    return {
        "target_date": decision_pack.get("target_date"),
        "foco_nutricional": _nutrition_focus(decision, ctx, latest_strength),
        "antes_de_entrenar": _nutrition_pre_training(decision, ctx),
        "despues_de_entrenar": _nutrition_post_training(decision, latest_run_ref, latest_strength_ref),
        "hidratacion": _nutrition_hydration(decision, latest_run_ref, latest_strength_ref),
        "evitar_hoy": _nutrition_avoid_today(decision, ctx),
        "por_que": _nutrition_reasoning(ctx, latest_run, latest_strength),
        "decision_base": {
            "driver_principal": decision.get("primary_driver"),
            "accion_recomendada": decision.get("recommended_action"),
            "resumen_decision": decision.get("summary"),
        }
    }

# === MCPX HYBRID NUTRITION BRIEFING END ===


# === HISTORICAL DATA TOOLS START ===

_HISTORY_MAX_ACTIVITIES_PER_PAGE = 100
_HISTORY_MAX_WELLNESS_DAYS = 30
_HISTORY_SLEEP_BETWEEN_DAYS_S = 0.35


_ACTIVITY_TYPE_ES = {
    "running": "Correr",
    "treadmill_running": "Correr en cinta",
    "walking": "Caminar",
    "hiking": "Senderismo",
    "trail_running": "Trail running",
    "track_running": "Carrera en pista",
    "cycling": "Ciclismo",
    "road_biking": "Ciclismo en carretera",
    "indoor_cycling": "Ciclismo indoor",
    "mountain_biking": "Ciclismo de montaña",
    "virtual_ride": "Ciclismo virtual",
    "strength_training": "Fuerza",
    "cardio": "Cardio",
    "elliptical": "Elíptica",
    "pool_swimming": "Natación en piscina",
    "open_water_swimming": "Natación en aguas abiertas",
    "swimming": "Natación",
}

def _compact_activity_for_history(activity: dict) -> dict:
    """Normalización compacta optimizada para listas históricas largas."""
    activity_type = (
        activity.get("activityType") or activity.get("activityTypeDTO") or {}
    )
    type_key = activity_type.get("typeKey")
    summary = activity.get("summaryDTO") or {}

    duration_s = activity.get("duration") or summary.get("duration")
    distance_m = activity.get("distance") or summary.get("distance")

    return {
        "activity_id": activity.get("activityId"),
        "name": activity.get("activityName"),
        "type": type_key,
        "type_es": _ACTIVITY_TYPE_ES.get(type_key, type_key) if type_key else None,
        "activity_family": _activity_family(type_key),
        "start_time_local": (
            activity.get("startTimeLocal") or summary.get("startTimeLocal")
        ),
        "duration_min": round(float(duration_s) / 60, 1) if duration_s is not None else None,
        "distance_km": round(float(distance_m) / 1000, 2) if distance_m is not None else None,
        "avg_hr": activity.get("averageHR") or summary.get("averageHR"),
        "max_hr": activity.get("maxHR") or summary.get("maxHR"),
        "calories": activity.get("calories") or summary.get("calories"),
        "training_load": (
            activity.get("activityTrainingLoad")
            or activity.get("trainingLoad")
            or summary.get("activityTrainingLoad")
        ),
        "elevation_gain_m": activity.get("elevationGain") or summary.get("elevationGain"),
        "training_effect": summary.get("trainingEffect"),
    }


@mcp.tool
def get_activities_paged(limit: int = 100, offset: int = 0) -> dict:
    """Acceso paginado a todo el historial de actividades Garmin.
    limit máximo 100. Usa offset en múltiplos de limit para navegar el historial completo.
    Ejemplo: offset=0 primeras 100, offset=100 siguientes 100, etc.
    has_more=true indica que hay más actividades disponibles.
    """
    limit = max(1, min(_HISTORY_MAX_ACTIVITIES_PER_PAGE, int(limit)))
    offset = max(0, int(offset))

    with FETCH_LOCK:
        api = _get_api()
        activities, err = _optional_call_first(api, ("get_activities",), offset, limit)

    if activities is None:
        raise RuntimeError(err or "No pude leer el historial de actividades")

    if not isinstance(activities, list):
        activities = []

    normalized = [
        _compact_activity_for_history(a)
        for a in activities
        if isinstance(a, dict)
    ]

    return {
        "offset": offset,
        "limit": limit,
        "count": len(normalized),
        "has_more": len(normalized) == limit,
        "next_offset": offset + len(normalized),
        "activities": normalized,
    }


@mcp.tool
def get_activities_in_range(
    start_date: str,
    end_date: str = None,
    activity_type: str = None,
) -> dict:
    """Actividades entre dos fechas (formato YYYY-MM-DD).
    activity_type es opcional: running, strength_training, cycling, etc.
    Sin end_date usa hoy. Lista ordenada de más reciente a más antigua.
    Para rangos muy amplios (más de 1 año) prefiere get_activities_paged con paginación.
    """
    start = _parse_date(start_date)
    end = _parse_date(end_date) if end_date else _today_local().isoformat()

    if start > end:
        start, end = end, start

    with FETCH_LOCK:
        api = _get_api()
        if activity_type:
            activities, err = _optional_call_first(
                api, ("get_activities_by_date",), start, end, activity_type
            )
        else:
            activities, err = _optional_call_first(
                api, ("get_activities_by_date",), start, end
            )

    if activities is None:
        raise RuntimeError(err or f"No pude leer actividades entre {start} y {end}")

    if not isinstance(activities, list):
        activities = []

    normalized = [
        _compact_activity_for_history(a)
        for a in activities
        if isinstance(a, dict)
    ]
    normalized.sort(key=lambda x: x.get("start_time_local") or "", reverse=True)

    return {
        "start_date": start,
        "end_date": end,
        "activity_type_filter": activity_type,
        "count": len(normalized),
        "activities": normalized,
    }


def _compact_wellness_for_range(api, target_date: str) -> dict:
    """Snapshot wellness ligero para una fecha.
    No usa FETCH_LOCK ni llama a _get_api() — debe invocarse con api ya obtenido.
    """
    summary, _ = _optional_call_first(
        api, ("get_user_summary", "get_stats"), target_date
    )
    sleep, _ = _optional_call_first(api, ("get_sleep_data",), target_date)
    hrv, _ = _optional_call_first(api, ("get_hrv_data",), target_date)

    sm = summary or {}
    sleep_dto = ((sleep or {}).get("dailySleepDTO")) or {}
    hrv_summary = ((hrv or {}).get("hrvSummary")) or {}

    sleep_score = None
    try:
        sleep_score = sleep_dto["sleepScores"]["overall"]["value"]
    except Exception:
        pass

    sleep_seconds = sleep_dto.get("sleepTimeSeconds")
    distance_m = sm.get("totalDistanceMeters")

    return {
        "date": target_date,
        "steps": sm.get("totalSteps"),
        "distance_km": round(float(distance_m) / 1000, 2) if distance_m is not None else None,
        "active_kcal": sm.get("activeKilocalories"),
        "total_kcal": sm.get("totalKilocalories"),
        "resting_hr": _resting_hr(summary),
        "stress_avg": sm.get("averageStressLevel"),
        "stress_label": sm.get("stressQualifier"),
        "body_battery_high": sm.get("bodyBatteryHighestValue"),
        "body_battery_low": sm.get("bodyBatteryLowestValue"),
        "body_battery_end": sm.get("bodyBatteryMostRecentValue"),
        "sleep_score": sleep_score,
        "sleep_hours": round(float(sleep_seconds) / 3600, 1) if sleep_seconds is not None else None,
        "hrv_last_night": hrv_summary.get("lastNightAvg"),
        "hrv_status": hrv_summary.get("status"),
    }


@mcp.tool
def get_daily_wellness(target_date: str) -> dict:
    """Obtiene métricas completas de un día específico.
    Incluye: pasos, distancia, calorías, FC en reposo, estrés, Body Battery, VFC y más.
    Formato de fecha: YYYY-MM-DD (ejemplo: 2017-06-15)
    """
    parsed_date = _parse_date(target_date)
    return _collect_day_snapshot(parsed_date, include_recent_activities=False)


@mcp.tool
def get_wellness_range(
    start_date: str,
    end_date: str = None,
) -> dict:
    """Resumen wellness diario compacto para un rango de fechas.
    Incluye pasos, distancia, calorías, FC en reposo, estrés, Body Battery, sueño y VFC.
    Máximo 30 días por llamada. Para periodos mayores llama varias veces desplazando start_date.
    Ejemplo 3 meses: llamada 1 start=2025-01-01 end=2025-01-30,
                     llamada 2 start=2025-01-31 end=2025-03-01, etc.
    """
    start_dt = date.fromisoformat(_parse_date(start_date))
    end_dt = date.fromisoformat(
        _parse_date(end_date) if end_date else _today_local().isoformat()
    )

    if start_dt > end_dt:
        start_dt, end_dt = end_dt, start_dt

    total_days = (end_dt - start_dt).days + 1
    clipped = total_days > _HISTORY_MAX_WELLNESS_DAYS
    if clipped:
        end_dt = start_dt + timedelta(days=_HISTORY_MAX_WELLNESS_DAYS - 1)
        total_days = _HISTORY_MAX_WELLNESS_DAYS

    with FETCH_LOCK:
        api = _get_api()

    days_data = []
    errors = []

    for i in range(total_days):
        target = (start_dt + timedelta(days=i)).isoformat()
        try:
            with FETCH_LOCK:
                day = _compact_wellness_for_range(api, target)
            days_data.append(day)
        except Exception as exc:
            errors.append({"date": target, "error": str(exc)})
        if i < total_days - 1:
            time.sleep(_HISTORY_SLEEP_BETWEEN_DAYS_S)

    return {
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "days_requested": total_days,
        "days_returned": len(days_data),
        "clipped_to_max": clipped,
        "max_days_per_call": _HISTORY_MAX_WELLNESS_DAYS,
        "note": (
            f"Rango recortado a {_HISTORY_MAX_WELLNESS_DAYS} dias. "
            f"Llama de nuevo con start_date={end_dt.isoformat()} para continuar."
        ) if clipped else None,
        "days": days_data,
        "errors": errors if errors else None,
    }


@mcp.tool
def get_race_predictions(
    start_date: str = None,
    end_date: str = None,
) -> dict:
    """Predicciones de tiempo de carrera de Garmin para 5K, 10K, media maratón y maratón.
    Sin fechas devuelve las predicciones actuales.
    Formato fechas: YYYY-MM-DD.
    """
    sd = _parse_date(start_date) if start_date else None
    ed = _parse_date(end_date) if end_date else None

    with FETCH_LOCK:
        api = _get_api()
        if sd and ed:
            data, err = _optional_call_first(api, ("get_race_predictions",), sd, ed)
        else:
            data, err = _optional_call_first(api, ("get_race_predictions",))

    if data is None:
        raise RuntimeError(err or "No se pudieron obtener predicciones de carrera")

    return {"race_predictions": data, "start_date": sd, "end_date": ed}


@mcp.tool
def get_personal_records() -> dict:
    """Récords personales del usuario por distancia y tipo de actividad.
    Incluye mejores tiempos en carrera, ciclismo y otros deportes registrados en Garmin.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_personal_record", "get_personal_records"))

    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los récords personales")

    return {"personal_records": data}


@mcp.tool
def get_fitness_age(target_date: str = None) -> dict:
    """Edad física (Fitness Age) calculada por Garmin.
    Compara tu condición física con tu edad cronológica.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)

    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(
            api, ("get_fitnessage_data", "get_fitness_age"), parsed
        )

    if data is None:
        raise RuntimeError(err or "No se pudo obtener la edad física")

    return {"fitness_age_data": data, "date": parsed}


@mcp.tool
def get_endurance_score(
    start_date: str = None,
    end_date: str = None,
) -> dict:
    """Puntuación de resistencia aeróbica (Endurance Score) de Garmin.
    Rango de fechas para ver la evolución. Sin fechas usa los últimos 28 días.
    Formato: YYYY-MM-DD.
    """
    ed = _parse_date(end_date) if end_date else _today_local().isoformat()
    sd = _parse_date(start_date) if start_date else (
        date.fromisoformat(ed) - timedelta(days=27)
    ).isoformat()

    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_endurance_score",), sd, ed)

    if data is None:
        raise RuntimeError(err or "No se pudo obtener el Endurance Score")

    return {"endurance_score": data, "start_date": sd, "end_date": ed}


@mcp.tool
def get_hill_score(
    start_date: str = None,
    end_date: str = None,
) -> dict:
    """Puntuación de rendimiento en montaña/desnivel (Hill Score) de Garmin.
    Evalúa tu capacidad en subidas. Sin fechas usa los últimos 28 días.
    Formato: YYYY-MM-DD.
    """
    ed = _parse_date(end_date) if end_date else _today_local().isoformat()
    sd = _parse_date(start_date) if start_date else (
        date.fromisoformat(ed) - timedelta(days=27)
    ).isoformat()

    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_hill_score",), sd, ed)

    if data is None:
        raise RuntimeError(err or "No se pudo obtener el Hill Score")

    return {"hill_score": data, "start_date": sd, "end_date": ed}


@mcp.tool
def get_goals(status: str = "active") -> dict:
    """Objetivos de entrenamiento del usuario en Garmin Connect.
    status: 'active' (activos), 'future' (futuros) o 'past' (pasados).
    """
    if status not in ("active", "future", "past"):
        status = "active"

    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_goals",), status, 1, 50)

    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los objetivos")

    return {"goals": data, "status_filter": status}


@mcp.tool
def get_gear(include_stats: bool = True) -> dict:
    """Material deportivo registrado en Garmin (zapatillas, bicicletas, etc.) con kilometraje y estadísticas.
    include_stats=True añade actividades y distancias acumuladas por cada pieza de material.
    """
    with FETCH_LOCK:
        api = _get_api()
        profile, _ = _optional_call_first(api, ("get_user_profile",))
        profile_number = None
        if isinstance(profile, dict):
            profile_number = (
                (profile.get("userData") or {}).get("profileNumber")
                or (profile.get("userData") or {}).get("id")
                or profile.get("profileNumber")
                or profile.get("id")
            )

        if profile_number is None:
            raise RuntimeError("No se pudo obtener el número de perfil de usuario")

        gear_list, err = _optional_call_first(api, ("get_gear",), profile_number)

        if gear_list is None:
            raise RuntimeError(err or "No se pudo obtener el material deportivo")

        if include_stats and isinstance(gear_list, list):
            for item in gear_list:
                uuid = item.get("uuid") or item.get("gearPk")
                if uuid:
                    stats, _ = _optional_call_first(api, ("get_gear_stats",), uuid)
                    if stats is not None:
                        item["stats"] = stats

    return {"gear": gear_list, "profile_number": profile_number}


@mcp.tool
def get_activity_evaluation(activity_id: str) -> dict:
    """Evaluación de entrenador virtual de Garmin para una actividad específica.
    Incluye retroalimentación sobre el rendimiento, esfuerzo y consejos de recuperación.
    activity_id: identificador numérico de la actividad.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_activity_evaluation",), activity_id)

    if data is None:
        raise RuntimeError(err or f"No se pudo obtener la evaluación de la actividad {activity_id}")

    return {"activity_id": activity_id, "evaluation": data}


@mcp.tool
def get_weigh_ins(
    start_date: str = None,
    end_date: str = None,
) -> dict:
    """Historial de pesajes registrados en Garmin Connect.
    Sin fechas devuelve los últimos 30 días. Formato: YYYY-MM-DD.
    """
    ed = _parse_date(end_date) if end_date else _today_local().isoformat()
    sd = _parse_date(start_date) if start_date else (
        date.fromisoformat(ed) - timedelta(days=29)
    ).isoformat()

    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_weigh_ins",), sd, ed)

    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los pesajes")

    return {"weigh_ins": data, "start_date": sd, "end_date": ed}


@mcp.tool
def add_weigh_in(
    weight_kg: float,
    target_date: str = None,
) -> dict:
    """Registra un nuevo pesaje en Garmin Connect.
    weight_kg: peso en kilogramos (puede ser decimal, ej: 75.5).
    target_date: fecha en formato YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date) if target_date else _today_local().isoformat()
    weight_int = round(weight_kg * 1000)

    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(
            api, ("add_weigh_in",), weight_int, "kg", parsed
        )

    if data is None:
        raise RuntimeError(err or "No se pudo registrar el pesaje")

    return {"ok": True, "weight_kg": weight_kg, "date": parsed, "response": data}


# === EXTRA API TOOLS START ===

@mcp.tool
def get_activity_splits(activity_id: str) -> dict:
    """Splits kilométricos/por milla detallados de una actividad.
    Incluye ritmo, FC, distancia y tiempo por cada split.
    activity_id: identificador numérico de la actividad.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_activity_splits",), activity_id)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener los splits de {activity_id}")
    return {"activity_id": activity_id, "splits": data}


@mcp.tool
def get_activity_split_summaries(activity_id: str) -> dict:
    """Resumen de splits de una actividad (por fase o segmento).
    Complementa get_activity_splits con totales por bloque.
    activity_id: identificador numérico de la actividad.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_activity_split_summaries",), activity_id)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener los resúmenes de splits de {activity_id}")
    return {"activity_id": activity_id, "split_summaries": data}


@mcp.tool
def get_activity_hr_in_timezones(activity_id: str) -> dict:
    """Distribución del tiempo por zona de frecuencia cardíaca en una actividad.
    Muestra cuánto tiempo se pasó en cada zona Z1-Z5.
    activity_id: identificador numérico de la actividad.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_activity_hr_in_timezones",), activity_id)
    if data is None:
        raise RuntimeError(err or f"No se pudo obtener la distribución de FC por zonas de {activity_id}")
    return {"activity_id": activity_id, "hr_in_timezones": data}


@mcp.tool
def get_activity_exercise_sets(activity_id: str) -> dict:
    """Series de ejercicios de un entrenamiento de fuerza.
    Incluye nombre del ejercicio, series, repeticiones, peso y duración.
    activity_id: identificador numérico de la actividad.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_activity_exercise_sets",), activity_id)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener los ejercicios de {activity_id}")
    return {"activity_id": activity_id, "exercise_sets": data}


@mcp.tool
def get_activity_weather(activity_id: str) -> dict:
    """Condiciones meteorológicas durante una actividad.
    Incluye temperatura, humedad, viento y condición general.
    activity_id: identificador numérico de la actividad.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_activity_weather",), activity_id)
    if data is None:
        raise RuntimeError(err or f"No se pudo obtener el tiempo meteorológico de {activity_id}")
    return {"activity_id": activity_id, "weather": data}


@mcp.tool
def get_activity_gear(activity_id: str) -> dict:
    """Material deportivo utilizado en una actividad concreta.
    Útil para saber qué zapatillas o bicicleta se usó en cada entreno.
    activity_id: identificador numérico de la actividad.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_activity_gear",), activity_id)
    if data is None:
        raise RuntimeError(err or f"No se pudo obtener el material de {activity_id}")
    return {"activity_id": activity_id, "gear": data}


@mcp.tool
def get_last_activity() -> dict:
    """Última actividad registrada en Garmin Connect.
    Acceso rápido sin necesidad de conocer el activity_id.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_last_activity",))
    if data is None:
        raise RuntimeError(err or "No se pudo obtener la última actividad")
    return {"last_activity": data}


@mcp.tool
def get_activity_types() -> dict:
    """Lista de todos los tipos de actividad disponibles en Garmin Connect.
    Útil para conocer los valores válidos del filtro activity_type.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_activity_types",))
    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los tipos de actividad")
    return {"activity_types": data}


@mcp.tool
def get_all_day_stress(target_date: str = None) -> dict:
    """Curva de estrés minuto a minuto durante todo el día.
    Permite ver picos y valles de estrés a lo largo del día.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_all_day_stress",), parsed)
    if data is None:
        raise RuntimeError(err or f"No se pudo obtener el estrés del día {parsed}")
    return {"date": parsed, "all_day_stress": data}


@mcp.tool
def get_steps_data(target_date: str = None) -> dict:
    """Serie temporal de pasos a lo largo del día (intervalos de 15 min).
    Permite ver la distribución de actividad durante el día.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_steps_data",), parsed)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener los pasos de {parsed}")
    return {"date": parsed, "steps_data": data}


@mcp.tool
def get_daily_steps(
    start_date: str = None,
    end_date: str = None,
) -> dict:
    """Pasos diarios totales en un rango de fechas.
    Sin fechas usa los últimos 7 días. Formato: YYYY-MM-DD.
    """
    ed = _parse_date(end_date) if end_date else _today_local().isoformat()
    sd = _parse_date(start_date) if start_date else (
        date.fromisoformat(ed) - timedelta(days=6)
    ).isoformat()
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_daily_steps",), sd, ed)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener los pasos diarios entre {sd} y {ed}")
    return {"start_date": sd, "end_date": ed, "daily_steps": data}


@mcp.tool
def get_floors(target_date: str = None) -> dict:
    """Pisos subidos y bajados durante el día.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_floors", "get_floors_data"), parsed)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener los pisos de {parsed}")
    return {"date": parsed, "floors": data}


@mcp.tool
def get_blood_pressure(
    start_date: str = None,
    end_date: str = None,
) -> dict:
    """Registros de presión arterial en un rango de fechas.
    Solo disponible si el dispositivo o la app registra tensión arterial.
    Sin fechas usa los últimos 7 días. Formato: YYYY-MM-DD.
    """
    ed = _parse_date(end_date) if end_date else _today_local().isoformat()
    sd = _parse_date(start_date) if start_date else (
        date.fromisoformat(ed) - timedelta(days=6)
    ).isoformat()
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(
            api, ("get_blood_pressure", "get_blood_pressure_data"), sd, ed
        )
    if data is None:
        raise RuntimeError(err or "No se pudo obtener la presión arterial")
    return {"start_date": sd, "end_date": ed, "blood_pressure": data}


@mcp.tool
def get_stats_and_body(target_date: str = None) -> dict:
    """Resumen combinado de actividad diaria y composición corporal.
    Combina pasos, calorías, distancia y peso en una sola llamada.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_stats_and_body",), parsed)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener stats+cuerpo de {parsed}")
    return {"date": parsed, "stats_and_body": data}


@mcp.tool
def get_progress_summary(
    start_date: str = None,
    end_date: str = None,
    metric: str = "distance",
) -> dict:
    """Progresión de una métrica entre dos fechas.
    metric: 'distance' (distancia), 'duration' (tiempo), 'elevationGain' (desnivel),
            'movingDuration', 'calories', 'bmrCalories', 'steps'.
    Sin fechas usa los últimos 30 días. Formato: YYYY-MM-DD.
    """
    ed = _parse_date(end_date) if end_date else _today_local().isoformat()
    sd = _parse_date(start_date) if start_date else (
        date.fromisoformat(ed) - timedelta(days=29)
    ).isoformat()
    valid = {"distance","duration","elevationGain","movingDuration","calories","bmrCalories","steps"}
    if metric not in valid:
        metric = "distance"
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(
            api, ("get_progress_summary_between_dates",), sd, ed, metric
        )
    if data is None:
        raise RuntimeError(err or f"No se pudo obtener el progreso de {metric}")
    return {"start_date": sd, "end_date": ed, "metric": metric, "progress": data}


@mcp.tool
def get_earned_badges() -> dict:
    """Insignias y logros conseguidos en Garmin Connect.
    Muestra todos los badges desbloqueados hasta la fecha.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_earned_badges",))
    if data is None:
        raise RuntimeError(err or "No se pudieron obtener las insignias")
    return {"earned_badges": data}


@mcp.tool
def get_badge_challenges(start: int = 1, limit: int = 20) -> dict:
    """Retos de insignias activos en Garmin Connect.
    start: índice inicial (paginación). limit: máximo de resultados.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_badge_challenges",), start, limit)
    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los retos de insignias")
    return {"start": start, "limit": limit, "badge_challenges": data}


@mcp.tool
def get_adhoc_challenges(start: int = 1, limit: int = 20) -> dict:
    """Retos espontáneos activos en Garmin Connect.
    start: índice inicial (paginación). limit: máximo de resultados.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_adhoc_challenges",), start, limit)
    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los retos espontáneos")
    return {"start": start, "limit": limit, "adhoc_challenges": data}


@mcp.tool
def get_available_badge_challenges(start: int = 1, limit: int = 20) -> dict:
    """Retos de insignias disponibles para unirse en Garmin Connect.
    start: índice inicial (paginación). limit: máximo de resultados.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_available_badge_challenges",), start, limit)
    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los retos disponibles")
    return {"start": start, "limit": limit, "available_challenges": data}


@mcp.tool
def get_device_last_used() -> dict:
    """Información del último dispositivo Garmin utilizado para sincronizar.
    Incluye modelo, firmware y fecha de última conexión.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_device_last_used",))
    if data is None:
        raise RuntimeError(err or "No se pudo obtener el último dispositivo usado")
    return {"device_last_used": data}


@mcp.tool
def get_gear_stats(gear_uuid: str) -> dict:
    """Estadísticas de uso de una pieza de material concreto (zapatillas, bicicleta…).
    Devuelve actividades totales, distancia acumulada y tiempo de uso.
    gear_uuid: identificador UUID del material (obtenible con get_gear).
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_gear_stats",), gear_uuid)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener las estadísticas del material {gear_uuid}")
    return {"gear_uuid": gear_uuid, "stats": data}


@mcp.tool
def get_gear_defaults() -> dict:
    """Material por defecto asignado a cada tipo de actividad (correr, ciclismo, etc.).
    Útil para saber qué zapatilla o bici tiene Garmin asignada por defecto en cada deporte.
    """
    with FETCH_LOCK:
        api = _get_api()
        profile, _ = _optional_call_first(api, ("get_user_profile",))
        profile_number = None
        if isinstance(profile, dict):
            profile_number = (
                (profile.get("userData") or {}).get("profileNumber")
                or (profile.get("userData") or {}).get("id")
                or profile.get("profileNumber")
                or profile.get("id")
            )
        if profile_number is None:
            raise RuntimeError("No se pudo obtener el número de perfil de usuario")
        data, err = _optional_call_first(api, ("get_gear_defaults",), profile_number)
    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los materiales por defecto")
    return {"profile_number": profile_number, "gear_defaults": data}


@mcp.tool
def get_daily_weigh_ins(target_date: str = None) -> dict:
    """Todos los pesajes registrados en un día concreto.
    Útil cuando hay varios registros en el mismo día.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_daily_weigh_ins",), parsed)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener los pesajes del día {parsed}")
    return {"date": parsed, "daily_weigh_ins": data}


@mcp.tool
def get_inprogress_virtual_challenges(start: int = 1, limit: int = 20) -> dict:
    """Retos virtuales en curso en Garmin Connect (por ejemplo Garmin Challenges de km).
    start: índice inicial (paginación). limit: máximo de resultados.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_inprogress_virtual_challenges",), start, limit)
    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los retos virtuales en curso")
    return {"start": start, "limit": limit, "inprogress_virtual_challenges": data}


@mcp.tool
def get_non_completed_badge_challenges(start: int = 1, limit: int = 20) -> dict:
    """Retos de insignias que aún no se han completado.
    Complementa get_badge_challenges mostrando los pendientes.
    start: índice inicial (paginación). limit: máximo de resultados.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_non_completed_badge_challenges",), start, limit)
    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los retos de insignias pendientes")
    return {"start": start, "limit": limit, "non_completed_badge_challenges": data}


@mcp.tool
def get_device_alarms() -> dict:
    """Alarmas configuradas en los dispositivos Garmin vinculados a la cuenta.
    Devuelve las alarmas activas y sus configuraciones.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_device_alarms",))
    if data is None:
        raise RuntimeError(err or "No se pudieron obtener las alarmas del dispositivo")
    return {"device_alarms": data}


@mcp.tool
def get_user_profile_info() -> dict:
    """Información básica del perfil de usuario: nombre completo y sistema de unidades.
    Útil para saber si Garmin trabaja en km/kg o millas/libras.
    """
    with FETCH_LOCK:
        api = _get_api()
        full_name, name_err = _optional_call_first(api, ("get_full_name",))
        unit_system, unit_err = _optional_call_first(api, ("get_unit_system",))
    return {
        "full_name": full_name,
        "unit_system": unit_system,
        "errors": {k: v for k, v in {"name": name_err, "units": unit_err}.items() if v},
    }


@mcp.tool
def delete_weigh_in(weight_pk: str, target_date: str) -> dict:
    """Elimina un pesaje concreto por su clave primaria.
    weight_pk: identificador del pesaje (campo weightPk de get_weigh_ins o get_daily_weigh_ins).
    target_date: fecha del pesaje en formato YYYY-MM-DD.
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("delete_weigh_in",), weight_pk, parsed)
    if data is None and err:
        raise RuntimeError(err)
    return {"ok": True, "weight_pk": weight_pk, "date": parsed, "response": data}


@mcp.tool
def delete_weigh_ins(target_date: str, delete_all: bool = False) -> dict:
    """Elimina los pesajes de una fecha concreta.
    delete_all=True elimina todos los registros del día; False elimina solo el más reciente.
    target_date: fecha en formato YYYY-MM-DD.
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("delete_weigh_ins",), parsed, delete_all)
    if data is None and err:
        raise RuntimeError(err)
    return {"ok": True, "date": parsed, "delete_all": delete_all, "response": data}


@mcp.tool
def set_gear_default(activity_type: str, gear_uuid: str, is_default: bool = True) -> dict:
    """Asigna (o desasigna) una pieza de material como predeterminada para un tipo de actividad.
    activity_type: tipo de actividad Garmin (p.ej. 'running', 'cycling').
    gear_uuid: UUID del material (obtenible con get_gear).
    is_default: True para asignar como predeterminado, False para quitar esa asignación.
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("set_gear_default",), activity_type, gear_uuid, is_default)
    if data is None and err:
        raise RuntimeError(err)
    return {"ok": True, "activity_type": activity_type, "gear_uuid": gear_uuid, "is_default": is_default, "response": data}


@mcp.tool
def get_spo2_data(target_date: str = None) -> dict:
    """Datos de oximetría de pulso (SpO2) del día.
    Muestra el nivel de saturación de oxígeno en sangre registrado por el sensor del reloj.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_spo2_data", "get_pulse_ox_data"), parsed)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener los datos de SpO2 del día {parsed}")
    return {"date": parsed, "spo2": data}


@mcp.tool
def get_respiration_data(target_date: str = None) -> dict:
    """Frecuencia respiratoria registrada durante el día y el sueño.
    Útil para detectar tendencias de recuperación y estado de forma aeróbica.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_respiration_data",), parsed)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener los datos de respiración del día {parsed}")
    return {"date": parsed, "respiration": data}


@mcp.tool
def get_hydration_data(target_date: str = None) -> dict:
    """Registro de hidratación del día (vasos de agua u oz registrados manualmente).
    Muestra el objetivo diario y el progreso hasta ese momento.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_hydration_data",), parsed)
    if data is None:
        raise RuntimeError(err or f"No se pudieron obtener los datos de hidratación del día {parsed}")
    return {"date": parsed, "hydration": data}


@mcp.tool
def get_body_composition(
    start_date: str = None,
    end_date: str = None,
) -> dict:
    """Composición corporal en un rango de fechas: peso, IMC y porcentaje de grasa.
    Sin fechas devuelve los últimos 30 días. Formato: YYYY-MM-DD.
    """
    ed = _parse_date(end_date) if end_date else _today_local().isoformat()
    sd = _parse_date(start_date) if start_date else (
        date.fromisoformat(ed) - timedelta(days=29)
    ).isoformat()
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(
            api, ("get_body_composition", "get_weight_data"), sd, ed
        )
    if data is None:
        raise RuntimeError(err or "No se pudo obtener la composición corporal")
    return {"start_date": sd, "end_date": ed, "body_composition": data}


# === WORKOUT & CALENDAR TOOLS ===

_RUNNING_SPORT_TYPE = {
    "sportTypeId": 1,
    "sportTypeKey": "running",
    "displayOrder": 1,
}

_WORKOUT_STEP_TYPES = {
    "warmup": (1, "warmup", 1),
    "cooldown": (2, "cooldown", 2),
    "interval": (3, "interval", 3),
    "recovery": (4, "recovery", 4),
    "rest": (5, "rest", 5),
    "repeat": (6, "repeat", 6),
    "other": (7, "other", 7),
}

_WORKOUT_STEP_ALIASES = {
    "calentamiento": "warmup",
    "enfriamiento": "cooldown",
    "vuelta_calma": "cooldown",
    "trabajo": "interval",
    "carrera": "interval",
    "recuperacion": "recovery",
    "recuperación": "recovery",
    "descanso": "rest",
    "repetir": "repeat",
    "repeticion": "repeat",
    "repetición": "repeat",
    "otro": "other",
}


def _positive_number(value: Any, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} debe ser un número") from exc
    if number <= 0:
        raise ValueError(f"{field} debe ser mayor que 0")
    return number


def _pace_seconds_per_km(value: Any, field: str) -> float:
    """Acepta segundos por km o un ritmo legible M:SS."""
    if isinstance(value, str) and ":" in value:
        parts = value.strip().split(":")
        if len(parts) != 2:
            raise ValueError(f"{field} debe tener formato M:SS")
        try:
            minutes, seconds = int(parts[0]), int(parts[1])
        except ValueError as exc:
            raise ValueError(f"{field} debe tener formato M:SS") from exc
        if minutes < 0 or not 0 <= seconds < 60:
            raise ValueError(f"{field} debe tener formato M:SS")
        value = minutes * 60 + seconds
    return _positive_number(value, field)


def _workout_target(step: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Devuelve targetType y los campos adicionales que entiende Garmin."""
    target = str(step.get("target_type") or "none").strip().lower()
    target = {
        "ninguno": "none",
        "sin_objetivo": "none",
        "ritmo": "pace",
        "zona_fc": "heart_rate_zone",
        "fc": "heart_rate_zone",
        "cadencia": "cadence",
    }.get(target, target)

    if target in ("none", "no_target", "no.target"):
        return ({
            "workoutTargetTypeId": 1,
            "workoutTargetTypeKey": "no.target",
            "displayOrder": 1,
        }, {})

    if target == "pace":
        fast_value = step.get("pace_fast_per_km", step.get("pace_min_per_km",
            step.get("pace_min_sec_per_km")))
        slow_value = step.get("pace_slow_per_km", step.get("pace_max_per_km",
            step.get("pace_max_sec_per_km")))
        if fast_value is None or slow_value is None:
            raise ValueError(
                "Un objetivo de ritmo requiere pace_fast_per_km y pace_slow_per_km "
                "(segundos o M:SS)"
            )
        fast = _pace_seconds_per_km(fast_value, "pace_fast_per_km")
        slow = _pace_seconds_per_km(slow_value, "pace_slow_per_km")
        if fast > slow:
            raise ValueError("pace_fast_per_km debe ser un ritmo más rápido que pace_slow_per_km")
        return ({
            "workoutTargetTypeId": 6,
            "workoutTargetTypeKey": "pace.zone",
            "displayOrder": 6,
        }, {
            # Garmin guarda los límites de ritmo como velocidad en m/s.
            "targetValueOne": 1000.0 / fast,
            "targetValueTwo": 1000.0 / slow,
            "targetValueUnit": None,
        })

    if target == "heart_rate_zone":
        try:
            zone = int(step.get("zone", step.get("heart_rate_zone")))
        except (TypeError, ValueError) as exc:
            raise ValueError("heart_rate_zone requiere zone entre 1 y 5") from exc
        if not 1 <= zone <= 5:
            raise ValueError("zone debe estar entre 1 y 5")
        return ({
            "workoutTargetTypeId": 4,
            "workoutTargetTypeKey": "heart.rate.zone",
            "displayOrder": 4,
        }, {"zoneNumber": zone})

    if target == "cadence":
        low = _positive_number(step.get("cadence_min_spm"), "cadence_min_spm")
        high = _positive_number(step.get("cadence_max_spm"), "cadence_max_spm")
        if low > high:
            raise ValueError("cadence_min_spm no puede superar cadence_max_spm")
        return ({
            "workoutTargetTypeId": 3,
            "workoutTargetTypeKey": "cadence",
            "displayOrder": 3,
        }, {
            "targetValueOne": low,
            "targetValueTwo": high,
            "targetValueUnit": None,
        })

    raise ValueError(
        f"target_type no admitido: {target!r}. Usa none, pace, heart_rate_zone o cadence"
    )


def _build_running_steps(
    steps: list[dict[str, Any]], order: list[int]
) -> tuple[list[dict[str, Any]], float, float]:
    if not isinstance(steps, list) or not steps:
        raise ValueError("steps debe ser una lista no vacía")

    result: list[dict[str, Any]] = []
    total_seconds = 0.0
    total_meters = 0.0
    for index, raw_step in enumerate(steps, start=1):
        if not isinstance(raw_step, dict):
            raise ValueError(f"steps[{index}] debe ser un objeto")

        kind = str(raw_step.get("type") or raw_step.get("step_type") or "").strip().lower()
        kind = _WORKOUT_STEP_ALIASES.get(kind, kind)
        if kind not in _WORKOUT_STEP_TYPES:
            allowed = ", ".join(_WORKOUT_STEP_TYPES)
            raise ValueError(f"steps[{index}].type no admitido: {kind!r}. Usa {allowed}")

        step_order = order[0]
        order[0] += 1
        type_id, type_key, display_order = _WORKOUT_STEP_TYPES[kind]
        step_type = {
            "stepTypeId": type_id,
            "stepTypeKey": type_key,
            "displayOrder": display_order,
        }

        if kind == "repeat":
            try:
                repetitions = int(raw_step.get("repetitions", raw_step.get("iterations")))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"steps[{index}] repeat requiere repetitions") from exc
            if not 2 <= repetitions <= 99:
                raise ValueError(f"steps[{index}].repetitions debe estar entre 2 y 99")
            child_steps, child_seconds, child_meters = _build_running_steps(
                raw_step.get("steps"), order
            )
            result.append({
                "type": "RepeatGroupDTO",
                "stepOrder": step_order,
                "stepType": step_type,
                "numberOfIterations": repetitions,
                "workoutSteps": child_steps,
                "endCondition": {
                    "conditionTypeId": 7,
                    "conditionTypeKey": "iterations",
                    "displayOrder": 7,
                    "displayable": False,
                },
                "endConditionValue": float(repetitions),
                "smartRepeat": False,
            })
            total_seconds += child_seconds * repetitions
            total_meters += child_meters * repetitions
            continue

        duration = raw_step.get("duration_seconds")
        distance = raw_step.get("distance_meters", raw_step.get("distance_m"))
        lap_button = raw_step.get("lap_button") is True
        supplied = sum(value is not None for value in (duration, distance)) + int(lap_button)
        if supplied != 1:
            raise ValueError(
                f"steps[{index}] requiere exactamente uno de duration_seconds, "
                "distance_meters o lap_button=true"
            )

        if duration is not None:
            end_value = _positive_number(duration, f"steps[{index}].duration_seconds")
            end_condition = {
                "conditionTypeId": 2,
                "conditionTypeKey": "time",
                "displayOrder": 2,
                "displayable": True,
            }
            total_seconds += end_value
        elif distance is not None:
            end_value = _positive_number(distance, f"steps[{index}].distance_meters")
            end_condition = {
                "conditionTypeId": 3,
                "conditionTypeKey": "distance",
                "displayOrder": 3,
                "displayable": True,
            }
            total_meters += end_value
        else:
            end_value = None
            end_condition = {
                "conditionTypeId": 1,
                "conditionTypeKey": "lap.button",
                "displayOrder": 1,
                "displayable": True,
            }

        target_type, target_values = _workout_target(raw_step)
        executable = {
            "type": "ExecutableStepDTO",
            "stepOrder": step_order,
            "stepType": step_type,
            "endCondition": end_condition,
            "endConditionValue": end_value,
            "targetType": target_type,
        }
        executable.update(target_values)
        if raw_step.get("description"):
            executable["description"] = str(raw_step["description"])
        result.append(executable)

    return result, total_seconds, total_meters


def _running_workout_payload(
    name: str,
    steps: list[dict[str, Any]],
    description: str = "",
    estimated_duration_seconds: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("name no puede estar vacío")
    if len(clean_name) > 100:
        raise ValueError("name no puede superar 100 caracteres")

    workout_steps, calculated_seconds, calculated_meters = _build_running_steps(steps, [1])
    if estimated_duration_seconds is None:
        estimate = int(round(calculated_seconds))
    else:
        estimate = int(_positive_number(
            estimated_duration_seconds, "estimated_duration_seconds"
        ))

    payload: dict[str, Any] = {
        "workoutName": clean_name,
        "sportType": dict(_RUNNING_SPORT_TYPE),
        "estimatedDurationInSecs": estimate,
        "workoutSegments": [{
            "segmentOrder": 1,
            "sportType": dict(_RUNNING_SPORT_TYPE),
            "workoutSteps": workout_steps,
        }],
        "author": {},
    }
    if description:
        payload["description"] = str(description).strip()
    if calculated_meters:
        payload["estimatedDistanceInMeters"] = calculated_meters

    summary = {
        "name": clean_name,
        "estimated_duration_seconds": estimate,
        "known_duration_seconds": calculated_seconds,
        "known_distance_meters": calculated_meters,
        "top_level_steps": len(workout_steps),
    }
    return payload, summary


def _garmin_transport(api: Garmin) -> Any:
    transport = getattr(api, "garth", None) or getattr(api, "client", None)
    if transport is None:
        raise RuntimeError("La versión instalada de garminconnect no expone un transporte HTTP")
    return transport


def _garmin_transport_call(api: Garmin, method: str, path: str, **kwargs: Any) -> Any:
    uses_legacy_garth = getattr(api, "garth", None) is not None
    fn = getattr(_garmin_transport(api), method, None)
    if not callable(fn):
        raise RuntimeError(f"El cliente Garmin no admite HTTP {method.upper()}")
    if uses_legacy_garth:
        return fn("connectapi", path, **kwargs)
    # garminconnect >= 0.3 devuelve JSON solo cuando se solicita api=True.
    return fn("connectapi", path, api=True, **kwargs)


def _extract_workout_id(response: Any) -> Any:
    if not isinstance(response, dict):
        return None
    for key in ("workoutId", "workout_id", "id"):
        if response.get(key) is not None:
            return response[key]
    workout = response.get("workout")
    if isinstance(workout, dict):
        return _extract_workout_id(workout)
    return None


@mcp.tool
def preview_running_workout(
    name: str,
    steps: list[dict[str, Any]],
    description: str = "",
    estimated_duration_seconds: int = None,
) -> dict:
    """Valida y previsualiza una sesión estructurada de carrera sin guardarla.

    Cada paso usa type: warmup, interval, recovery, rest, cooldown, other o repeat.
    Los nombres equivalentes en español también se aceptan. Un paso normal debe
    incluir exactamente uno de: duration_seconds, distance_meters o lap_button=true.
    Un repeat usa repetitions y una lista steps anidada.

    Objetivos opcionales: target_type=pace con pace_fast_per_km y
    pace_slow_per_km (segundos o texto M:SS); target_type=heart_rate_zone con
    zone 1-5; o target_type=cadence con cadence_min_spm y cadence_max_spm.
    """
    payload, summary = _running_workout_payload(
        name, steps, description, estimated_duration_seconds
    )
    return {"ok": True, "summary": summary, "garmin_payload": payload}


@mcp.tool
def create_running_workout(
    name: str,
    steps: list[dict[str, Any]],
    description: str = "",
    estimated_duration_seconds: int = None,
    target_date: str = None,
) -> dict:
    """Crea una sesión estructurada de carrera en la biblioteca de Garmin.

    Usa la misma estructura de steps que preview_running_workout. target_date es
    opcional (YYYY-MM-DD): si se indica, además programa la sesión en el calendario.
    Devuelve el workout_id necesario para consultar, programar, editar o borrar.

    Ejemplo 12 km + 5 rectas con 30 s de recuperación:
    steps=[{"type":"warmup","distance_meters":12000},
      {"type":"repeat","repetitions":5,"steps":[
        {"type":"interval","distance_meters":100},
        {"type":"recovery","duration_seconds":30}]}]
    Para sesiones definidas solo por distancia conviene indicar también
    estimated_duration_seconds; es informativo y no crea un paso adicional.
    """
    payload, summary = _running_workout_payload(
        name, steps, description, estimated_duration_seconds
    )
    parsed_date = _parse_date(target_date) if target_date else None
    with FETCH_LOCK:
        api = _get_api()
        try:
            if callable(getattr(api, "upload_workout", None)):
                created = api.upload_workout(payload)
            else:
                created = _garmin_transport_call(
                    api, "post", "/workout-service/workout", json=payload
                )
        except Exception as exc:
            raise RuntimeError(f"No se pudo crear el entrenamiento {name!r}: {exc}") from exc

        workout_id = _extract_workout_id(created)
        scheduled = None
        if parsed_date:
            if workout_id is None:
                raise RuntimeError(
                    "Garmin creó el entrenamiento, pero la respuesta no contiene workoutId; "
                    "no se pudo programar automáticamente"
                )
            try:
                if callable(getattr(api, "schedule_workout", None)):
                    scheduled = api.schedule_workout(workout_id, parsed_date)
                else:
                    scheduled = _garmin_transport_call(
                        api,
                        "post",
                        f"/workout-service/schedule/{workout_id}",
                        json={"date": parsed_date},
                    )
            except Exception as exc:
                raise RuntimeError(
                    f"Se creó el entrenamiento {workout_id}, pero no se pudo programar "
                    f"para {parsed_date}: {exc}"
                ) from exc

    return {
        "ok": True,
        "workout_id": workout_id,
        "summary": summary,
        "date": parsed_date,
        "create_response": created,
        "schedule_response": scheduled,
    }


@mcp.tool
def update_running_workout(
    workout_id: str,
    name: str,
    steps: list[dict[str, Any]],
    description: str = "",
    estimated_duration_seconds: int = None,
) -> dict:
    """Sustituye el contenido de una sesión de carrera conservando su workout_id.

    El cambio afecta también a las fechas donde ese entrenamiento ya esté programado.
    Se recomienda llamar antes a preview_running_workout con los mismos datos.
    """
    payload, summary = _running_workout_payload(
        name, steps, description, estimated_duration_seconds
    )
    payload["workoutId"] = int(workout_id)
    with FETCH_LOCK:
        api = _get_api()
        try:
            if callable(getattr(api, "update_workout", None)):
                response = api.update_workout(workout_id, payload)
            else:
                response = _garmin_transport_call(
                    api,
                    "put",
                    f"/workout-service/workout/{int(workout_id)}",
                    json=payload,
                )
        except Exception as exc:
            raise RuntimeError(f"No se pudo actualizar el entrenamiento {workout_id}: {exc}") from exc
    return {
        "ok": True,
        "workout_id": str(workout_id),
        "summary": summary,
        "response": response,
    }


@mcp.tool
def delete_workout(workout_id: str) -> dict:
    """Borra definitivamente una sesión de la biblioteca de Garmin.

    No confundir con unschedule_workout, que solo quita una fecha del calendario.
    Usa el workout_id obtenido con get_workout_library o create_running_workout.
    """
    parsed_id = int(workout_id)
    if parsed_id <= 0:
        raise ValueError("workout_id debe ser un entero positivo")
    with FETCH_LOCK:
        api = _get_api()
        try:
            if callable(getattr(api, "delete_workout", None)):
                response = api.delete_workout(parsed_id)
            else:
                response = _garmin_transport_call(
                    api, "delete", f"/workout-service/workout/{parsed_id}"
                )
        except Exception as exc:
            raise RuntimeError(f"No se pudo borrar el entrenamiento {parsed_id}: {exc}") from exc
    return {"ok": True, "workout_id": str(parsed_id), "response": response}

@mcp.tool
def get_scheduled_workouts(year: int = None, month: int = None) -> dict:
    """Entrenamientos planificados en el calendario de Garmin Connect para un mes.
    Por defecto usa el mes actual. month: 1-12 (enero=1).
    Incluye el deporte, nombre, fecha y ID para obtener el detalle completo.
    """
    today = _today_local()
    y = int(year) if year else today.year
    m = int(month) if month else today.month
    # La API de Garmin usa mes 0-indexado (enero=0)
    with FETCH_LOCK:
        api = _get_api()
        try:
            # Intentar con el método de la librería si existe, si no usar connectapi
            if hasattr(api, "get_workouts_calendar"):
                data = api.get_workouts_calendar(y, m)
            else:
                data = api.connectapi(f"/calendar-service/year/{y}/month/{m - 1}")
        except Exception as e:
            raise RuntimeError(f"No se pudieron obtener los entrenamientos planificados de {y}/{m:02d}: {e}")
    # Filtrar solo elementos tipo workout del calendario
    items = data if isinstance(data, list) else (data.get("calendarItems") or data.get("items") or [data] if isinstance(data, dict) else [])
    workouts = [i for i in items if isinstance(i, dict) and i.get("itemType", "").lower() in ("workout", "garmincoach", "")]
    return {
        "year": y,
        "month": m,
        "calendar_raw": data,
        "workouts_this_month": workouts,
        "total_items": len(items),
    }


@mcp.tool
def get_todays_workout() -> dict:
    """Entrenamiento planificado para hoy en Garmin Connect.
    Acceso rápido sin necesidad de especificar fecha.
    """
    today = _today_local()
    with FETCH_LOCK:
        api = _get_api()
        try:
            if hasattr(api, "get_workouts_calendar"):
                data = api.get_workouts_calendar(today.year, today.month)
            else:
                data = api.connectapi(f"/calendar-service/year/{today.year}/month/{today.month - 1}")
        except Exception as e:
            raise RuntimeError(f"No se pudo obtener el calendario de hoy: {e}")
    items = data if isinstance(data, list) else (data.get("calendarItems") or data.get("items") or [])
    today_iso = today.isoformat()
    todays = [i for i in items if isinstance(i, dict) and str(i.get("date", "")).startswith(today_iso)]
    return {
        "date": today_iso,
        "todays_items": todays,
        "has_workout": any(i.get("itemType", "").lower() in ("workout", "garmincoach") for i in todays),
        "calendar_raw": data,
    }


@mcp.tool
def get_workout_library(start: int = 0, limit: int = 20) -> dict:
    """Biblioteca de entrenamientos guardados en Garmin Connect.
    Devuelve nombre, deporte e ID de cada entrenamiento guardado.
    start: offset para paginación. limit: máximo de resultados (máx 100).
    """
    limit = max(1, min(100, int(limit)))
    with FETCH_LOCK:
        api = _get_api()
        try:
            if hasattr(api, "get_workouts"):
                data = api.get_workouts(start, limit)
            else:
                data = api.connectapi(f"/workout-service/workouts?start={start}&limit={limit}&myWorkoutsOnly=true&sharedWorkoutsOnly=false")
        except Exception as e:
            raise RuntimeError(f"No se pudo obtener la biblioteca de entrenamientos: {e}")
    return {"start": start, "limit": limit, "workouts": data}


@mcp.tool
def get_workout_detail(workout_id: str) -> dict:
    """Detalle completo de un entrenamiento: pasos, series, zonas de FC/potencia y objetivos.
    workout_id: ID numérico del entrenamiento (obtenible con get_workout_library o get_scheduled_workouts).
    """
    with FETCH_LOCK:
        api = _get_api()
        try:
            if hasattr(api, "get_workout_by_id"):
                data = api.get_workout_by_id(workout_id)
            else:
                data = api.connectapi(f"/workout-service/workout/{workout_id}")
        except Exception as e:
            raise RuntimeError(f"No se pudo obtener el detalle del entrenamiento {workout_id}: {e}")
    return {"workout_id": workout_id, "workout": data}


@mcp.tool
def get_training_plans() -> dict:
    """Planes de entrenamiento activos en Garmin Connect.
    Incluye el nombre del plan, deporte, fase actual y fechas.
    """
    with FETCH_LOCK:
        api = _get_api()
        try:
            if hasattr(api, "get_training_plans"):
                data = api.get_training_plans()
            else:
                data = api.connectapi("/trainingplan-service/trainingplan/plans")
        except Exception as e:
            raise RuntimeError(f"No se pudieron obtener los planes de entrenamiento: {e}")
    return {"training_plans": data}


@mcp.tool
def get_training_plan_detail(plan_id: str) -> dict:
    """Detalle completo de un plan de entrenamiento: fases, semanas y workouts programados.
    plan_id: ID del plan (obtenible con get_training_plans).
    """
    with FETCH_LOCK:
        api = _get_api()
        data = None
        for path in (f"/trainingplan-service/trainingplan/phased/{plan_id}",
                     f"/trainingplan-service/trainingplan/fbt-adaptive/{plan_id}"):
            try:
                data = api.connectapi(path)
                if data:
                    break
            except Exception:
                continue
    if data is None:
        raise RuntimeError(f"No se pudo obtener el detalle del plan {plan_id}")
    return {"plan_id": plan_id, "training_plan": data}


@mcp.tool
def schedule_workout(workout_id: str, target_date: str) -> dict:
    """Planifica un entrenamiento de la biblioteca en una fecha concreta.
    workout_id: ID del entrenamiento a programar.
    target_date: fecha en formato YYYY-MM-DD.
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        try:
            if hasattr(api, "schedule_workout"):
                data = api.schedule_workout(workout_id, parsed)
            else:
                data = api.garth.post("connectapi", f"/workout-service/schedule/{workout_id}", json={"date": parsed})
        except Exception as e:
            raise RuntimeError(f"No se pudo planificar el entrenamiento {workout_id} para {parsed}: {e}")
    return {"ok": True, "workout_id": workout_id, "date": parsed, "response": data}


@mcp.tool
def unschedule_workout(schedule_id: str) -> dict:
    """Elimina un entrenamiento de la planificación por su schedule ID.
    schedule_id: ID de la entrada en el calendario (campo scheduledWorkoutId en get_scheduled_workouts).
    """
    with FETCH_LOCK:
        api = _get_api()
        try:
            if hasattr(api, "unschedule_workout"):
                data = api.unschedule_workout(schedule_id)
            else:
                data = api.garth.delete("connectapi", f"/workout-service/schedule/{schedule_id}")
        except Exception as e:
            raise RuntimeError(f"No se pudo eliminar el workout planificado {schedule_id}: {e}")
    return {"ok": True, "schedule_id": schedule_id, "response": data}


@mcp.tool
def get_nutrition_log(target_date: str = None) -> dict:
    """Registro de alimentación del día: alimentos, macronutrientes y calorías.
    Requiere que el usuario registre alimentos en Garmin Connect o la app.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        food_log, meals, settings = None, None, None
        for method, path in (
            ("food_log",    f"/nutrition-service/food/logs/{parsed}"),
            ("meals",       f"/nutrition-service/meals/{parsed}"),
            ("settings",    f"/nutrition-service/settings/{parsed}"),
        ):
            try:
                result = api.connectapi(path)
                if method == "food_log":
                    food_log = result
                elif method == "meals":
                    meals = result
                else:
                    settings = result
            except Exception:
                pass
    if food_log is None and meals is None:
        raise RuntimeError(f"No hay datos de nutrición para {parsed}. Asegúrate de registrar alimentos en Garmin Connect.")
    return {
        "date": parsed,
        "food_log": food_log,
        "meals": meals,
        "settings": settings,
    }

# === WORKOUT & CALENDAR TOOLS END ===

# === EXTRA API TOOLS END ===

# === HISTORICAL DATA TOOLS END ===

# === NEW GARMIN API TOOLS START ===

@mcp.tool
def upload_activity(file_base64: str, name: str = "", description: str = "", activity_type: str = "") -> dict:
    """Sube un fichero .fit a Garmin Connect.
    file_base64: contenido del fichero codificado en base64.
    name: nombre de la actividad (opcional).
    description: descripción (opcional).
    activity_type: tipo de actividad, p.ej. 'running', 'cycling' (opcional).
    """
    import base64 as _b64, tempfile, os
    try:
        data = _b64.b64decode(file_base64)
    except Exception as e:
        raise ValueError(f"file_base64 no es base64 válido: {e}")
    with FETCH_LOCK:
        api = _get_api()
        with tempfile.NamedTemporaryFile(suffix=".fit", delete=False) as f:
            f.write(data)
            tmp_path = f.name
        try:
            result = api.upload_activity(tmp_path)
        except Exception as e:
            raise RuntimeError(f"Error subiendo actividad: {e}")
        finally:
            os.unlink(tmp_path)
    return {"ok": True, "result": result, "name": name or None}


@mcp.tool
def download_activity(activity_id: str, format: str = "gpx") -> dict:
    """Descarga una actividad en el formato indicado y devuelve el contenido en base64.
    format: 'gpx' (por defecto), 'tcx', 'kml', 'csv', 'fit' / 'original'.
    """
    import base64 as _b64
    fmt_map = {
        "gpx": "GPX",
        "tcx": "TCX",
        "kml": "KML",
        "csv": "CSV",
        "fit": "ORIGINAL",
        "original": "ORIGINAL",
    }
    fmt_key = fmt_map.get(format.lower())
    if fmt_key is None:
        raise ValueError(f"Formato '{format}' no soportado. Usa: gpx, tcx, kml, csv, fit.")
    fmt_enum = getattr(Garmin.ActivityDownloadFormat, fmt_key, None)
    if fmt_enum is None:
        raise ValueError(f"ActivityDownloadFormat.{fmt_key} no existe en esta versión de garminconnect.")
    with FETCH_LOCK:
        api = _get_api()
        try:
            data = api.download_activity(int(activity_id), dl_fmt=fmt_enum)
        except Exception as e:
            raise RuntimeError(f"Error descargando actividad {activity_id} en formato {format}: {e}")
    return {
        "activity_id": activity_id,
        "format": format,
        "content_base64": _b64.b64encode(data).decode(),
        "size_bytes": len(data),
    }


@mcp.tool
def get_devices() -> dict:
    """Lista todos los dispositivos Garmin registrados en la cuenta (relojes, sensores, etc.)."""
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_devices",))
    if data is None:
        raise RuntimeError(err or "No se pudieron obtener los dispositivos.")
    return {"devices": data}


@mcp.tool
def get_device_settings(device_id: str) -> dict:
    """Configuración detallada de un dispositivo Garmin.
    device_id: identificador del dispositivo (obtenible con get_devices).
    """
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_device_settings",), device_id)
    if data is None:
        raise RuntimeError(err or f"No se pudo obtener configuración del dispositivo {device_id}.")
    return {"device_id": device_id, "settings": data}


@mcp.tool
def get_max_metrics(target_date: str = None) -> dict:
    """Métricas máximas: VO2max, umbral de lactato, capacidad anaeróbica, potencia máxima.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_max_metrics",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay métricas máximas para {parsed}.")
    return {"date": parsed, "max_metrics": data}


@mcp.tool
def get_body_battery(target_date: str = None) -> dict:
    """Serie temporal del Body Battery a lo largo de un día concreto.
    Devuelve los valores horarios, no solo el resumen.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_body_battery",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay datos de Body Battery para {parsed}.")
    return {"date": parsed, "body_battery": data}


@mcp.tool
def get_heart_rates(target_date: str = None) -> dict:
    """Serie temporal de frecuencia cardíaca durante un día (lecturas cada ~2 min).
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_heart_rates",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay datos de FC para {parsed}.")
    return {"date": parsed, "heart_rates": data}


@mcp.tool
def get_sleep_data(target_date: str = None) -> dict:
    """Datos completos de sueño: fases, duración, puntuación, respiración nocturna, SpO2.
    Formato fecha: YYYY-MM-DD de la noche (por defecto ayer).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_sleep_data",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay datos de sueño para {parsed}.")
    return {"date": parsed, "sleep_data": data}


@mcp.tool
def get_hrv_data(target_date: str = None) -> dict:
    """Datos detallados de VFC (variabilidad de FC): valores nocturnos, estado, baseline, últimas 5 noches.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_hrv_data",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay datos de VFC para {parsed}.")
    return {"date": parsed, "hrv_data": data}


@mcp.tool
def get_training_status(target_date: str = None) -> dict:
    """Estado de entrenamiento detallado: carga aguda, carga crónica, estado actual y VO2max.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_training_status",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay estado de entrenamiento para {parsed}.")
    return {"date": parsed, "training_status": data}


@mcp.tool
def get_training_readiness(target_date: str = None) -> dict:
    """Predisposición para entrenar detallada: puntuación, factores, recomendación de carga.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_training_readiness",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay datos de predisposición para {parsed}.")
    return {"date": parsed, "training_readiness": data}


@mcp.tool
def get_rhr_day(target_date: str = None) -> dict:
    """FC en reposo medida un día concreto.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_rhr_day",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay FC en reposo para {parsed}.")
    return {"date": parsed, "rhr": data}


@mcp.tool
def get_stress_data(target_date: str = None) -> dict:
    """Serie temporal del nivel de estrés durante el día (0-100, lectura cada ~3 min).
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_stress_data",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay datos de estrés para {parsed}.")
    return {"date": parsed, "stress_data": data}


@mcp.tool
def get_user_summary(target_date: str = None) -> dict:
    """Resumen diario del usuario: pasos, calorías, distancia total, minutos intensidad, pisos.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_user_summary",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay resumen de usuario para {parsed}.")
    return {"date": parsed, "user_summary": data}


@mcp.tool
def get_stats(target_date: str = None) -> dict:
    """Estadísticas diarias crudas: pasos, calorías activas y en reposo, minutos intensidad, pisos.
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_stats",), parsed)
    if data is None:
        raise RuntimeError(err or f"No hay estadísticas para {parsed}.")
    return {"date": parsed, "stats": data}

# === NEW GARMIN API TOOLS END ===

# === COACH COMPACT TOOLS START ===
# Herramientas compactas para análisis de entrenamiento, portadas de Taxuspt/garmin_mcp
# (Apache-2.0) y adaptadas al patrón de este servidor (_get_api + FETCH_LOCK).
# Son ADITIVAS: no tocan get_activities_in_range ni los endpoints REST que usa n8n.
import calendar as _calendar
import gzip as _gzip
import io as _io
import zipfile as _zipfile

_COACH_MAX_DAYS = 90
_COACH_WORKOUT_KINDS = {"workout", "entrenamiento", "garmincoach"}


def _coach_parse_range(start_date: str, end_date: str, max_days: int = _COACH_MAX_DAYS) -> tuple[date, date]:
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError as e:
        raise ValueError(f"Fecha inválida: {e}. Usa YYYY-MM-DD.")
    if end < start:
        raise ValueError("end_date debe ser igual o posterior a start_date.")
    days = (end - start).days + 1
    if days > max_days:
        raise ValueError(f"Rango demasiado grande ({days} días). Máximo {max_days}.")
    return start, end


def _coach_months(start: date, end: date) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def _coach_fetch_month(api: Garmin, year: int, month: int) -> list[dict]:
    """Items crudos del calendario de un mes (month 1-12)."""
    if hasattr(api, "get_scheduled_workouts"):
        data = api.get_scheduled_workouts(year, month)
    else:
        data = api.connectapi(f"/calendar-service/year/{year}/month/{month - 1}")
    items = data.get("calendarItems") if isinstance(data, dict) else data
    return [i for i in (items or []) if isinstance(i, dict)]


def _coach_pace(speed_ms: Any) -> str | None:
    """m/s -> 'M:SS' por km."""
    try:
        v = float(speed_ms)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    secs = round(1000.0 / v)
    return f"{secs // 60}:{secs % 60:02d}"


@mcp.tool
def get_calendar_range(start_date: str, end_date: str, include_activities: bool = False) -> dict:
    """Calendario de Garmin Connect entre dos fechas (YYYY-MM-DD), en formato compacto.
    Devuelve entrenamientos planificados (y carreras/eventos) ordenados por fecha, SIN el
    volcado crudo del mes. Con include_activities=true añade también las actividades ya
    ejecutadas del calendario. Máximo 90 días.
    Cada entrenamiento trae workout_id (para get_workout_compact) y scheduled_workout_id.
    Aviso: 'completed' de Garmin suele quedarse en false aunque la sesión esté corrida;
    cruza planificado y ejecutado por fecha y nombre.
    """
    start, end = _coach_parse_range(start_date, end_date)
    seen: set = set()
    out: list[dict] = []
    with FETCH_LOCK:
        api = _get_api()
        for y, m in _coach_months(start, end):
            try:
                items = _coach_fetch_month(api, y, m)
            except Exception as e:
                raise RuntimeError(f"No se pudo leer el calendario de {y}/{m:02d}: {e}")
            for it in items:
                day = it.get("date")
                if not isinstance(day, str) or not (start_date <= day <= end_date):
                    continue
                raw_kind = (it.get("itemType") or "").lower()
                # Garmin devuelve itemType localizado ("Entrenamiento" en cuenta en español).
                if raw_kind == "activity":
                    kind = "activity"
                elif raw_kind in _COACH_WORKOUT_KINDS or it.get("workoutId"):
                    kind = "workout"
                elif raw_kind in ("event", "race", "evento", "carrera"):
                    kind = "event"
                else:
                    continue  # goal, nap, badge, etc.
                if kind == "activity" and not include_activities:
                    continue
                key = (kind, it.get("id"), it.get("workoutId"), day, it.get("title"))
                if key in seen:
                    continue
                seen.add(key)
                row = {
                    "date": day,
                    "type": kind,
                    "title": it.get("title"),
                    "sport": it.get("sportTypeKey"),
                    "workout_id": it.get("workoutId"),
                    "scheduled_workout_id": it.get("id") if kind == "workout" else None,
                    "completed": it.get("completed"),
                }
                if kind == "activity":
                    # En el calendario, duration va en ms y distance en cm.
                    row["activity_id"] = it.get("id")
                    row["activity_type_id"] = it.get("activityTypeId")  # 1 = running
                    row["distance_km"] = round(it["distance"] / 100000, 2) if it.get("distance") else None
                    row["duration_min"] = round(it["duration"] / 60000, 1) if it.get("duration") else None
                    row["avg_hr"] = it.get("averageHR")
                elif kind == "workout":
                    row["estimated_duration_min"] = (
                        round(it["estimatedDurationInSecs"] / 60, 1) if it.get("estimatedDurationInSecs") else None
                    )
                    row["estimated_distance_km"] = (
                        round(it["estimatedDistanceInMeters"] / 1000, 2) if it.get("estimatedDistanceInMeters") else None
                    )
                else:
                    row["distance_m"] = it.get("distance")
                    row["is_race"] = it.get("isRace")
                out.append({k: v for k, v in row.items() if v is not None})
    out.sort(key=lambda r: (r["date"], r.get("title") or ""))
    return {"start_date": start_date, "end_date": end_date, "count": len(out), "items": out}


_STEP_TYPES = {1: "warmup", 2: "cooldown", 3: "interval", 4: "recovery", 5: "rest", 6: "repeat"}


def _coach_step(step: dict) -> dict:
    """Aplana un paso del workout DTO. En el DTO targetValueOne = ritmo MÁS RÁPIDO (m/s mayor)."""
    stype = step.get("stepType") or {}
    cond = step.get("endCondition") or {}
    ttype = step.get("targetType") or {}
    row: dict[str, Any] = {
        "type": stype.get("stepTypeKey") or _STEP_TYPES.get(stype.get("stepTypeId")),
    }
    if step.get("type") == "RepeatGroupDTO" or row["type"] == "repeat":
        row["type"] = "repeat"
        row["iterations"] = step.get("numberOfIterations")
        row["steps"] = [_coach_step(s) for s in (step.get("workoutSteps") or [])]
        return row
    ckey = cond.get("conditionTypeKey")
    val = step.get("endConditionValue")
    if ckey == "distance":
        row["distance_m"] = val
    elif ckey == "time":
        row["duration_s"] = val
    else:
        row["end"] = ckey
    tkey = ttype.get("workoutTargetTypeKey")
    row["target"] = tkey
    if tkey == "pace.zone":
        row["pace_fast"] = _coach_pace(step.get("targetValueOne"))
        row["pace_slow"] = _coach_pace(step.get("targetValueTwo"))
    elif tkey and tkey != "no.target":
        row["target_low"] = step.get("targetValueOne")
        row["target_high"] = step.get("targetValueTwo")
    return row


@mcp.tool
def get_workout_compact(workout_id: str) -> dict:
    """Entrenamiento de Garmin en formato compacto: pasos aplanados con ritmo objetivo en M:SS/km
    (pace_fast / pace_slow), distancia o duración de cada paso y repeticiones.
    Alternativa ligera a get_workout_detail (que devuelve el DTO completo).
    Si el entrenamiento fue borrado de la biblioteca, Garmin responde 404: usa entonces
    get_activity_fit_messages con message_types ["workout","workout_step"] sobre la actividad.
    """
    with FETCH_LOCK:
        api = _get_api()
        try:
            data = api.get_workout_by_id(workout_id) if hasattr(api, "get_workout_by_id") \
                else api.connectapi(f"/workout-service/workout/{workout_id}")
        except Exception as e:
            raise RuntimeError(f"No se pudo obtener el entrenamiento {workout_id}: {e}")
    segments = (data or {}).get("workoutSegments") or []
    steps: list[dict] = []
    for seg in segments:
        steps.extend(_coach_step(s) for s in (seg.get("workoutSteps") or []))
    return {
        "workout_id": str(workout_id),
        "name": (data or {}).get("workoutName"),
        "sport": ((data or {}).get("sportType") or {}).get("sportTypeKey"),
        "estimated_duration_min": round(data["estimatedDurationInSecs"] / 60, 1) if (data or {}).get("estimatedDurationInSecs") else None,
        "estimated_distance_km": round(data["estimatedDistanceInMeters"] / 1000, 2) if (data or {}).get("estimatedDistanceInMeters") else None,
        "steps": steps,
    }


def _coach_training_status_day(api: Garmin, day: str) -> dict | None:
    data = api.get_training_status(day)
    if not data:
        return None
    recent = data.get("mostRecentTrainingStatus") or {}
    latest = recent.get("latestTrainingStatusData") or {}
    status: dict = {}
    for dev in latest.values():
        if not isinstance(dev, dict):
            continue
        if dev.get("primaryTrainingDevice"):
            status = dev
            break
        if not status:
            status = dev
    acute = status.get("acuteTrainingLoadDTO") or {}
    vo2 = ((data.get("mostRecentVO2Max") or {}).get("generic") or {}).get("vo2MaxValue")
    entry: dict[str, Any] = {"date": day}
    atl = acute.get("dailyTrainingLoadAcute")
    ctl = acute.get("dailyTrainingLoadChronic")
    if atl is not None:
        entry["atl"] = round(atl, 1)
    if ctl is not None:
        entry["ctl"] = round(ctl, 1)
    if atl is not None and ctl is not None:
        entry["tsb"] = round(ctl - atl, 1)
    if acute.get("dailyAcuteChronicWorkloadRatio") is not None:
        entry["acwr"] = round(acute["dailyAcuteChronicWorkloadRatio"], 2)
    if acute.get("acwrStatus"):
        entry["acwr_status"] = acute["acwrStatus"]
    if status.get("trainingStatusFeedbackPhrase"):
        entry["training_status"] = status["trainingStatusFeedbackPhrase"]
    if vo2 is not None:
        entry["vo2_max"] = round(vo2, 1)
    return entry if len(entry) > 1 else None


def _coach_status_series(start_date: str, end_date: str) -> list[dict]:
    start, end = _coach_parse_range(start_date, end_date)
    series: list[dict] = []
    with FETCH_LOCK:
        api = _get_api()
        d = start
        while d <= end:
            try:
                row = _coach_training_status_day(api, d.isoformat())
                if row:
                    series.append(row)
            except Exception:
                pass  # días sin datos
            d += timedelta(days=1)
    return series


@mcp.tool
def get_training_load_trend(start_date: str, end_date: str) -> dict:
    """Carga de entrenamiento de Garmin por día entre dos fechas: ATL (aguda 7d), CTL (crónica 42d),
    TSB (CTL-ATL), ACWR y estado de entreno. Máximo 90 días (1 petición a Garmin por día).
    OJO: el ACWR de Garmin NO es comparable con el ACWR/TRIMP calculado en n8n.
    """
    series = _coach_status_series(start_date, end_date)
    if not series:
        raise RuntimeError(f"Sin datos de carga entre {start_date} y {end_date}.")
    for r in series:
        r.pop("vo2_max", None)
    return {"start_date": start_date, "end_date": end_date, "days_with_data": len(series), "trend": series}


@mcp.tool
def get_vo2max_trend(start_date: str, end_date: str) -> dict:
    """Tendencia de VO2max (running) por día entre dos fechas. Garmin solo recalcula tras una
    actividad: los días intermedios arrastran el último valor (carried_forward=true).
    Cambios <0,5 son ruido; mira la dirección a 4-6 semanas. Máximo 90 días.
    """
    series = _coach_status_series(start_date, end_date)
    trend: list[dict] = []
    last = None
    for r in series:
        v = r.get("vo2_max")
        if v is None:
            continue
        trend.append({"date": r["date"], "vo2_max": v, "carried_forward": last is not None and v == last})
        last = v
    if not trend:
        raise RuntimeError(f"Sin datos de VO2max entre {start_date} y {end_date}.")
    return {
        "start_date": start_date,
        "end_date": end_date,
        "first_vo2_max": trend[0]["vo2_max"],
        "latest_vo2_max": trend[-1]["vo2_max"],
        "change": round(trend[-1]["vo2_max"] - trend[0]["vo2_max"], 1),
        "trend": trend,
    }


def _coach_fit_bytes(raw: bytes) -> bytes:
    if raw[:2] == b"PK":
        with _zipfile.ZipFile(_io.BytesIO(raw)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".fit")]
            if not names:
                raise ValueError("El ZIP no contiene ningún .fit")
            return zf.read(names[0])
    if raw[:2] == b"\x1f\x8b":
        return _gzip.decompress(raw)
    return raw


def _coach_fit_value(v: Any) -> Any:
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).hex()
    if isinstance(v, (list, tuple)):
        return [_coach_fit_value(i) for i in v]
    iso = getattr(v, "isoformat", None)
    if callable(iso):
        try:
            return iso()
        except (TypeError, ValueError):
            pass
    return str(v)


_FIT_INTENSITY = {0: "active", 1: "rest", 2: "warmup", 3: "cooldown", 4: "recovery", 5: "interval", 6: "other"}


def _coach_fit_fields(msg: Any, include_nulls: bool = False) -> dict[str, Any]:
    """Campos de un mensaje FIT como dict. Omite nulos y mapea intensity numérico."""
    mname = str(getattr(msg, "name", None) or "")
    out: dict[str, Any] = {}
    for f in msg.fields:
        value = _coach_fit_value(f.value)
        if value is None and not include_nulls:
            continue
        key = f.name or f"unknown_{getattr(f, 'def_num', '?')}"
        if mname == "workout_step" and key == "intensity" and isinstance(value, int) and not isinstance(value, bool):
            value = _FIT_INTENSITY.get(value, value)
        out[key] = {"value": value, "units": f.units} if f.units else value
    return out


@mcp.tool
def get_activity_fit_messages(
    activity_id: str,
    message_types: list[str] | None = None,
    include_records: bool = False,
    message_offset: int = 0,
    message_limit: int = 500,
    include_nulls: bool = False,
) -> dict:
    """Mensajes del FIT original de una actividad (fuente de verdad del reloj), paginados.
    Para el ritmo objetivo realmente ejecutado usa message_types ["workout","workout_step"]:
    en el FIT, custom_target_speed_low = ritmo MÁS LENTO y custom_target_speed_high = más rápido
    (orden inverso al DTO del workout). Un workout creado DESPUÉS de correr no aparece en el FIT.
    Los 'record' (1/s) se omiten salvo include_records=true; pagina con next_offset.
    message_limit: 1-5000 (por defecto 500). Los campos nulos se omiten salvo include_nulls=true.
    En workout_step, intensity numérico se traduce (4 -> recovery, etc.).
    """
    try:
        import fitparse  # type: ignore
    except ImportError:
        raise RuntimeError("Falta la librería fitparse (pip install fitparse).")
    if message_offset < 0 or not 1 <= message_limit <= 5000:
        raise ValueError("message_offset >= 0 y message_limit entre 1 y 5000.")
    with FETCH_LOCK:
        api = _get_api()
        raw = api.download_activity(int(activity_id), dl_fmt=Garmin.ActivityDownloadFormat.ORIGINAL)
    if not raw:
        raise RuntimeError(f"Garmin no devolvió FIT para la actividad {activity_id}.")
    fit = fitparse.FitFile(_io.BytesIO(_coach_fit_bytes(bytes(raw))))
    selected = {t.strip().lower() for t in message_types if t and t.strip()} if message_types else None
    counts: dict[str, int] = {}
    eligible: list[Any] = []
    for msg in fit.get_messages():
        name = str(getattr(msg, "name", None) or "unknown")
        counts[name] = counts.get(name, 0) + 1
        lname = name.lower()
        if lname == "record" and not (include_records and (selected is None or "record" in selected)):
            continue
        if selected is not None and lname not in selected:
            continue
        if selected is None and lname != "record" and counts[name] > 100:
            continue  # tipos de alta frecuencia: solo con message_types explícito
        eligible.append(msg)
    page = eligible[message_offset:message_offset + message_limit]
    messages = [
        {
            "type": str(getattr(m, "name", None) or "unknown"),
            "fields": _coach_fit_fields(m, include_nulls),
        }
        for m in page
    ]
    result: dict[str, Any] = {
        "activity_id": str(activity_id),
        "message_counts": counts,
        "total_eligible": len(eligible),
        "offset": message_offset,
        "returned": len(messages),
        "messages": messages,
    }
    if message_offset + len(messages) < len(eligible):
        result["next_offset"] = message_offset + len(messages)
    return result

import asyncio as _asyncio


def _coach_hr_series(fit) -> list[tuple[float, int]]:
    out: list[tuple[float, int]] = []
    for msg in fit.get_messages("record"):
        vals = {f.name: f.value for f in msg}
        ts, hr = vals.get("timestamp"), vals.get("heart_rate")
        if ts is None or not isinstance(hr, (int, float)) or hr <= 0:
            continue
        out.append((ts.timestamp() if hasattr(ts, "timestamp") else float(ts), int(hr)))
    return out


def _coach_sustained_peak(series: list[tuple[float, int]], window_s: int = 5) -> dict:
    """Mayor media de FC en una ventana de window_s segundos (descarta picos de 1-2 s)."""
    if not series:
        return {"raw_max": None, "sustained_max": None, "samples": 0}
    raw_max = max(h for _, h in series)
    best = None
    lo = 0
    total = 0
    for i, (t, h) in enumerate(series):
        total += h
        while t - series[lo][0] >= window_s:
            total -= series[lo][1]
            lo += 1
        n = i - lo + 1
        if n >= max(2, int(window_s * 0.6)):
            avg = total / n
            if best is None or avg > best:
                best = avg
    sustained = round(best, 1) if best is not None else None
    return {
        "raw_max": raw_max,
        "sustained_max": sustained,
        "spike_gap": round(raw_max - sustained, 1) if sustained is not None else None,
        "samples": len(series),
    }


def _coach_activity_hr_peak(activity_id: int, window_s: int = 5) -> dict:
    import fitparse  # type: ignore
    with FETCH_LOCK:
        api = _get_api()
        raw = api.download_activity(int(activity_id), dl_fmt=Garmin.ActivityDownloadFormat.ORIGINAL)
    if not raw:
        raise RuntimeError(f"Garmin no devolvió FIT para la actividad {activity_id}.")
    fit = fitparse.FitFile(_io.BytesIO(_coach_fit_bytes(bytes(raw))))
    res = _coach_sustained_peak(_coach_hr_series(fit), window_s)
    res["activity_id"] = str(activity_id)
    res["window_s"] = window_s
    return res


@mcp.tool
def get_activity_hr_peak(activity_id: str, window_s: int = 5) -> dict:
    """Pico de FC de una actividad calculado desde los records del FIT: raw_max (puntual) y
    sustained_max (mayor media en una ventana de window_s segundos, por defecto 5).
    spike_gap = raw_max - sustained_max; un gap >= 6 ppm sugiere artefacto del sensor óptico."""
    if not 2 <= window_s <= 60:
        raise ValueError("window_s entre 2 y 60.")
    return _coach_activity_hr_peak(int(activity_id), window_s)


@mcp.custom_route("/hrmax/candidates", methods=["GET"])
async def hrmax_candidates_web(request: Request) -> JSONResponse:
    """Candidatos a FCmáx: carreras (running) del rango con maxHR de resumen >= min_hr,
    con pico sostenido calculado desde el FIT. Para el job semanal de n8n."""
    start_date = request.query_params.get("start_date", "").strip()
    end_date = request.query_params.get("end_date", "").strip() or date.today().isoformat()
    try:
        min_hr = int(request.query_params.get("min_hr", "170"))
        window_s = int(request.query_params.get("window_s", "5"))
    except ValueError:
        return JSONResponse({"error": "min_hr y window_s deben ser enteros"}, status_code=400)
    if not start_date or not 2 <= window_s <= 60:
        return JSONResponse({"error": "start_date (YYYY-MM-DD) obligatorio; window_s 2-60"}, status_code=400)
    try:
        with FETCH_LOCK:
            api = _get_api()
            acts = api.get_activities_by_date(start_date, end_date, None) or []
    except Exception as exc:
        return JSONResponse({"error": f"Garmin no disponible: {exc}"}, status_code=503)
    out = []
    for a in acts:
        if not isinstance(a, dict):
            continue
        tk = ((a.get("activityType") or {}).get("typeKey") or "").lower()
        mx = a.get("maxHR")
        if "run" not in tk or not isinstance(mx, (int, float)) or mx < min_hr:
            continue
        row = {
            "activity_id": a.get("activityId"),
            "name": a.get("activityName"),
            "date": (a.get("startTimeLocal") or "")[:10],
            "summary_max_hr": mx,
        }
        try:
            row.update(await _asyncio.to_thread(_coach_activity_hr_peak, a.get("activityId"), window_s))
        except Exception as exc:
            row["error"] = str(exc)
        out.append(row)
    out.sort(key=lambda r: (r.get("sustained_max") or 0), reverse=True)
    return JSONResponse({"candidates": out, "count": len(out), "window_s": window_s, "min_hr": min_hr})
# === COACH COMPACT TOOLS END ===


# === COMPACT ANALYSIS TOOLS START ===
# Cuatro herramientas que calculan EN EL SERVIDOR lo que antes obligaba a volcar actividades enteras
# (get_activity_full, get_activities_in_range...) para sacar unos pocos números. Devuelven solo cifras.
_CA_RUNNING_TYPE_IDS = {1, 6, 7, 8, 18, 153, 154, 156, 181}
_CA_ZONE_TARGETS = {"Z1": (80, 85), "Z2": (12, 18), "Z3": (2, 10)}
_CA_HARD_LABELS = {"TEMPO", "LACTATE_THRESHOLD", "VO2MAX", "ANAEROBIC_CAPACITY", "SPEED"}
_CA_MAX_ACTIVITIES = 60
_CA_RECORDS_CACHE: dict[int, list[tuple[float, int, float | None]]] = {}


def _ca_is_running(act: dict[str, Any]) -> bool:
    atype = act.get("activityType") if isinstance(act.get("activityType"), dict) else {}
    if atype.get("typeId") in _CA_RUNNING_TYPE_IDS or atype.get("parentTypeId") == 1:
        return True
    key = str(atype.get("typeKey") or "").lower()
    return "run" in key or "correr" in key


def _ca_day(act: dict[str, Any]) -> str:
    return str(act.get("startTimeLocal") or "")[:10]


def _ca_num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _ca_list_activities(start_date: str, end_date: str) -> list[dict[str, Any]]:
    with FETCH_LOCK:
        api = _get_api()
        acts = api.get_activities_by_date(start_date, end_date) or []
    return [a for a in acts if isinstance(a, dict)]


def _ca_records(activity_id: int) -> list[tuple[float, int, float | None]]:
    """(timestamp, fc, velocidad m/s) de cada record del FIT. Las actividades no cambian: se cachean."""
    cached = _CA_RECORDS_CACHE.get(activity_id)
    if cached is not None:
        return cached
    # Reuse the Stryd decoded FIT cache even when the activity has no Stryd.
    # This avoids downloading and parsing the same FIT a second time.
    recs = _running.fit_records(_stryd_parsed(activity_id))
    if len(_CA_RECORDS_CACHE) >= 64:
        _CA_RECORDS_CACHE.pop(next(iter(_CA_RECORDS_CACHE)))
    _CA_RECORDS_CACHE[activity_id] = recs
    return recs


def _ca_zone_seconds(recs: list[tuple[float, int, float | None]], z1_upper: int, z2_upper: int) -> dict[str, float]:
    """Segundos en Z1 (fc < z1_upper), Z2 (z1_upper <= fc <= z2_upper) y Z3 (fc > z2_upper).
    Cada record pesa lo que dura hasta el siguiente (máx. 10 s, para no contar pausas)."""
    out = {"Z1": 0.0, "Z2": 0.0, "Z3": 0.0}
    for i, (t, hr, _) in enumerate(recs):
        dt = min(max(recs[i + 1][0] - t, 0.0), 10.0) if i + 1 < len(recs) else 1.0
        out["Z1" if hr < z1_upper else ("Z2" if hr <= z2_upper else "Z3")] += dt
    return out


def _ca_pct(zones: dict[str, float]) -> dict[str, float | None]:
    total = sum(zones.values())
    return {z: (round(100 * s / total, 1) if total > 0 else None) for z, s in zones.items()}


def _ca_vs_target(pct: dict[str, float | None]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for z, (lo, hi) in _CA_ZONE_TARGETS.items():
        v = pct.get(z)
        out[z] = None if v is None else ("dentro" if lo <= v <= hi else ("por_debajo" if v < lo else "por_encima"))
    return out


@mcp.tool
def get_time_in_zones(
    start_date: str,
    end_date: str,
    z1_upper: int = 140,
    z2_upper: int = 165,
    activity_type: str = "running",
) -> dict:
    """Tiempo en TUS 3 zonas de FC (Z1 < z1_upper, Z2 hasta z2_upper incluido, Z3 por encima; por defecto 140/165)
    por actividad y en total del periodo, con el % real frente al objetivo semanal 80-85 / 12-18 / 2-10.
    Calculado desde los records del FIT (no reagrupa las 5 zonas de Garmin, que no coinciden con las tuyas).
    start_date/end_date: YYYY-MM-DD, máximo 90 días y 60 actividades. activity_type: 'running' (por defecto) o 'all'.
    El % es de TIEMPO, no de sesiones. Devuelve solo cifras: usa get_activity_full si necesitas el detalle.
    """
    start, end = _coach_parse_range(start_date, end_date)
    if not 60 <= z1_upper < z2_upper <= 220:
        raise ValueError("Zonas no válidas: se requiere 60 <= z1_upper < z2_upper <= 220.")
    only_running = (activity_type or "running").strip().lower() != "all"
    acts = [a for a in _ca_list_activities(start.isoformat(), end.isoformat()) if (not only_running or _ca_is_running(a))]
    acts.sort(key=lambda a: str(a.get("startTimeLocal") or ""))
    if not acts:
        raise RuntimeError(f"Sin actividades entre {start_date} y {end_date}.")
    skipped = max(0, len(acts) - _CA_MAX_ACTIVITIES)
    acts = acts[-_CA_MAX_ACTIVITIES:]
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    total = {"Z1": 0.0, "Z2": 0.0, "Z3": 0.0}
    for a in acts:
        aid = a.get("activityId")
        try:
            secs = _ca_zone_seconds(_ca_records(int(aid)), z1_upper, z2_upper)
        except Exception as exc:
            errors.append({"activity_id": aid, "date": _ca_day(a), "error": str(exc)})
            continue
        if sum(secs.values()) <= 0:
            continue
        for z in total:
            total[z] += secs[z]
        pct = _ca_pct(secs)
        rows.append({
            "activity_id": aid, "date": _ca_day(a), "name": a.get("activityName"),
            "minutes": round(sum(secs.values()) / 60, 1),
            "z1_min": round(secs["Z1"] / 60, 1), "z2_min": round(secs["Z2"] / 60, 1), "z3_min": round(secs["Z3"] / 60, 1),
            "z1_pct": pct["Z1"], "z2_pct": pct["Z2"], "z3_pct": pct["Z3"],
        })
    if not rows:
        raise RuntimeError("Ninguna actividad del rango tiene FC en el FIT." + (f" Errores: {errors}" if errors else ""))
    tpct = _ca_pct(total)
    out: dict[str, Any] = {
        "start_date": start_date, "end_date": end_date, "activities": len(rows),
        "zones": {"Z1": f"< {z1_upper}", "Z2": f"{z1_upper}-{z2_upper}", "Z3": f"> {z2_upper}"},
        "total_minutes": round(sum(total.values()) / 60, 1),
        "total_pct": {"Z1": tpct["Z1"], "Z2": tpct["Z2"], "Z3": tpct["Z3"]},
        "objetivo_pct": {z: f"{lo}-{hi}" for z, (lo, hi) in _CA_ZONE_TARGETS.items()},
        "vs_objetivo": _ca_vs_target(tpct),
        "per_activity": rows,
    }
    if skipped:
        out["omitidas_por_limite"] = skipped
    if errors:
        out["errors"] = errors
    return out


_CA_PLANNED_KINDS = _COACH_WORKOUT_KINDS


_CA_EASY_WORDS = ("rodaje", "regenerativ", "suave", "fácil", "facil", "recuperaci")


def _ca_planned_easy(titles: list[str] | None) -> bool:
    """True si TODO lo planificado ese día es un rodaje suave/regenerativo."""
    return bool(titles) and all(any(w in str(t).lower() for w in _CA_EASY_WORDS) for t in titles)


def _ca_is_hard(act: dict[str, Any]) -> bool:
    label = str(act.get("trainingEffectLabel") or "").upper()
    aer, ana = _ca_num(act.get("aerobicTrainingEffect")), _ca_num(act.get("anaerobicTrainingEffect"))
    return label in _CA_HARD_LABELS or (aer is not None and aer >= 4.0) or (ana is not None and ana >= 2.0)


@mcp.tool
def get_weekly_summary(week_start: str = None, weeks: int = 1) -> dict:
    """Resumen compacto de una o varias semanas lunes-domingo de running: km, minutos, carga, sesiones, sesiones duras,
    días de descanso, días mínimos entre sesiones duras y, por día, lo PLANIFICADO en el calendario frente a lo EJECUTADO.
    week_start: cualquier fecha YYYY-MM-DD (se normaliza a su lunes); por defecto la semana actual. weeks: 1-12.
    Si lo planificado ese día es un rodaje (rodaje/regenerativo/suave), la sesión NUNCA cuenta como dura aunque Garmin
    la etiquete TEMPO (se marca garmin_says_hard para señalar que fue demasiado intensa para lo pautado).
    Sin plan ese día: sesión dura = etiqueta TEMPO/UMBRAL/VO2MAX/capacidad anaeróbica, o efecto aeróbico >= 4,0, o anaeróbico >= 2,0:
    una sesión planificada como rodaje puede salir dura (Garmin la clasifica por lo que hiciste, no por lo que tocaba).
    Es la lectura previa que pide pauta-entrenamiento antes de pautar una semana nueva.
    """
    weeks = int(weeks)
    if not 1 <= weeks <= 12:
        raise ValueError("weeks entre 1 y 12.")
    base = date.fromisoformat(week_start) if week_start else _today_local()
    monday = base - timedelta(days=base.weekday())
    last_sunday = monday + timedelta(days=7 * weeks - 1)
    acts = [a for a in _ca_list_activities(monday.isoformat(), last_sunday.isoformat()) if _ca_is_running(a)]
    planned: dict[str, list[str]] = {}
    with FETCH_LOCK:
        api = _get_api()
        for y, m in _coach_months(monday, last_sunday):
            try:
                items = _coach_fetch_month(api, y, m)
            except Exception:
                continue
            for it in items:
                day = it.get("date")
                kind = str(it.get("itemType") or "").lower()
                if isinstance(day, str) and monday.isoformat() <= day <= last_sunday.isoformat() and kind != "activity" and (kind in _CA_PLANNED_KINDS or it.get("workoutId")):
                    planned.setdefault(day, []).append(str(it.get("title")))
    out_weeks: list[dict[str, Any]] = []
    for w in range(weeks):
        ws = monday + timedelta(days=7 * w)
        days = [(ws + timedelta(days=i)).isoformat() for i in range(7)]
        wacts = sorted((a for a in acts if _ca_day(a) in days), key=lambda a: str(a.get("startTimeLocal") or ""))
        sessions = []
        for a in wacts:
            garmin_hard = _ca_is_hard(a)
            hard = garmin_hard and not _ca_planned_easy(planned.get(_ca_day(a)))
            dist, dur, spd = _ca_num(a.get("distance")) or 0.0, _ca_num(a.get("duration")) or 0.0, _ca_num(a.get("averageSpeed"))
            sessions.append({
                "date": _ca_day(a), "name": a.get("activityName"), "km": round(dist / 1000, 2), "min": round(dur / 60, 1),
                "pace": _coach_pace(spd), "avg_hr": _ca_num(a.get("averageHR")),
                "te_aerobic": round(_ca_num(a.get("aerobicTrainingEffect")) or 0, 1), "te_anaerobic": round(_ca_num(a.get("anaerobicTrainingEffect")) or 0, 1),
                "load": round(_ca_num(a.get("activityTrainingLoad")) or 0, 1), "label": a.get("trainingEffectLabel"), "hard": hard,
            })
            if garmin_hard and not hard:
                sessions[-1]["garmin_says_hard"] = True
        run_days = sorted({s["date"] for s in sessions})
        hard_days = sorted({s["date"] for s in sessions if s["hard"]})
        gaps = [(date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(hard_days, hard_days[1:])]
        by_day = {d: [s["name"] for s in sessions if s["date"] == d] for d in run_days}
        plan_vs = [{"date": d, "planned": planned[d], "executed": by_day.get(d, []), "done": bool(by_day.get(d))} for d in days if d in planned]
        out_weeks.append({
            "week_start": ws.isoformat(), "week_end": days[-1],
            "km": round(sum(s["km"] for s in sessions), 1), "minutes": round(sum(s["min"] for s in sessions), 1),
            "load": round(sum(s["load"] for s in sessions), 1), "sessions": len(sessions),
            "hard_sessions": len(hard_days), "hard_dates": hard_days, "min_days_between_hard": min(gaps) if gaps else None,
            "rest_days": [d for d in days if d not in run_days],
            "planned_vs_executed": plan_vs, "unplanned_executed": [d for d in run_days if d not in planned],
            "per_session": sessions,
        })
    return {"criterio_dura": "lo planificado como rodaje nunca es dura; si no, etiqueta TEMPO/UMBRAL/VO2MAX/anaeróbica, o TE aeróbico >= 4,0, o anaeróbico >= 2,0", "weeks": out_weeks}


def _ca_drift(recs: list[tuple[float, int, float | None]], skip_pct: float) -> dict[str, Any]:
    moving = [(t, hr, sp) for t, hr, sp in recs if sp is not None and sp >= 0.5]
    if len(moving) < 120:
        raise RuntimeError("Muy pocos records con velocidad y FC para medir la deriva (mínimo 120 s en movimiento).")
    moving = moving[int(len(moving) * skip_pct / 100):]
    mid = len(moving) // 2
    halves = (moving[:mid], moving[mid:])
    stats = []
    for h in halves:
        hr = sum(x[1] for x in h) / len(h)
        sp = sum(x[2] for x in h) / len(h)  # type: ignore[misc]
        stats.append((hr, sp, sp / hr))
    (hr1, sp1, ef1), (hr2, sp2, ef2) = stats
    drift = (ef1 - ef2) / ef1 * 100
    return {
        "first_half": {"avg_hr": round(hr1, 1), "pace": _coach_pace(sp1), "ef_m_per_min_per_bpm": round(ef1 * 60, 3)},
        "second_half": {"avg_hr": round(hr2, 1), "pace": _coach_pace(sp2), "ef_m_per_min_per_bpm": round(ef2 * 60, 3)},
        "hr_change_bpm": round(hr2 - hr1, 1), "pace_change_s_per_km": round(1000 / sp2 - 1000 / sp1, 1),
        "drift_pct": round(drift, 1),
        "banda": "estable (< 5 %)" if drift < 5 else ("moderada (5-10 %)" if drift <= 10 else "alta (> 10 %)"),
    }


@mcp.tool
def get_cardiac_drift(activity_id: str, skip_warmup_pct: float = 10.0) -> dict:
    """Deriva cardiaca (desacople ritmo/FC) de una sesión: compara la 1.ª y la 2.ª mitad del tiempo en movimiento
    (descartando el primer skip_warmup_pct %, por defecto 10, por el calentamiento) con FC media, ritmo y eficiencia
    (m/min por ppm). drift_pct = caída porcentual de la eficiencia entre mitades; < 5 % estable, 5-10 % moderada,
    > 10 % alta. Solo tiene sentido en sesiones continuas a ritmo estable (rodajes, tirada larga): en series o
    cuestas la 'deriva' mide el diseño de la sesión, no la fatiga. Calculado desde el FIT; devuelve solo cifras.
    """
    if not 0 <= skip_warmup_pct <= 40:
        raise ValueError("skip_warmup_pct entre 0 y 40.")
    aid = _ported_parse_activity_id(activity_id)
    res = _ca_drift(_ca_records(aid), float(skip_warmup_pct))
    res["activity_id"] = str(aid)
    res["skip_warmup_pct"] = skip_warmup_pct
    return res


def _ca_slope_pct_per_30d(points: list[tuple[float, float]]) -> float | None:
    """Pendiente de la regresión lineal de y sobre días, en % del valor medio de y por 30 días."""
    n = len(points)
    if n < 3:
        return None
    mx, my = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    den = sum((p[0] - mx) ** 2 for p in points)
    if den == 0 or my == 0:
        return None
    return round(sum((p[0] - mx) * (p[1] - my) for p in points) / den * 30 / my * 100, 2)


@mcp.tool
def get_comparable_runs(
    start_date: str,
    end_date: str,
    min_km: float = 8.0,
    max_km: float = 14.0,
    max_avg_hr: int = None,
    name_contains: str = None,
) -> dict:
    """Evolución de ritmo y FC en carreras comparables (misma franja de distancia) entre dos fechas (YYYY-MM-DD, máx. 400 días).
    Filtra running entre min_km y max_km, opcionalmente con FC media <= max_avg_hr (para quedarte con los rodajes suaves)
    y/o nombre que contenga name_contains. Por sesión: fecha, km, ritmo, FC media y eficiencia (m/min por ppm); y un
    resumen: primer vs último tercio y la pendiente de la eficiencia (% por 30 días; positiva = más rápido para la misma FC).
    Usa solo los resúmenes de Garmin (sin FIT): es barata aunque el rango sea largo.
    """
    start, end = _coach_parse_range(start_date, end_date, 400)
    if not 0 < min_km <= max_km:
        raise ValueError("Se requiere 0 < min_km <= max_km.")
    needle = (name_contains or "").strip().lower()
    rows: list[dict[str, Any]] = []
    for a in _ca_list_activities(start.isoformat(), end.isoformat()):
        if not _ca_is_running(a):
            continue
        dist, spd, hr = _ca_num(a.get("distance")), _ca_num(a.get("averageSpeed")), _ca_num(a.get("averageHR"))
        if dist is None or spd is None or hr is None or spd <= 0 or hr <= 0:
            continue
        km = dist / 1000
        if not min_km <= km <= max_km or (max_avg_hr is not None and hr > max_avg_hr):
            continue
        if needle and needle not in str(a.get("activityName") or "").lower():
            continue
        rows.append({"date": _ca_day(a), "activity_id": a.get("activityId"), "name": a.get("activityName"), "km": round(km, 2),
                     "pace": _coach_pace(spd), "avg_hr": round(hr), "_spd": spd, "_hr": hr, "ef": round(spd * 60 / hr, 3)})
    if not rows:
        raise RuntimeError("Ninguna carrera cumple los filtros en ese rango.")
    rows.sort(key=lambda r: r["date"])
    d0 = date.fromisoformat(rows[0]["date"])
    points = [((date.fromisoformat(r["date"]) - d0).days, r["_spd"] * 60 / r["_hr"]) for r in rows]
    third = max(1, len(rows) // 3)

    def summary(sel: list[dict[str, Any]]) -> dict[str, Any]:
        sp, hr = sum(r["_spd"] for r in sel) / len(sel), sum(r["_hr"] for r in sel) / len(sel)
        return {"from": sel[0]["date"], "to": sel[-1]["date"], "n": len(sel), "pace": _coach_pace(sp), "avg_hr": round(hr, 1), "ef": round(sp * 60 / hr, 3)}

    first, last = summary(rows[:third]), summary(rows[-third:])
    shown = rows[-60:]
    for r in shown:
        r.pop("_spd", None)
        r.pop("_hr", None)
    return {
        "filtros": {"km": [min_km, max_km], "max_avg_hr": max_avg_hr, "name_contains": name_contains},
        "n": len(rows), "first_third": first, "last_third": last,
        "ef_change_pct": round((last["ef"] / first["ef"] - 1) * 100, 1) if first["ef"] else None,
        "ef_slope_pct_per_30d": _ca_slope_pct_per_30d(points),
        "runs": shown, "truncated": len(rows) > len(shown),
    }


# --- FC de recuperación (2 min) compacta: una llamada ligera por actividad, sin vueltas ni FIT ---
_RECOVERY_HR_NOTE = (
    "recovery_hr es null cuando Garmin no midió los 2 min posteriores "
    "(p. ej. no te quedaste quieto con el reloj puesto). "
    "hr_at_2min = last_lap_avg_hr - recovery_hr, solo si la última vuelta dura <= 30 s "
    "(end_hr_reliable); si es más larga, la FC final no es fiable y hr_at_2min es null."
)
# Última vuelta más larga que esto: su FC media mezcla trote/parada y no representa la FC al terminar.
_END_HR_MAX_LAP_S = 30.0


def _last_lap_hr(api: Garmin, activity_id: str) -> tuple[float | None, float | None]:
    """FC media y duración (s) de la última vuelta. Aproxima la FC al terminar:
    cuanto más corta sea la última vuelta, mejor aproximación."""
    splits, _ = _call_with_retries(api, "get_activity_splits", activity_id, retries=1)
    laps = splits.get("lapDTOs") if isinstance(splits, dict) else None
    for lap in reversed(laps or []):
        hr = lap.get("averageHR") if isinstance(lap, dict) else None
        if isinstance(hr, (int, float)):
            dur = lap.get("duration")
            return float(hr), round(float(dur), 1) if isinstance(dur, (int, float)) else None
    return None, None


def _recovery_hr_row(api: Garmin, activity_id: str, include_end_hr: bool) -> dict:
    activity, err = _call_with_retries(api, "get_activity", activity_id, retries=1)
    if not isinstance(activity, dict):
        return {"activity_id": activity_id, "error": err or "No pude leer la actividad"}
    summary = activity.get("summaryDTO") or {}
    distance_m = summary.get("distance")
    start = summary.get("startTimeLocal") or activity.get("startTimeLocal") or ""
    row = {
        "activity_id": activity_id,
        "date": str(start)[:10] or None,
        "name": activity.get("activityName"),
        "distance_km": round(float(distance_m) / 1000, 2) if distance_m is not None else None,
        "avg_hr": summary.get("averageHR"),
        "max_hr": summary.get("maxHR"),
        "recovery_hr": summary.get("recoveryHeartRate"),
    }
    if include_end_hr:
        hr, dur = _last_lap_hr(api, activity_id)
        row["last_lap_avg_hr"], row["last_lap_s"] = hr, dur
        reliable = dur is not None and dur <= _END_HR_MAX_LAP_S
        row["end_hr_reliable"] = reliable
        rec = row["recovery_hr"]
        row["hr_at_2min"] = (
            round(hr - rec) if reliable and hr is not None and isinstance(rec, (int, float)) else None
        )
    return row


@mcp.tool
def get_recovery_hr(activity_ids: list[str], include_end_hr: bool = True) -> dict:
    """FC de recuperación (caída de ppm a los 2 min de terminar) de hasta 10 actividades, sin cargar
    el resto de datos (alternativa ligera a get_activity_full).
    Devuelve por actividad: fecha, nombre, km, FC media/máx y recovery_hr (null si Garmin no la midió).
    include_end_hr añade last_lap_avg_hr y last_lap_s (FC media y duración de la última vuelta): sirve de
    aproximación a la FC al terminar. Añade también end_hr_reliable (última vuelta <= 30 s) y hr_at_2min
    (FC absoluta a los 2 min = FC final - recovery_hr; null si no es fiable o no hay recovery_hr)."""
    ids = [str(a).strip() for a in (activity_ids or []) if str(a).strip()]
    if not 1 <= len(ids) <= 10:
        raise ValueError("Indica entre 1 y 10 activity_ids.")
    with FETCH_LOCK:
        api = _get_api()
        rows = [_recovery_hr_row(api, aid, include_end_hr) for aid in ids]
    return {"count": len(rows), "activities": rows, "note": _RECOVERY_HR_NOTE}


@mcp.tool
def get_recovery_hr_trend(
    start_date: str,
    end_date: str = None,
    activity_type: str = "running",
    include_end_hr: bool = False,
    max_activities: int = 30,
) -> dict:
    """Tendencia de FC de recuperación (2 min) entre dos fechas (YYYY-MM-DD), de más antigua a más reciente.
    activity_type: running por defecto; vacío para todos los tipos. Máx. 60 actividades (las más recientes).
    include_end_hr añade la FC de la última vuelta, end_hr_reliable y hr_at_2min (una llamada más por actividad).
    Un dato suelto no dice nada: compara sesiones del mismo tipo y con FC final parecida."""
    if not 1 <= max_activities <= 60:
        raise ValueError("max_activities entre 1 y 60.")
    start = _parse_date(start_date)
    end = _parse_date(end_date) if end_date else _today_local().isoformat()
    if start > end:
        start, end = end, start
    with FETCH_LOCK:
        api = _get_api()
        if activity_type:
            acts, err = _optional_call_first(api, ("get_activities_by_date",), start, end, activity_type)
        else:
            acts, err = _optional_call_first(api, ("get_activities_by_date",), start, end)
        if acts is None:
            raise RuntimeError(err or f"No pude leer actividades entre {start} y {end}")
        acts = sorted(
            (a for a in acts if isinstance(a, dict) and a.get("activityId") is not None),
            key=lambda a: a.get("startTimeLocal") or "",
        )
        truncated = len(acts) > max_activities
        acts = acts[-max_activities:]
        rows = [_recovery_hr_row(api, str(a["activityId"]), include_end_hr) for a in acts]
    values = [r["recovery_hr"] for r in rows if isinstance(r.get("recovery_hr"), (int, float))]
    return {
        "start_date": start,
        "end_date": end,
        "activity_type_filter": activity_type or None,
        "count": len(rows),
        "with_recovery_hr": len(values),
        "mean_recovery_hr": round(sum(values) / len(values), 1) if values else None,
        "truncated": truncated,
        "activities": rows,
        "note": _RECOVERY_HR_NOTE,
    }
# === COMPACT ANALYSIS TOOLS END ===

# === STRYD TOOLS START ===
# Datos de Stryd (potencia, Form Power, LSS, Air Power, ILR, Ground Time, oscilación vertical) que el data field de Stryd
# guarda como developer fields en el FIT. La lógica vive en stryd.py (pura, con tests); aquí solo se descarga y se expone.
# Si una actividad no lleva Stryd, las herramientas lo dicen (has_stryd=false) y no devuelven ceros.
import sys as _sys

_STRYD_DIR = str(Path(__file__).resolve().parent)
if _STRYD_DIR not in _sys.path:
    _sys.path.insert(0, _STRYD_DIR)
import stryd as _stryd  # noqa: E402

_STRYD_CACHE_DIR = RAILWAY_VOLUME_ROOT / "stryd_cache"
_STRYD_MEM: dict[int, dict[str, Any]] = {}
_STRYD_MEM_MAX = 16
_STRYD_PARSE_LOCK = threading.Lock()


def _stryd_cp(cp_w: float | None) -> float | None:
    """CP en vatios que fija Pablo: parámetro de la llamada o variable de entorno STRYD_CP_W. Nunca el del FIT."""
    if cp_w is not None:
        if cp_w <= 0:
            raise ValueError("cp_w debe ser > 0.")
        return float(cp_w)
    try:
        v = float(os.getenv("STRYD_CP_W", "").strip())
    except ValueError:
        return None
    return v if v > 0 else None


def _stryd_parsed(activity_id: int, require_workout: bool = False) -> dict[str, Any]:
    """FIT parseado de una actividad. Las actividades no cambian: caché en memoria y en disco (/data/stryd_cache)."""
    with _STRYD_PARSE_LOCK:
        cached = _STRYD_MEM.get(activity_id) or _stryd.cache_load(_STRYD_CACHE_DIR, activity_id)
        if cached is None or (require_workout and "workout_steps" not in cached):
            with FETCH_LOCK:
                api = _get_api()
                raw = api.download_activity(int(activity_id), dl_fmt=Garmin.ActivityDownloadFormat.ORIGINAL)
            if not raw:
                raise RuntimeError(f"Garmin no devolvió FIT para la actividad {activity_id}.")
            cached = _stryd.parse_fit_bytes(_coach_fit_bytes(bytes(raw)))
            _stryd.cache_store(_STRYD_CACHE_DIR, activity_id, cached)
        if activity_id not in _STRYD_MEM and len(_STRYD_MEM) >= _STRYD_MEM_MAX:
            _STRYD_MEM.pop(next(iter(_STRYD_MEM)))
        _STRYD_MEM[activity_id] = cached
        return cached


def _stryd_runs(start_date: str, end_date: str | None) -> tuple[list[dict[str, Any]], int]:
    start, end = _coach_parse_range(start_date, end_date or _today_local().isoformat())
    acts = [a for a in _ca_list_activities(start.isoformat(), end.isoformat()) if _ca_is_running(a)]
    acts.sort(key=lambda a: str(a.get("startTimeLocal") or ""))
    if not acts:
        raise RuntimeError(f"Sin carreras entre {start_date} y {end_date}.")
    skipped = max(0, len(acts) - _CA_MAX_ACTIVITIES)
    return acts[-_CA_MAX_ACTIVITIES:], skipped


@mcp.tool
def get_stryd_summary(activity_id: str, cp_w: float | None = None) -> dict:
    """Resumen de Stryd de UNA actividad, calculado desde el FIT (medias solo en movimiento, como la app de Stryd; los segundos
    parados no cuentan): potencia media/normalizada/máxima, W/kg, Form Power
    (W y % de la potencia), Leg Spring Stiffness, Air Power, Impact Loading Rate, Ground Time y oscilación vertical
    (siempre de Stryd; si Stryd no los trae, del reloj, y se indica la fuente), longitud de paso y ratio vertical (oscilación
    de Stryd entre longitud de paso; cadencia de Stryd con el reloj de respaldo), pot/FC y desacople potencia/FC
    (2ª mitad frente a 1ª; negativo = pierdes eficiencia). Con CP (cp_w o variable STRYD_CP_W) añade % de CP y factor de
    intensidad. Si la actividad no lleva Stryd devuelve has_stryd=false con aviso. El CP que guarda el FIT sale aparte
    (cp_fit_w) y NO es fiable sin membresía de Stryd.
    """
    p = _stryd_parsed(int(activity_id))
    out = _stryd.summary(p, _stryd_cp(cp_w))
    out["activity_id"] = str(activity_id)
    return out


@mcp.tool
def get_stryd_laps(activity_id: str, cp_w: float | None = None) -> dict:
    """Stryd por vuelta de UNA actividad (medias solo en movimiento): potencia de la vuelta (la que guarda Stryd y la recalculada desde los records),
    ritmo, FC, pot/FC, Form Power, LSS, Air Power, ILR, Ground Time, oscilación vertical, longitud de paso y ratio vertical
    (Stryd, con el reloj como respaldo y la fuente indicada). Pensada para comparar planificado vs. ejecutado en series y tiradas.
    Con CP (cp_w o variable STRYD_CP_W) añade el % de CP de cada vuelta (pct_cp_media). Usa el CP actual: para una actividad
    antigua, pasa en cp_w el que tenías entonces. Si la actividad no lleva Stryd devuelve has_stryd=false con aviso."""
    p = _stryd_parsed(int(activity_id))
    out = _stryd.laps(p, _stryd_cp(cp_w))
    out["activity_id"] = str(activity_id)
    return out


@mcp.tool
def get_stryd_trends(
    start_date: str,
    end_date: str | None = None,
    ritmo_min_s_km: float | None = None,
    ritmo_max_s_km: float | None = None,
    min_segundos: int = 300,
) -> dict:
    """Serie por carrera (ordenada por fecha) de potencia media, FC, pot/FC, Form Power, LSS, Air Power, ILR, Ground Time y
    oscilación vertical. Para ver adaptación real compara a ritmo igual: ritmo_min_s_km y ritmo_max_s_km (s/km, p. ej.
    330 y 350 para 5:30-5:50) restringen cada carrera a los records dentro de esa banda; las carreras con menos de
    min_segundos (300 por defecto) dentro de la banda se omiten. Las carreras sin Stryd salen en sin_stryd, sin valores.
    Máximo 60 carreras (las más recientes). Las descargas se cachean: la primera llamada sobre un rango largo tarda."""
    if ritmo_min_s_km is not None and ritmo_max_s_km is not None and ritmo_min_s_km >= ritmo_max_s_km:
        raise ValueError("ritmo_min_s_km (más rápido) debe ser menor que ritmo_max_s_km (más lento).")
    acts, skipped = _stryd_runs(start_date, end_date)
    rows: list[dict[str, Any]] = []
    sin_stryd: list[dict[str, Any]] = []
    fuera_de_banda: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for a in acts:
        aid = a.get("activityId")
        try:
            p = _stryd_parsed(int(aid))
        except Exception as exc:
            errors.append({"activity_id": aid, "date": _ca_day(a), "error": str(exc)})
            continue
        info = {"activity_id": aid, "date": _ca_day(a), "name": a.get("activityName")}
        if not p["has_stryd"]:
            sin_stryd.append(info)
            continue
        row = _stryd.trend_row(p, ritmo_min_s_km, ritmo_max_s_km, float(min_segundos))
        if row is None:
            fuera_de_banda.append(info)
            continue
        dist = _ca_num(a.get("distance"))
        rows.append({**info, "km": round(dist / 1000, 2) if dist else None, **row})
    out: dict[str, Any] = {
        "start_date": start_date, "end_date": end_date or _today_local().isoformat(),
        "banda_ritmo_s_km": [ritmo_min_s_km, ritmo_max_s_km] if (ritmo_min_s_km or ritmo_max_s_km) else None,
        "carreras_con_stryd": len(rows), "carreras": rows,
    }
    if sin_stryd:
        out["sin_stryd"] = sin_stryd
    if fuera_de_banda:
        out["sin_tiempo_suficiente_en_la_banda"] = fuera_de_banda
    if errors:
        out["errors"] = errors
    if skipped:
        out["omitidas_por_limite"] = skipped
    if not rows and not errors:
        out["aviso"] = _stryd.NO_STRYD if sin_stryd and not fuera_de_banda else "Ninguna carrera con Stryd cumple el filtro."
    return out


@mcp.tool
def get_power_curve(start_date: str, end_date: str | None = None, cp_w: float | None = None) -> dict:
    """Curva de potencia (mejor potencia media sostenida) de tus carreras con Stryd en el rango, a 5 s, 10 s, 30 s, 1, 3, 5,
    10, 20, 30 y 60 min, con la actividad donde se logró cada marca. Incluye cp_estimado (CP y W' por regresión
    trabajo-tiempo con las marcas de 3-20 min): solo es fiable si hubo esfuerzos máximos a esas duraciones; si el ajuste no
    es plausible devuelve cp_w=null con el motivo. No sustituye al CP que fijas tú (cp_w o STRYD_CP_W), que solo se usa para
    dar el % de CP de cada marca. Las carreras sin Stryd se ignoran (sin_stryd). Máximo 60 carreras (las más recientes)."""
    cp = _stryd_cp(cp_w)
    acts, skipped = _stryd_runs(start_date, end_date)
    best: dict[int, tuple[float, dict[str, Any]]] = {}
    sin_stryd: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    used = 0
    for a in acts:
        aid = a.get("activityId")
        try:
            p = _stryd_parsed(int(aid))
        except Exception as exc:
            errors.append({"activity_id": aid, "date": _ca_day(a), "error": str(exc)})
            continue
        info = {"activity_id": aid, "date": _ca_day(a), "name": a.get("activityName")}
        if not p["has_stryd"]:
            sin_stryd.append(info)
            continue
        used += 1
        for d, v in _stryd.power_curve(p).items():
            if d not in best or v > best[d][0]:
                best[d] = (v, info)
    if not best:
        raise RuntimeError("Ninguna carrera del rango trae potencia de Stryd." + (f" Errores: {errors}" if errors else ""))
    marks = []
    for d in sorted(best):
        v, info = best[d]
        row = {"duracion_s": d, "potencia_w": round(v, 1), **info}
        if cp:
            row["pct_cp"] = round(100.0 * v / cp, 1)
        marks.append(row)
    out: dict[str, Any] = {
        "start_date": start_date, "end_date": end_date or _today_local().isoformat(),
        "carreras_con_stryd": used, "marcas": marks,
        "cp_estimado": _stryd.estimate_cp({d: v for d, (v, _) in best.items()}),
        "cp_fijado_w": cp,
    }
    if sin_stryd:
        out["sin_stryd"] = sin_stryd
    if errors:
        out["errors"] = errors
    if skipped:
        out["omitidas_por_limite"] = skipped
    return out
# === STRYD TOOLS END ===


# === PORTED TOOLS (Taxuspt/garmin_mcp) START ===
# Herramientas portadas desde github.com/Taxuspt/garmin_mcp (MIT) y adaptadas al estilo de este servidor:
# @mcp.tool síncrono, _get_api() bajo FETCH_LOCK y errores como RuntimeError.
# Las que ESCRIBEN en la cuenta de Garmin (set_*, schedule_workouts, unschedule_workouts, delete_workouts)
# se pueden desactivar sin tocar código con GARMIN_DISABLE_PORTED_WRITES=1 (se registran pero devuelven error).

_PORTED_WRITES_DISABLED = os.environ.get("GARMIN_DISABLE_PORTED_WRITES", "").strip().lower() in {"1", "true", "yes", "si", "sí"}
_HEART_RATE_ZONES_URL = "/biometric-service/heartRateZones"


def _ported_check_writes() -> None:
    if _PORTED_WRITES_DISABLED:
        raise RuntimeError("Las herramientas de escritura portadas están desactivadas (GARMIN_DISABLE_PORTED_WRITES=1).")


def _ported_parse_activity_id(activity_id: Any) -> int:
    try:
        return int(str(activity_id).strip())
    except (TypeError, ValueError):
        raise ValueError(f"activity_id no válido: {activity_id!r}")


def _ported_put_activity(api: Garmin, activity_id: int, payload: dict[str, Any]) -> Any:
    """PUT parcial sobre el ActivityDTO (solo los campos que se quieren cambiar)."""
    url = f"{api.garmin_connect_activity}/{activity_id}"
    return _garmin_transport_call(api, "put", url, json={"activityId": activity_id, **payload})


def _ported_date_range(start_date: str, end_date: str, max_days: int) -> tuple[date, date, int]:
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    days = (end - start).days + 1
    if days < 1:
        raise ValueError("end_date debe ser igual o posterior a start_date.")
    if days > max_days:
        raise ValueError(f"Rango demasiado grande ({days} días). Máximo {max_days}.")
    return start, end, days


@mcp.tool
def set_perceived_effort(activity_id: str, rpe: float) -> dict:
    """Escribe el esfuerzo percibido (RPE, escala 0-10) de una actividad en Garmin Connect.
    0 borra la valoración. Garmin lo guarda multiplicado por 10 (RPE 7 -> 70); la conversión es automática.
    ESCRIBE en tu cuenta de Garmin.
    """
    _ported_check_writes()
    aid = _ported_parse_activity_id(activity_id)
    rpe = float(rpe)
    if not 0 <= rpe <= 10:
        raise ValueError("rpe debe estar entre 0 y 10.")
    with FETCH_LOCK:
        api = _get_api()
        _ported_put_activity(api, aid, {"summaryDTO": {"directWorkoutRpe": int(round(rpe * 10))}})
    return {"ok": True, "activity_id": aid, "rpe": rpe}


@mcp.tool
def set_activity_feel(activity_id: str, feel: int) -> dict:
    """Escribe cómo te has sentido en una actividad ('¿Cómo te has sentido?').
    feel: 0 = muy cansado/mal, 25 = cansado, 50 = normal, 75 = bien, 100 = fuerte.
    ESCRIBE en tu cuenta de Garmin.
    """
    _ported_check_writes()
    aid = _ported_parse_activity_id(activity_id)
    feel = int(feel)
    if feel not in (0, 25, 50, 75, 100):
        raise ValueError("feel debe ser uno de 0, 25, 50, 75, 100.")
    with FETCH_LOCK:
        api = _get_api()
        _ported_put_activity(api, aid, {"summaryDTO": {"directWorkoutFeel": feel}})
    return {"ok": True, "activity_id": aid, "feel": feel}


@mcp.tool
def set_activity_name(activity_id: str, activity_name: str) -> dict:
    """Cambia el nombre de una actividad en Garmin Connect. ESCRIBE en tu cuenta de Garmin."""
    _ported_check_writes()
    aid = _ported_parse_activity_id(activity_id)
    name = (activity_name or "").strip()
    if not name:
        raise ValueError("El nombre de la actividad no puede estar vacío.")
    with FETCH_LOCK:
        api = _get_api()
        _ported_put_activity(api, aid, {"activityName": name})
    return {"ok": True, "activity_id": aid, "activity_name": name}


@mcp.tool
def set_activity_description(activity_id: str, description: str) -> dict:
    """Escribe las notas (descripción) de una actividad en Garmin Connect: sensaciones, molestias, condiciones.
    Cadena vacía borra las notas existentes. ESCRIBE en tu cuenta de Garmin.
    """
    _ported_check_writes()
    aid = _ported_parse_activity_id(activity_id)
    with FETCH_LOCK:
        api = _get_api()
        _ported_put_activity(api, aid, {"description": description or ""})
    return {"ok": True, "activity_id": aid, "description": description or ""}


@mcp.tool
def get_heart_rate_zones(sport: str = None) -> dict:
    """Zonas de frecuencia cardiaca guardadas en Garmin Connect (FC máx, FC en reposo, FC de umbral y límites de zona).
    Garmin guarda un perfil DEFAULT y perfiles por deporte (RUNNING, CYCLING...). Sin 'sport' devuelve todos.
    Útil para comparar la configuración del reloj con el sistema de 3 zonas del análisis.
    """
    with FETCH_LOCK:
        api = _get_api()
        zones = api.connectapi(_HEART_RATE_ZONES_URL)
    if not isinstance(zones, list) or not zones:
        raise RuntimeError("Garmin no devolvió zonas de FC configuradas.")
    if sport is None:
        return {"profiles": zones}
    key = str(sport).strip().upper()
    if key == "GENERIC":
        key = "DEFAULT"
    chosen = next((z for z in zones if isinstance(z, dict) and str(z.get("sport", "")).upper() == key), None)
    if chosen is None:
        raise RuntimeError(f"No hay zonas de FC configuradas para el deporte {key}.")
    return {"profile": chosen}


@mcp.tool
def get_weekly_intensity_minutes(end_date: str = None, weeks: int = 4) -> dict:
    """Minutos de intensidad semanales (moderados y vigorosos) y objetivo semanal de Garmin.
    end_date: YYYY-MM-DD (por defecto hoy). weeks: número de semanas hacia atrás (1-52, por defecto 4).
    'total_minutes' cuenta los vigorosos doble, igual que Garmin.
    """
    weeks = max(1, min(int(weeks), 52))
    end = _parse_date(end_date)
    start = (date.fromisoformat(end) - timedelta(days=weeks * 7 - 1)).isoformat()
    with FETCH_LOCK:
        api = _get_api()
        data = api.get_weekly_intensity_minutes(start, end)
    if not data:
        raise RuntimeError(f"Sin minutos de intensidad semanales entre {start} y {end}.")
    rows = []
    for w in data:
        mod = w.get("moderateValue")
        vig = w.get("vigorousValue")
        rows.append({
            "week_start": w.get("calendarDate"),
            "weekly_goal": w.get("weeklyGoal"),
            "moderate_minutes": mod,
            "vigorous_minutes": vig,
            "total_minutes": (mod or 0) + 2 * (vig or 0) if (mod is not None or vig is not None) else None,
        })
    return {"start_date": start, "end_date": end, "weeks": rows}


@mcp.tool
def get_running_tolerance_trend(start_date: str, end_date: str, aggregation: str = "weekly") -> dict:
    """Tolerancia de carrera de Garmin: capacidad de carga actual (tolerance_km), carga aguda ajustada por
    intensidad (acute_load_km), distancia real (distance_km) y load_ratio (carga/distancia: cuánto encarece
    cada km la intensidad). Se mueve despacio: importa la trayectoria, no el día suelto.
    aggregation: 'weekly' (por defecto, máx 366 días) o 'daily' (máx 90 días). Complementa, no sustituye, al ACWR de n8n.
    """
    if aggregation not in ("daily", "weekly"):
        raise ValueError("aggregation debe ser 'daily' o 'weekly'.")
    _ported_date_range(start_date, end_date, 90 if aggregation == "daily" else 366)
    with FETCH_LOCK:
        api = _get_api()
        data = api.get_running_tolerance(start_date, end_date, aggregation=aggregation)
    if not data:
        raise RuntimeError("Tu dispositivo no ofrece esta métrica o no hay datos en el rango.")
    trend = []
    for e in data:
        if aggregation == "daily":
            tol, load, dist = e.get("acuteTolerance"), e.get("acuteImpactLoad"), e.get("acuteDistance")
        else:
            tol, load, dist = e.get("tolerance"), e.get("totalImpactLoad"), e.get("totalDistance")
        p: dict[str, Any] = {"date": e.get("calendarDate")}
        if tol is not None:
            p["tolerance_km"] = round(tol / 1000, 2)
        if load is not None:
            p["acute_load_km"] = round(load / 1000, 2)
        if dist is not None:
            p["distance_km"] = round(dist / 1000, 2)
        if load is not None and dist:
            p["load_ratio"] = round(load / dist, 2)
        if aggregation == "daily":
            if e.get("runningToleranceFeedBackPhrase"):
                p["feedback_phrase"] = e["runningToleranceFeedBackPhrase"]
        else:
            for src, dst in (("startOfWeek", "start_of_week"), ("endOfWeek", "end_of_week"), ("weekIndex", "week_index")):
                if e.get(src) is not None:
                    p[dst] = e[src]
        trend.append(p)
    trend.sort(key=lambda p: p.get("date") or "")
    tols = [p["tolerance_km"] for p in trend if "tolerance_km" in p]
    return {
        "start_date": start_date,
        "end_date": end_date,
        "aggregation": aggregation,
        "first_tolerance_km": tols[0] if tols else None,
        "latest_tolerance_km": tols[-1] if tols else None,
        "tolerance_change_km": round(tols[-1] - tols[0], 2) if len(tols) >= 2 else None,
        "trend": trend,
    }


@mcp.tool
def get_hrv_trend(start_date: str, end_date: str) -> dict:
    """Tendencia de VFC (variabilidad de la FC) por noche: media de la última noche, media semanal, pico de 5 min,
    estado y comentario de Garmin. Una noche suelta es ruido: mira desplazamientos de la línea base.
    Máximo 30 días (1 petición a Garmin por día). Recomendado: 7-21 días.
    """
    start, end, days = _ported_date_range(start_date, end_date, 30)
    trend = []
    with FETCH_LOCK:
        api = _get_api()
        for i in range(days):
            d = (start + timedelta(days=i)).isoformat()
            try:
                data = api.get_hrv_data(d)
            except Exception:
                continue
            summary = (data or {}).get("hrvSummary") or {}
            row: dict[str, Any] = {"date": d}
            for src, dst in (
                ("lastNightAvg", "last_night_avg_ms"),
                ("weeklyAvg", "weekly_avg_ms"),
                ("lastNight5MinHigh", "last_night_5min_high_ms"),
            ):
                if summary.get(src) is not None:
                    row[dst] = round(summary[src], 1)
            if summary.get("status"):
                row["status"] = summary["status"]
            if summary.get("feedbackPhrase"):
                row["feedback"] = summary["feedbackPhrase"]
            if len(row) > 1:
                trend.append(row)
    if not trend:
        raise RuntimeError(f"Sin datos de VFC entre {start_date} y {end_date}.")
    vals = [r["last_night_avg_ms"] for r in trend if "last_night_avg_ms" in r]
    return {
        "start_date": start_date,
        "end_date": end_date,
        "days_with_data": len(trend),
        "period_avg_ms": round(sum(vals) / len(vals), 1) if vals else None,
        "trend": trend,
    }


@mcp.tool
def get_training_load_balance(target_date: str = None) -> dict:
    """Enfoque de carga de Garmin (Load Focus): reparto de la carga del último mes entre aeróbico bajo,
    aeróbico alto y anaeróbico, con el rango objetivo de cada banda y 'status' below/within/above.
    Incluye el comentario de Garmin (p. ej. AEROBIC_HIGH_SHORTAGE, BALANCED). Fecha YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data = api.get_training_status(parsed)
    lb = (data or {}).get("mostRecentTrainingLoadBalance") or {}
    dev_map = lb.get("metricsTrainingLoadBalanceDTOMap") or {}
    chosen: dict[str, Any] = {}
    for dev in dev_map.values():
        if not isinstance(dev, dict):
            continue
        if dev.get("primaryTrainingDevice"):
            chosen = dev
            break
        if not chosen:
            chosen = dev
    if not chosen:
        raise RuntimeError(f"Sin enfoque de carga para {parsed}.")

    def band(load_key: str) -> dict[str, Any] | None:
        load = chosen.get(load_key)
        tmin = chosen.get(f"{load_key}TargetMin")
        tmax = chosen.get(f"{load_key}TargetMax")
        if load is None and tmin is None and tmax is None:
            return None
        b: dict[str, Any] = {}
        if load is not None:
            b["load"] = round(load, 1)
        if tmin is not None:
            b["target_min"] = tmin
        if tmax is not None:
            b["target_max"] = tmax
        if load is not None and tmin is not None and tmax is not None:
            b["status"] = "below" if load < tmin else "above" if load > tmax else "within"
        return b

    out: dict[str, Any] = {"date": chosen.get("calendarDate", parsed)}
    if chosen.get("trainingBalanceFeedbackPhrase"):
        out["feedback"] = chosen["trainingBalanceFeedbackPhrase"]
    for name, key in (("aerobic_low", "monthlyLoadAerobicLow"), ("aerobic_high", "monthlyLoadAerobicHigh"), ("anaerobic", "monthlyLoadAnaerobic")):
        b = band(key)
        if b:
            out[name] = b
    return out


@mcp.tool
def get_activity_typed_splits(activity_id: str) -> dict:
    """Parciales tipados de una actividad (calentamiento, intervalo activo, descanso, enfriamiento...).
    Útil para analizar series sin mezclar los tramos de recuperación con los de trabajo.
    """
    aid = _ported_parse_activity_id(activity_id)
    with FETCH_LOCK:
        api = _get_api()
        data = api.get_activity_typed_splits(aid)
    if not data:
        raise RuntimeError(f"Sin parciales tipados para la actividad {aid}.")
    return {"activity_id": aid, "typed_splits": data}


@mcp.tool
def get_garmin_coach_workouts(calendar_date: str = None) -> dict:
    """Entrenos del plan activo de Garmin Coach / plan de entrenamiento alrededor de una fecha (semana del día dado):
    plan, fecha, deporte, duración, estado de completado, descansos, carreras y tipo/intención del entreno.
    Los planes adaptativos solo exponen la ventana que Garmin ha generado (normalmente la semana actual).
    Para ver el detalle de un entreno usa get_workout_detail con workout_uuid o workout_id.
    """
    parsed = _parse_date(calendar_date)
    query = {
        "query": (
            f'query{{trainingPlanScalar(calendarDate:"{parsed}", '
            f'lang:"en-US", firstDayOfWeek:"monday")}}'
        )
    }
    with FETCH_LOCK:
        api = _get_api()
        result = api.query_garmin_graphql(query)
    plan_data = ((result or {}).get("data") or {}).get("trainingPlanScalar") or {} if isinstance(result, dict) else {}
    plans = plan_data.get("trainingPlanWorkoutScheduleDTOS") or []
    if not isinstance(plans, list) or not plans:
        raise RuntimeError(f"No hay entrenos de plan Garmin Coach para {parsed}.")
    workouts: list[dict[str, Any]] = []
    plan_names: list[str] = []
    for plan in plans:
        if not isinstance(plan, dict):
            continue
        if plan.get("planName") and plan["planName"] not in plan_names:
            plan_names.append(plan["planName"])
        for w in plan.get("workoutScheduleSummaries") or []:
            if not isinstance(w, dict):
                continue
            done = bool(w.get("associatedActivityId"))
            item = {
                "date": w.get("scheduleDate"),
                "workout_id": w.get("workoutId"),
                "workout_uuid": w.get("workoutUuid"),
                "name": w.get("workoutName"),
                "sport": w.get("workoutType"),
                "completed": done,
                "training_plan": w.get("tpPlanName"),
                "workout_type": w.get("workoutPhrase"),
                "is_rest_day": True if w.get("isRestDay") else None,
                "is_race_day": True if w.get("race") else None,
                "estimated_duration_seconds": w.get("estimatedDurationInSecs") or None,
                "estimated_distance_meters": w.get("estimatedDistanceInMeters") or None,
                "activity_id": w.get("associatedActivityId") if done else None,
            }
            workouts.append({k: v for k, v in item.items() if v is not None})
    return {"date": parsed, "training_plans": plan_names or None, "count": len(workouts), "workouts": workouts}


@mcp.tool
def schedule_workouts(schedules: list[dict]) -> dict:
    """Planifica varios entrenos de la biblioteca de una vez (p. ej. la semana entera).
    schedules: lista de {"workout_id": ..., "calendar_date": "YYYY-MM-DD"}.
    Garmin NO es idempotente: planificar dos veces el mismo entreno el mismo día crea dos entradas.
    Antes de repetir una llamada revisa get_scheduled_workouts. Un fallo en un elemento no cancela los demás.
    ESCRIBE en tu calendario de Garmin.
    """
    _ported_check_writes()
    if not isinstance(schedules, list) or not schedules:
        raise ValueError("schedules debe ser una lista no vacía.")
    results = []
    with FETCH_LOCK:
        api = _get_api()
        for item in schedules:
            wid = (item or {}).get("workout_id")
            cdate = (item or {}).get("calendar_date")
            try:
                if wid is None or not cdate:
                    raise ValueError("faltan workout_id o calendar_date")
                parsed = date.fromisoformat(str(cdate)).isoformat()
                if hasattr(api, "schedule_workout"):
                    resp = api.schedule_workout(wid, parsed)
                else:
                    resp = _garmin_transport_call(api, "post", f"/workout-service/schedule/{wid}", json={"date": parsed})
                results.append({"ok": True, "workout_id": wid, "date": parsed, "response": resp})
            except Exception as exc:
                results.append({"ok": False, "workout_id": wid, "date": cdate, "error": str(exc)})
    return {"scheduled": sum(1 for r in results if r["ok"]), "failed": sum(1 for r in results if not r["ok"]), "results": results}


@mcp.tool
def unschedule_workouts(scheduled_workout_ids: list[int]) -> dict:
    """Quita varios entrenos del calendario de Garmin. Cada id es el de la ENTRADA del calendario
    (scheduledWorkoutId de get_scheduled_workouts), no el id del entreno. Las plantillas de la biblioteca no se tocan.
    ESCRIBE en tu calendario de Garmin.
    """
    _ported_check_writes()
    if not isinstance(scheduled_workout_ids, list) or not scheduled_workout_ids:
        raise ValueError("scheduled_workout_ids debe ser una lista no vacía.")
    results = []
    with FETCH_LOCK:
        api = _get_api()
        for sid in scheduled_workout_ids:
            try:
                api.unschedule_workout(sid)
                results.append({"ok": True, "scheduled_workout_id": sid})
            except Exception as exc:
                results.append({"ok": False, "scheduled_workout_id": sid, "error": str(exc)})
    return {"removed": sum(1 for r in results if r["ok"]), "failed": sum(1 for r in results if not r["ok"]), "results": results}


@mcp.tool
def delete_workouts(workout_ids: list[int]) -> dict:
    """Borra varios entrenos de la biblioteca de Garmin Connect de forma PERMANENTE (ids de get_workout_library).
    Los entrenos ya planificados en el calendario pueden quedar huérfanos: quítalos antes con unschedule_workouts.
    ESCRIBE en tu cuenta de Garmin.
    """
    _ported_check_writes()
    if not isinstance(workout_ids, list) or not workout_ids:
        raise ValueError("workout_ids debe ser una lista no vacía.")
    results = []
    with FETCH_LOCK:
        api = _get_api()
        for wid in workout_ids:
            try:
                api.delete_workout(wid)
                results.append({"ok": True, "workout_id": wid})
            except Exception as exc:
                results.append({"ok": False, "workout_id": wid, "error": str(exc)})
    return {"deleted": sum(1 for r in results if r["ok"]), "failed": sum(1 for r in results if not r["ok"]), "results": results}


# --- Segunda tanda portada de Taxuspt/garmin_mcp (MIT) ---
_CM_PER_MS_TO_MPS = 10  # Connect guarda la velocidad del umbral de lactato en cm/ms
_EVENT_DISTANCE_UNIT_TO_M = {"meter": 1.0, "kilometer": 1000.0, "yard": 0.9144, "mile": 1609.344}


def _ported2_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _ported2_hours(minutes: Any, phrase: Any = None) -> float | None:
    if phrase == "REACHED_ZERO":
        return 0.0
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or minutes < 0:
        return None
    return round(float(minutes) / 60.0, 1)


def _ported2_recovery_state(hours: float | None, phrase: Any = None) -> str:
    if phrase == "REACHED_ZERO" or hours == 0:
        return "recuperado"
    if hours is None:
        return "desconocido"
    if hours <= 6:
        return "casi_recuperado"
    if hours <= 24:
        return "recuperando"
    return "sin_recuperar"


def _ported2_snapshots(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [p for p in payload if isinstance(p, dict)]
    return [payload] if isinstance(payload, dict) and payload else []


def _ported2_recovery_from_readiness(payload: Any, source: str) -> dict[str, Any] | None:
    snaps = _ported2_snapshots(payload)
    if not snaps:
        return None
    latest = max(snaps, key=lambda s: str(s.get("timestampLocal") or s.get("timestamp") or ""))
    phrase = latest.get("recoveryTimeChangePhrase")
    hours = _ported2_hours(latest.get("recoveryTime"), phrase)
    if hours is None:
        return None
    score = latest.get("score") if latest.get("score") is not None else latest.get("readinessScore")
    out = {
        "remaining_hours": hours,
        "value_type": "snapshot",
        "as_of": latest.get("timestampLocal") or latest.get("timestamp"),
        "recovery_score": score,
        "state": _ported2_recovery_state(hours, phrase),
        "source": source,
        "date": latest.get("calendarDate"),
        "change_phrase": phrase,
        "level": latest.get("level") or latest.get("readinessLevel"),
    }
    return {k: v for k, v in out.items() if v is not None}


def _ported2_recovery_from_activities(api: Garmin, now: datetime, errors: list[dict[str, str]]) -> dict[str, Any] | None:
    """Estima el tiempo de recuperación restante descontando el recoveryTime de las últimas actividades."""
    try:
        items = api.get_activities(0, 20)
    except Exception as exc:
        errors.append({"source": "get_activities", "error": str(exc)})
        return None
    best: dict[str, Any] | None = None
    best_end: datetime | None = None
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        recovery = item.get("recoveryTime")
        begin = item.get("beginTimestamp")
        if isinstance(recovery, bool) or not isinstance(recovery, (int, float)):
            continue
        if isinstance(begin, bool) or not isinstance(begin, (int, float)) or begin <= 0:
            continue
        try:
            duration = float(item.get("duration") or item.get("elapsedDuration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
        end = datetime.fromtimestamp(begin / 1000.0, tz=now.tzinfo) + timedelta(seconds=duration)
        elapsed_min = max(0.0, (now - end).total_seconds() / 60.0)
        hours = round(max(0.0, float(recovery) - elapsed_min) / 60.0, 1)
        if best_end is None or end > best_end:
            best_end = end
            best = {
                "remaining_hours": hours,
                "state": _ported2_recovery_state(hours),
                "source": "recent_activity",
                "value_type": "estimate",
                "as_of": now.isoformat(),
                "activity_id": item.get("activityId"),
                "activity_name": item.get("activityName"),
            }
    return best


@mcp.tool
def get_morning_training_readiness(target_date: str = None) -> dict:
    """Predisposición para entrenar de la mañana (la medida justo al despertar, la del informe matinal de Garmin).
    Formato fecha: YYYY-MM-DD (por defecto hoy). Solo existe en relojes con Predisposición para entrenar:
    el Forerunner 255 no la publica.
    """
    parsed = _parse_date(target_date)
    with FETCH_LOCK:
        api = _get_api()
        data, err = _optional_call_first(api, ("get_morning_training_readiness",), parsed)
    if not data:
        raise RuntimeError(err or f"Sin Predisposición para entrenar matinal el {parsed} (el reloj puede no publicarla).")
    return {"date": parsed, "morning_training_readiness": data}


@mcp.tool
def get_recovery_time_remaining(target_date: str = None) -> dict:
    """Horas de recuperación que le quedan al reloj en un día (el contador Firstbeat del reloj).
    Usa Predisposición para entrenar y, si no hay (p. ej. Forerunner 255), estima el contador para HOY
    descontando el tiempo de recuperación de las últimas actividades (value_type='estimate').
    Formato fecha: YYYY-MM-DD (por defecto hoy).
    """
    parsed = _parse_date(target_date)
    errors: list[dict[str, str]] = []
    with FETCH_LOCK:
        api = _get_api()
        for source, method in (("training_readiness", "get_training_readiness"), ("morning_training_readiness", "get_morning_training_readiness")):
            fn = getattr(api, method, None)
            if not callable(fn):
                continue
            try:
                out = _ported2_recovery_from_readiness(fn(parsed), source)
            except Exception as exc:
                errors.append({"source": method, "error": str(exc)})
                continue
            if out:
                out.setdefault("date", parsed)
                if errors:
                    out["source_errors"] = errors
                return out
        now = _now_local()
        if parsed == now.date().isoformat():
            out = _ported2_recovery_from_activities(api, now, errors)
            if out:
                out.setdefault("date", parsed)
                if errors:
                    out["source_errors"] = errors
                return out
    if errors:
        raise RuntimeError("; ".join(f"{e['source']}: {e['error']}" for e in errors))
    return {
        "date": parsed,
        "remaining_hours": None,
        "state": "no_disponible",
        "message": (
            "Garmin no publicó ningún dato de recuperación para este día; la estimación por actividades solo existe para hoy."
            if parsed != _now_local().date().isoformat() else
            "Sin Predisposición para entrenar y las actividades recientes no traen recoveryTime (el Forerunner 255 muestra la "
            "recuperación en el reloj pero no la publica en Connect), así que no hay forma de estimarla."
        ),
    }


def _ported2_event_distance_m(item: dict[str, Any]) -> float | None:
    target = _ported2_dict(item.get("completionTarget"))
    scale = _EVENT_DISTANCE_UNIT_TO_M.get(target.get("unit"))
    value = target.get("value")
    if target.get("unitType") != "distance" or scale is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) * scale


def _ported2_event_goal_s(detail: dict[str, Any]) -> float | None:
    goal = _ported2_dict(_ported2_dict(detail.get("eventCustomization")).get("customGoal"))
    value = goal.get("value")
    if goal.get("unitType") != "time" or goal.get("unit") != "second" or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _ported2_clean(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


@mcp.tool
def get_calendar_events(start_date: str, end_date: str) -> dict:
    """Carreras y eventos del calendario de Garmin Connect entre dos fechas (YYYY-MM-DD): título, fecha,
    distancia en metros, objetivo de tiempo en segundos, hora local, lugar y si es la carrera objetivo
    (primary_event) del plan activo. No salen en get_scheduled_workouts (solo entrenos) ni en get_goals.
    """
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    if start > end:
        raise ValueError("start_date debe ser igual o anterior a end_date.")
    events: list[dict[str, Any]] = []
    seen: set[tuple[Any, Any, Any]] = set()
    with FETCH_LOCK:
        api = _get_api()
        year, month = start.year, start.month
        while (year, month) <= (end.year, end.month):
            try:
                data = api.get_scheduled_workouts(year, month)
            except Exception as exc:
                raise RuntimeError(f"No se pudo leer el calendario de {year}-{month:02d}: {exc}")
            items = data.get("calendarItems") if isinstance(data, dict) else None
            for item in items if isinstance(items, list) else []:
                if not isinstance(item, dict) or item.get("itemType") != "event":
                    continue
                day = item.get("date")
                if not isinstance(day, str) or not start_date <= day <= end_date:
                    continue
                key = (item.get("shareableEventUuid"), item.get("title"), day)
                if key in seen:
                    continue
                seen.add(key)
                detail: dict[str, Any] = {}
                eid, uuid = item.get("id"), _ported2_clean(item.get("shareableEventUuid"))
                path = f"/calendar-service/event/{eid}" if isinstance(eid, (int, str)) and not isinstance(eid, bool) else (
                    f"/calendar-service/event/{uuid}/shareable" if uuid else None)
                if path:
                    try:
                        detail = _ported2_dict(api.connectapi(path))
                    except Exception:
                        detail = {}
                when = _ported2_dict(item.get("eventTimeLocal"))
                events.append({
                    "title": item.get("title"),
                    "date": day,
                    "is_race": bool(item.get("isRace")),
                    "primary_event": bool(item.get("primaryEvent")),
                    "distance_meters": _ported2_event_distance_m(item),
                    "goal_time_seconds": _ported2_event_goal_s(detail),
                    "start_time_local": when.get("startTimeHhMm"),
                    "time_zone": when.get("timeZoneId"),
                    "location": _ported2_clean(item.get("location")),
                    "url": item.get("url"),
                    "event_uuid": item.get("shareableEventUuid"),
                })
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    events.sort(key=lambda e: (e["date"], e["title"] or ""))
    return {"count": len(events), "date_range": {"start": start_date, "end": end_date}, "events": events}


@mcp.tool
def get_respiration_trend(start_date: str, end_date: str) -> dict:
    """Tendencia de la frecuencia respiratoria por día (respiraciones/min): media despierto, media dormido,
    máxima y mínima. Una respiración en reposo por encima de tu línea base es señal temprana de fatiga, enfermedad
    o mala recuperación; combínala con get_hrv_trend. Máximo 30 días (1 petición por día).
    """
    start, end, days = _ported_date_range(start_date, end_date, 30)
    trend = []
    with FETCH_LOCK:
        api = _get_api()
        for i in range(days):
            d = (start + timedelta(days=i)).isoformat()
            try:
                data = api.get_respiration_data(d)
            except Exception as exc:
                raise RuntimeError(f"Error leyendo respiración de {d}: {exc}")
            if not isinstance(data, dict):
                continue
            row: dict[str, Any] = {"date": d}
            for src, dst in (
                ("avgWakingRespirationValue", "avg_waking_breaths_per_min"),
                ("avgSleepRespirationValue", "avg_sleep_breaths_per_min"),
                ("highestRespirationValue", "highest_breaths_per_min"),
                ("lowestRespirationValue", "lowest_breaths_per_min"),
            ):
                if isinstance(data.get(src), (int, float)):
                    row[dst] = round(data[src], 1)
            if len(row) > 1:
                trend.append(row)
    if not trend:
        raise RuntimeError(f"Sin datos de respiración entre {start_date} y {end_date}.")
    sleep_vals = [r["avg_sleep_breaths_per_min"] for r in trend if "avg_sleep_breaths_per_min" in r]
    return {
        "start_date": start_date,
        "end_date": end_date,
        "days_with_data": len(trend),
        "period_avg_sleep_breaths_per_min": round(sum(sleep_vals) / len(sleep_vals), 1) if sleep_vals else None,
        "trend": trend,
    }


@mcp.tool
def get_lactate_threshold(start_date: str = None, end_date: str = None) -> dict:
    """Umbral de lactato: velocidad (m/s), FC de umbral y, si hay potenciómetro, FTP. Sin fechas devuelve el
    último valor; con start_date y end_date (YYYY-MM-DD, ambas) devuelve el histórico. Requiere un reloj con
    umbral de lactato (el Forerunner 255 lo calcula).
    """
    if bool(start_date) != bool(end_date):
        raise ValueError("Indica start_date y end_date juntas para el histórico, o ninguna para el último valor.")
    with FETCH_LOCK:
        api = _get_api()
        try:
            if start_date:
                data = api.get_lactate_threshold(latest=False, start_date=start_date, end_date=end_date)
            else:
                data = api.get_lactate_threshold(latest=True)
        except Exception as exc:
            raise RuntimeError(f"No se pudo leer el umbral de lactato: {exc}")
    if not data:
        raise RuntimeError("Garmin no devolvió datos de umbral de lactato.")

    def mps(raw: Any) -> float | None:
        return round(raw * _CM_PER_MS_TO_MPS, 3) if isinstance(raw, (int, float)) and raw else None

    if start_date:
        hr = data.get("heart_rate") or data.get("heartRate") or []
        out: dict[str, Any] = {
            "start_date": start_date,
            "end_date": end_date,
            "speed_history": [{"date": e.get("from"), "speed_mps": mps(e.get("value")), "series": e.get("series")} for e in data.get("speed") or []],
            "heart_rate_history": [{"date": e.get("from"), "heart_rate_bpm": e.get("value"), "series": e.get("series")} for e in hr],
            "power_history": [{"date": e.get("from"), "power_watts": e.get("value"), "series": e.get("series")} for e in data.get("power") or []],
        }
        return {k: v for k, v in out.items() if v not in (None, [])}
    sh = _ported2_dict(data.get("speed_and_heart_rate"))
    pw = _ported2_dict(data.get("power"))
    out = {
        "lactate_threshold_speed_mps": mps(sh.get("speed")),
        "lactate_threshold_heart_rate_bpm": sh.get("heartRate"),
        "heart_rate_cycling_bpm": sh.get("heartRateCycling"),
        "speed_hr_date": sh.get("calendarDate"),
        "functional_threshold_power_watts": pw.get("functionalThresholdPower"),
        "weight_kg": pw.get("weight"),
        "power_to_weight": pw.get("powerToWeight"),
        "sport": pw.get("sport"),
        "power_date": pw.get("calendarDate"),
        "is_stale": pw.get("isStale"),
    }
    return {k: v for k, v in out.items() if v is not None}


def _ported2_first(mapping: Any, *keys: str) -> Any:
    data = _ported2_dict(mapping)
    for key in keys:
        if data.get(key) is not None:
            return data[key]
    return None


def _ported2_minutes_to_hours(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return round(value / 60.0, 1)


@mcp.tool
def get_training_effect(activity_id: str) -> dict:
    """Efecto de entrenamiento de una actividad: aeróbico, anaeróbico, etiqueta, carga y tiempo de recuperación (h).
    Si el detalle de la actividad da 403 (pasa con algunas actividades recientes), cae a la búsqueda en la lista de
    actividades, que también lo incluye. activity_id: identificador numérico.
    """
    aid = _ported_parse_activity_id(activity_id)
    source = "activity_details"
    activity: Any = None
    detail_err: Exception | None = None
    with FETCH_LOCK:
        api = _get_api()
        try:
            activity = api.get_activity(aid)
        except Exception as exc:
            text = str(exc).lower()
            if "403" not in text and "forbidden" not in text:
                raise RuntimeError(f"Error leyendo el efecto de entrenamiento: {exc}")
            detail_err = exc
        if not activity:
            source = "activity_list"
            url = getattr(api, "garmin_connect_activities", "/activitylist-service/activities/search/activities")
            for params in ({"activityIds": str(aid), "start": "0", "limit": "1"}, {"start": "0", "limit": "100"}):
                try:
                    payload = api.connectapi(url, params=params)
                except Exception:
                    continue
                rows = payload if isinstance(payload, list) else (_ported2_dict(payload).get("activityList") or _ported2_dict(payload).get("activities") or [])
                activity = next((r for r in rows if isinstance(r, dict) and str(r.get("activityId")) == str(aid)), None)
                if activity:
                    break
    if not activity:
        if detail_err is not None:
            raise RuntimeError(f"Garmin devolvió 403 para el detalle de {aid} y no está en la búsqueda reciente.")
        raise RuntimeError(f"No se encontró la actividad {aid}.")
    summary = _ported2_dict(_ported2_dict(activity).get("summaryDTO"))
    aerobic = _ported2_first(summary, "trainingEffect", "aerobicTrainingEffect")
    if aerobic is None:
        aerobic = _ported2_first(activity, "aerobicTrainingEffect", "trainingEffect")
    anaerobic = _ported2_first(summary, "anaerobicTrainingEffect")
    if anaerobic is None:
        anaerobic = _ported2_first(activity, "anaerobicTrainingEffect")
    label = _ported2_first(summary, "trainingEffectLabel")
    if label is None:
        label = _ported2_first(activity, "trainingEffectLabel", "aerobicTrainingEffectMessage")
    recovery = _ported2_first(summary, "recoveryTime")
    if recovery is None:
        recovery = _ported2_first(activity, "recoveryTime")
    load = _ported2_first(summary, "activityTrainingLoad")
    if load is None:
        load = _ported2_first(activity, "activityTrainingLoad")
    out = {
        "activity_id": aid,
        "source": source,
        "aerobic_effect": aerobic,
        "anaerobic_effect": anaerobic,
        "training_effect_label": label,
        "recovery_time_hours": _ported2_minutes_to_hours(recovery),
        "training_load": load,
        "performance_condition": _ported2_first(summary, "performanceCondition") if _ported2_first(summary, "performanceCondition") is not None else _ported2_first(activity, "performanceCondition"),
    }
    return {k: v for k, v in out.items() if v is not None}


@mcp.tool
def get_sleep_summary_range(start_date: str, end_date: str) -> dict:
    """Resumen ligero del sueño noche a noche entre dos fechas (YYYY-MM-DD, máximo 90): puntuación, duración,
    fases, FC en reposo, SpO2 y VFC nocturna. Úsala para tendencias en vez de pedir cada noche por separado
    (hace una petición por noche). Las noches sin datos se omiten.
    """
    start, end, days = _ported_date_range(start_date, end_date, 90)
    nights = []
    with FETCH_LOCK:
        api = _get_api()
        for i in range(days):
            d = (start + timedelta(days=i)).isoformat()
            try:
                data = api.get_sleep_data(d)
            except Exception as exc:
                raise RuntimeError(f"Error leyendo el sueño de {d}: {exc}")
            if not isinstance(data, dict):
                continue
            daily = _ported2_dict(data.get("dailySleepDTO"))
            row: dict[str, Any] = {"date": d}
            if daily:
                overall = _ported2_dict(_ported2_dict(daily.get("sleepScores")).get("overall"))
                total = daily.get("sleepTimeSeconds")
                row.update({
                    "sleep_seconds": total,
                    "sleep_hours": round(total / 3600, 2) if isinstance(total, (int, float)) and total else None,
                    "sleep_score": overall.get("value"),
                    "sleep_score_qualifier": overall.get("qualifierKey"),
                    "deep_sleep_seconds": daily.get("deepSleepSeconds"),
                    "light_sleep_seconds": daily.get("lightSleepSeconds"),
                    "rem_sleep_seconds": daily.get("remSleepSeconds"),
                    "awake_seconds": daily.get("awakeSleepSeconds"),
                    "awake_count": daily.get("awakeCount"),
                    "avg_sleep_stress": daily.get("avgSleepStress"),
                })
            row["resting_heart_rate_bpm"] = data.get("restingHeartRate", daily.get("restingHeartRate"))
            spo2 = _ported2_dict(data.get("wellnessSpO2SleepSummaryDTO"))
            row["avg_spo2_percent"] = spo2.get("averageSPO2", spo2.get("averageSpo2"))
            row["avg_overnight_hrv"] = data.get("avgOvernightHrv")
            row = {k: v for k, v in row.items() if v is not None}
            if len(row) > 1:
                nights.append(row)
    if not nights:
        raise RuntimeError(f"Sin datos de sueño entre {start_date} y {end_date}.")
    return {"start_date": start_date, "end_date": end_date, "nights_requested": days, "nights_returned": len(nights), "nights": nights}


@mcp.tool
def get_stats_range(start_date: str, end_date: str) -> dict:
    """Calorías (totales, activas y en reposo) y pasos por día entre dos fechas (YYYY-MM-DD, máximo 28 días),
    en dos peticiones en total en lugar de una por día. Los días sin datos salen con has_data=false y valores
    null (nunca 0), y el día actual lleva is_partial=true porque solo cuenta las horas transcurridas.
    'resting_calories' es el RMR de Garmin, no el metabolismo basal real.
    """
    start, end, days = _ported_date_range(start_date, end_date, 28)
    url = f"/usersummary-service/stats/daily/{start_date}/{end_date}"
    with FETCH_LOCK:
        api = _get_api()
        try:
            cal_resp = api.connectapi(url, params={"statsType": "CALORIES"})
            steps_resp = api.connectapi(url, params={"statsType": "STEPS"})
        except Exception as exc:
            raise RuntimeError(f"Error leyendo estadísticas del rango: {exc}")
    cal_by = {e.get("calendarDate"): e.get("values") or {} for e in _ported2_dict(cal_resp).get("values") or []}
    steps_by = {e.get("calendarDate"): e.get("values") or {} for e in _ported2_dict(steps_resp).get("values") or []}
    today = _today_local().isoformat()
    rows = []
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        cal, st = cal_by.get(d), steps_by.get(d)
        rows.append({
            "date": d,
            "total_calories": (cal or {}).get("totalCalories"),
            "active_calories": (cal or {}).get("activeCalories"),
            "resting_calories": (cal or {}).get("restingCalories"),
            "steps": (st or {}).get("totalSteps"),
            "has_data": cal is not None or st is not None,
            "is_partial": d == today,
        })
    if not any(r["has_data"] for r in rows):
        raise RuntimeError(f"Sin estadísticas entre {start_date} y {end_date}.")
    return {"start_date": start_date, "end_date": end_date, "days": rows}


# Alias en inglés -> typeId de Garmin (los typeId son estables aunque el typeKey vaya localizado).
_PORTED2_TYPE_ALIASES = {
    "running": 1, "cycling": 2, "hiking": 3, "other": 4, "mountain_biking": 5, "trail_running": 6, "street_running": 7,
    "track_running": 8, "walking": 9, "road_biking": 10, "strength_training": 13, "treadmill_running": 18,
    "indoor_cycling": 25, "lap_swimming": 27, "open_water_swimming": 28, "elliptical": 30, "indoor_running": 156,
    "yoga": 163, "pilates": 160, "hiit": 180, "ultra_run": 181,
}


def _ported2_gear_missing(exc: Exception) -> bool:
    text = str(exc).lower()
    return "gear" in text and ("doesn't exist" in text or "not found" in text or "404" in text)


@mcp.tool
def add_gear_to_activity(activity_id: str, gear_uuid: str) -> dict:
    """Asocia un material (zapatillas, bici...) a una actividad. gear_uuid sale de get_gear.
    ESCRIBE en tu cuenta de Garmin.
    """
    _ported_check_writes()
    aid = _ported_parse_activity_id(activity_id)
    with FETCH_LOCK:
        api = _get_api()
        try:
            api.add_gear_to_activity(gear_uuid, aid)
        except Exception as exc:
            if _ported2_gear_missing(exc):
                raise RuntimeError(f"El material {gear_uuid} no existe o no se encuentra para la actividad {aid}.")
            raise
    return {"ok": True, "activity_id": aid, "gear_uuid": gear_uuid}


@mcp.tool
def remove_gear_from_activity(activity_id: str, gear_uuid: str) -> dict:
    """Quita un material de una actividad. gear_uuid sale de get_activity_gear / get_gear.
    ESCRIBE en tu cuenta de Garmin.
    """
    _ported_check_writes()
    aid = _ported_parse_activity_id(activity_id)
    with FETCH_LOCK:
        api = _get_api()
        try:
            api.remove_gear_from_activity(gear_uuid, aid)
        except Exception as exc:
            if _ported2_gear_missing(exc):
                raise RuntimeError(f"El material {gear_uuid} no existe o no está asociado a la actividad {aid}.")
            raise
    return {"ok": True, "activity_id": aid, "gear_uuid": gear_uuid}


@mcp.tool
def set_activity_type(activity_id: str, type_key: str) -> dict:
    """Cambia el tipo de actividad (deporte) de una actividad mal clasificada, p. ej. 'trail_running' -> 'running'.
    type_key debe ser una clave válida de get_activity_types. ESCRIBE en tu cuenta de Garmin.
    """
    _ported_check_writes()
    aid = _ported_parse_activity_id(activity_id)
    key = (type_key or "").strip()
    with FETCH_LOCK:
        api = _get_api()
        types = [t for t in (api.get_activity_types() or []) if isinstance(t, dict)]
        # Tu cuenta devuelve typeKey localizados ("Correr", "Trail running"): se acepta el typeKey tal cual
        # (sin distinguir mayúsculas), el typeId numérico o los alias en inglés más habituales.
        wanted = {key.lower(), str(_PORTED2_TYPE_ALIASES.get(key.lower(), "")), }
        match = next((t for t in types if str(t.get("typeKey", "")).lower() in wanted or str(t.get("typeId")) in wanted), None)
        if not match:
            valid = ", ".join(sorted(f"{t.get('typeKey')} ({t.get('typeId')})" for t in types if t.get("typeKey")))
            raise ValueError(f"Tipo de actividad desconocido {key!r}. Válidos (typeKey (typeId)): {valid}")
        api.set_activity_type(aid, match["typeId"], match["typeKey"], match.get("parentTypeId"))
    return {"ok": True, "activity_id": aid, "type_key": match["typeKey"], "type_id": match["typeId"]}


@mcp.tool
def reschedule_workout(scheduled_workout_id: int, calendar_date: str) -> dict:
    """Mueve un entreno ya planificado a otra fecha (YYYY-MM-DD) SIN duplicarlo: conserva el mismo id de calendario.
    Mejor que unschedule + schedule. scheduled_workout_id es el id de la entrada del calendario
    (scheduledWorkoutId de get_scheduled_workouts), no el id del entreno. Repetirlo con la misma fecha no cambia nada.
    ESCRIBE en tu calendario de Garmin.
    """
    _ported_check_writes()
    new_date = date.fromisoformat(calendar_date).isoformat()
    sid = int(scheduled_workout_id)
    with FETCH_LOCK:
        api = _get_api()
        current = api.get_scheduled_workout_by_id(sid)
        if not current:
            raise RuntimeError(f"No existe el entreno planificado {sid}.")
        workout = _ported2_dict(current.get("workout"))
        payload = {**current, "calendarDate": new_date, "workout": {"workoutId": workout.get("workoutId")} if workout else None}
        _garmin_transport_call(api, "put", f"workout-service/schedule/{sid}", json=payload)
    return {"ok": True, "scheduled_workout_id": sid, "previous_date": current.get("calendarDate"), "calendar_date": new_date}
# === PORTED TOOLS (Taxuspt/garmin_mcp) END ===


# === ACTIVITY SELF-ASSESSMENT READ START ===
_FEEL_LABELS = {0: "Muy mal", 25: "Cansado", 50: "Normal", 75: "Bien", 100: "Fuerte"}


@mcp.tool
def get_activity_self_assessment(activity_id: str) -> dict:
    """Autoevaluación guardada en una actividad de Garmin Connect: esfuerzo percibido (RPE 0-10),
    cómo te has sentido (0/25/50/75/100) y las notas. Es la lectura de lo que escriben set_perceived_effort,
    set_activity_feel y set_activity_description. Los campos sin valorar devuelven null.
    """
    aid = _ported_parse_activity_id(activity_id)
    with FETCH_LOCK:
        api = _get_api()
        activity = api.get_activity(aid)
    if not isinstance(activity, dict) or not activity:
        raise RuntimeError(f"No se encontró la actividad {aid}.")
    summary = activity.get("summaryDTO") or {}
    rpe_raw = summary.get("directWorkoutRpe")
    feel_raw = summary.get("directWorkoutFeel")
    # Garmin guarda el RPE x10; 0 es "sin valorar" (así lo borra set_perceived_effort).
    rpe = round(rpe_raw / 10, 1) if isinstance(rpe_raw, (int, float)) and rpe_raw > 0 else None
    return {
        "activity_id": aid,
        "name": activity.get("activityName"),
        "rpe": rpe,
        "feel": feel_raw,
        "feel_label": _FEEL_LABELS.get(feel_raw) if feel_raw is not None else None,
        "description": activity.get("description") or None,
    }
# === ACTIVITY SELF-ASSESSMENT READ END ===



# === COMPACT RUNNING ANALYSIS START ===
import running_analysis as _running


def _running_tool_call(tool, *args, **kwargs):
    return getattr(tool, "fn", tool)(*args, **kwargs)


def _running_optional(errors: dict, key: str, func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except Exception as exc:
        # Keep a partial result instead of losing the entire report on a timeout.
        errors[key] = str(exc)[:300]
        return None


def _running_core(activity_id: str, cp_w: float | None, z1_upper: int, z2_upper: int,
                  include_weather: bool = True) -> dict:
    aid = _ported_parse_activity_id(activity_id)
    if aid <= 0:
        raise ValueError("activity_id debe ser positivo.")
    if not 60 <= z1_upper < z2_upper <= 220:
        raise ValueError("Zonas no válidas: 60 <= z1_upper < z2_upper <= 220.")
    if cp_w is not None and (_running.number(cp_w) is None or cp_w <= 0):
        raise ValueError("cp_w debe ser finito y > 0.")
    cp = _stryd_cp(cp_w)
    if _running.number(cp) is None:
        cp = None
    errors = {}
    with FETCH_LOCK:
        api = _get_api()
        activity, err = _call_with_retries(api, "get_activity", str(aid), retries=1)
        if not isinstance(activity, dict) or not activity:
            raise RuntimeError(err or f"No se encontró actividad {aid}.")
        sp, err = _call_with_retries(api, "get_activity_splits", str(aid), retries=1)
        if err or not isinstance(sp, dict):
            errors["laps"] = err or "Sin vueltas Garmin."
        weather = None
        if include_weather:
            weather, err = _call_with_retries(api, "get_activity_weather", str(aid), retries=1)
            if err:
                errors["weather"] = err
    raw = activity.get("summaryDTO") or {}
    metadata = activity.get("metadataDTO") or {}
    laps = [l for l in (sp or {}).get("lapDTOs", []) or [] if isinstance(l, dict)] if isinstance(sp, dict) else []
    result = {"activity_id": str(aid), "name": activity.get("activityName"),
              "activity_type": _activity_type_key_from_payload(activity),
              "date": str(raw.get("startTimeLocal") or activity.get("startTimeLocal") or "")[:10] or None,
              "associated_workout_id": metadata.get("associatedWorkoutId"),
              "cp_reference": "explicit" if cp_w is not None else "configured_current_not_historical" if cp else None,
              "source_errors": errors}
    kind = result["activity_type"]
    if kind and not _ca_is_running({"activityType": {"typeKey": kind}}):
        raise ValueError("La actividad no es de carrera.")
    rpe = _running.number(raw.get("directWorkoutRpe"))
    feel = raw.get("directWorkoutFeel")
    result["self_assessment"] = {"rpe": round(rpe / 10, 1) if rpe and rpe > 0 else None,
                                 "feel": feel, "feel_label": _FEEL_LABELS.get(feel),
                                 "description": activity.get("description") or None}
    result["recovery"] = _running.recovery(raw, laps)
    if isinstance(weather, dict):
        result["weather_garmin"] = {k: weather[k] for k in ("temp", "apparentTemp", "relativeHumidity",
            "windSpeed", "windDirectionCompassPoint", "weatherTypeDTO") if k in weather}
        result["weather_units_note"] = "Valores originales de la API Garmin; sin convertir unidades."
    parsed = _running_optional(errors, "fit", _stryd_parsed, aid)
    stryd_summary, stryd_laps = {}, []
    if parsed is not None:
        stryd_summary = _running_optional(errors, "stryd_summary", _stryd.summary, parsed, cp) or {}
        stryd_laps = (_running_optional(errors, "stryd_laps", _stryd.laps, parsed, cp) or {}).get("laps", [])
        result["zones"] = _running_optional(errors, "zones", _running.zones, parsed, z1_upper, z2_upper)
        result["cardiac_drift"] = _running_optional(errors, "cardiac_drift", _ca_drift, _running.fit_records(parsed), 10.0)
        if result["cardiac_drift"] is not None:
            result["cardiac_drift"]["skip_warmup_pct"] = 10
            result["cardiac_drift"]["caution"] = "Interpretar solo en sesiones continuas comparables; no en series ni cuestas."
    result["garmin"] = _running.enrich_summary(_pick_activity_summary(raw), stryd_summary)
    result["stryd"] = stryd_summary
    result["laps"] = _running.compact_laps(laps, stryd_laps)
    if not laps and stryd_laps:
        result["unmatched_stryd_laps"] = stryd_laps
    return result


@mcp.tool
def get_running_comparison(
    activity_ids: list[str], compare_laps: bool = True,
    cp_w: float | None = None, z1_upper: int = 140, z2_upper: int = 165,
) -> dict:
    """Compara dos carreras EN EL ORDEN indicado (antes, después). Diferencias absolutas,
    relativas y puntos porcentuales, potencia Stryd, biomecánica, recuperación y vueltas
    comparables. Usa CP indicada o CP configurada ACTUAL como referencia común, no como
    CP histórica. Sin inferencias causales. Devuelve resúmenes compactos sin records."""
    if len(activity_ids) != 2 or len(set(map(_ported_parse_activity_id, activity_ids))) != 2:
        raise ValueError("Se requieren exactamente dos IDs de actividad distintos.")
    a, b = [_running_core(i, cp_w, z1_upper, z2_upper) for i in activity_ids]
    comp = _running.compare(a, b, compare_laps)
    comp["activities"] = [{k: v for k, v in x.items() if k not in ("laps", "unmatched_stryd_laps")} for x in (a, b)]
    return comp


@mcp.tool
def get_running_analysis(
    activity_id: str | None = None, target_date: str | None = None,
    cp_w: float | None = None, z1_upper: int = 140, z2_upper: int = 165,
    include_training_context: bool = True, include_comparison: bool = True,
    comparison_activity_id: str | None = None,
) -> dict:
    """Análisis numérico integral de una carrera (o carrera de una fecha, hoy por defecto).
    Incluye resumen, vueltas, Stryd/CP, zonas FC del FIT, deriva, recuperación,
    autoevaluación, plan asociado y, opcionalmente, contexto y comparación histórica.
    Si hay varias carreras ese día devuelve candidatos y pide ID, sin elegir al azar.
    Comparación automática: última del mismo nombre y distancia ±20 % en 60 días.
    CP configurada es referencia ACTUAL, no histórica. Sin volcar records ni usar IA.
    Secciones fallidas se indican en source_errors; no se inventan ceros.
    """
    day = _parse_date(target_date)
    if activity_id is None:
        candidates = [a for a in _ca_list_activities(day, day) if _ca_is_running(a)]
        if len(candidates) != 1:
            return {"date": day, "status": "select_activity" if candidates else "no_running_activity",
                    "candidates": [{"activity_id": str(a.get("activityId")), "name": a.get("activityName"),
                                    "distance_m": a.get("distance"), "start_time_local": a.get("startTimeLocal")} for a in candidates]}
        activity_id = str(candidates[0]["activityId"])
    out = _running_core(activity_id, cp_w, z1_upper, z2_upper)
    day = out["date"]
    errors = out["source_errors"]
    if target_date is not None and day != _parse_date(target_date):
        raise ValueError("activity_id no corresponde a target_date.")
    workout_id = out["associated_workout_id"]
    if workout_id:
        plan = _running_optional(errors, "workout", _running_tool_call, get_workout_compact, str(workout_id))
        if plan is not None:
            plan["source"] = "biblioteca Garmin actual; puede haber sido editada tras la carrera"
            km = _running.number(plan.get("estimated_distance_km"))
            actual = _running.number(out["garmin"].get("distance"))
            plan["distance_difference_km"] = _running.delta(km, actual / 1000 if actual is not None else None)
        out["planned"] = plan
    else:
        out["planned"] = None
    if day is None:
        errors["date"] = "Fecha local desconocida; no se puede recuperar contexto automático."
    else:
        d = date.fromisoformat(day)
        if include_training_context:
            snap = _running_optional(errors, "daily_context", _collect_day_snapshot, day, include_recent_activities=False)
            keys = ("resting_hr", "resting_heart_rate_7d_avg", "vo2max", "sleep_hours", "sleep_score",
                    "sleep_duration_seconds", "hrv_last_night", "hrv_weekly_avg", "hrv_status",
                    "hrv_baseline_low", "hrv_baseline_high", "body_battery_current", "body_battery_max",
                    "acute_load", "acute_load_ratio", "acute_load_status", "training_status",
                    "predisposicion_para_entrenar", "training_readiness_recovery_hours_remaining",
                    "datos_hasta_local")
            out["daily_context"] = {k: (snap.get("metrics") or {}).get(k) for k in keys} if isinstance(snap, dict) else None
            monday = d - timedelta(days=d.weekday())
            out["week_calendar"] = _running_optional(errors, "week_calendar", _running_tool_call, get_calendar_range,
                    monday.isoformat(), (monday + timedelta(days=6)).isoformat(), include_activities=True)
            out["upcoming_events"] = _running_optional(errors, "upcoming_events", _running_tool_call, get_calendar_events,
                    day, (d + timedelta(days=140)).isoformat())
            out["context_note"] = "ACWR Garmin; prioridades A/B no se infieren de primary_event."
        if include_comparison and comparison_activity_id is None:
            km = _running.number(out["garmin"].get("distance"))
            name = str(out["name"] or "").strip().casefold()
            if km and name:
                history = _running_optional(errors, "comparison_search", _ca_list_activities,
                    (d - timedelta(days=60)).isoformat(), (d - timedelta(days=1)).isoformat()) or []
                matches = [a for a in history if _ca_is_running(a) and
                    str(a.get("activityName") or "").strip().casefold() == name and
                    _running.number(a.get("distance")) is not None and 0.8*km <= a["distance"] <= 1.2*km and
                    a.get("activityId") is not None]
                if matches:
                    comparison_activity_id = str(max(matches, key=lambda a: str(a.get("startTimeLocal") or ""))["activityId"])
    if include_comparison and comparison_activity_id is not None:
        if _ported_parse_activity_id(comparison_activity_id) == _ported_parse_activity_id(activity_id):
            raise ValueError("No se puede comparar la actividad consigo misma.")
        previous = _running_optional(errors, "comparison", _running_core, comparison_activity_id, cp_w, z1_upper, z2_upper)
        if previous is not None:
            out["comparison"] = _running.compare(previous, out, True)
            out["comparison"]["before_context"] = {k: previous.get(k) for k in ("name", "date", "weather_garmin", "source_errors")}
    if include_comparison and "comparison" not in out:
        out["comparison"] = None
    return out


# === COMPACT RUNNING ANALYSIS END ===

# === ADVANCED RUNNING ANALYSIS START ===

def _running_rows(start, end):
    return sorted([_running.activity_row(a, _ca_is_hard(a)) for a in
                   _ca_list_activities(start, end) if _ca_is_running(a)],
                  key=lambda r: (r["date"], r["id"] or ""))


# El listado de actividades de Garmin no trae recoveryHeartRate: hay que pedir el resumen de cada una.
_RUNNING_RECOVERY_MAX = 40
_RUNNING_RECOVERY_CACHE: dict[str, float] = {}


def _running_fill_recovery(rows, errors, limit=_RUNNING_RECOVERY_MAX):
    """Completa recovery_hr_2min en las filas dadas (máx. `limit` llamadas ligeras, repartidas en el rango).
    Solo cachea valores presentes: un null puede ser una actividad aún sin sincronizar del todo."""
    missing = []
    for r in rows:
        if r.get("id") and r.get("recovery_hr_2min") is None:
            if r["id"] in _RUNNING_RECOVERY_CACHE:
                r["recovery_hr_2min"] = _RUNNING_RECOVERY_CACHE[r["id"]]
            else:
                missing.append(r)
    for r in _running.balanced_sample(missing, limit):
        def fetch():
            with FETCH_LOCK:
                activity, err = _call_with_retries(_get_api(), "get_activity", r["id"], retries=1)
            if not isinstance(activity, dict):
                raise RuntimeError(err or "No pude leer la actividad")
            return _running.number((activity.get("summaryDTO") or {}).get("recoveryHeartRate"))
        value = _running_optional(errors, "recovery_hr:" + r["id"], fetch)
        if value is not None:
            r["recovery_hr_2min"] = _RUNNING_RECOVERY_CACHE[r["id"]] = value


def _running_validate_zones(z1, z2):
    if not 60 <= z1 < z2 <= 220:
        raise ValueError("Zonas no válidas: 60 <= z1_upper < z2_upper <= 220.")


@mcp.tool
def get_interval_analysis(activity_id: str, cp_w: float | None = None,
                          work_lap_indices: list[int] | None = None, threshold_hr: int = 165) -> dict:
    """Análisis calculado de series: identifica esfuerzos y recuperaciones con pasos/intensidad FIT;
    agrupa vueltas automáticas, objetivos de ritmo, cumplimiento, potencia Stryd/%CP,
    tiempo sobre umbral y CP, evolución por repeticiones equivalentes y caída de FC a 30/60/90s.
    Si el FIT no identifica series, indicar índices de vuelta FIT (base 1) explícitamente.
    FC entre esfuerzos no es FC de recuperación Garmin a 2 minutos al terminar la sesión.
    CP configurada es ACTUAL, no histórica. Sin interpolar FC durante pausas."""
    aid = _ported_parse_activity_id(activity_id)
    if aid <= 0 or not 60 <= threshold_hr <= 220:
        raise ValueError("ID o umbral no válidos.")
    if cp_w is not None and (_running.number(cp_w) is None or cp_w <= 0):
        raise ValueError("cp_w debe ser finito y > 0.")
    cp = _running.number(_stryd_cp(cp_w))
    p = _stryd_parsed(aid, require_workout=True)
    sport = (p.get("session") or {}).get("sport")
    if sport and sport != "running":
        raise ValueError("El FIT no corresponde a carrera.")
    out = _running.interval_analysis(p, cp, work_lap_indices, threshold_hr)
    out.update(activity_id=str(aid), cp_reference="explicit" if cp_w is not None else "configured_current_not_historical" if cp else None)
    return out


@mcp.tool
def get_weekly_running_analysis(week_start: str | None = None, baseline_weeks: int = 4,
                               z1_upper: int = 140, z2_upper: int = 165,
                               include_baseline_zones: bool = False, max_fit_activities: int = 30,
                               include_wellness: bool = True) -> dict:
    """Análisis semanal lunes-domingo, con volumen, carga, días duros, distribución real Z1/Z2/Z3,
    calendario planificado vs ejecutado (coincidencia exacta no solo fecha), comparación con 1–8 semanas
    anteriores y sueño/VFC opcionales. Semana actual parcial comparada con los mismos días.
    FIT limitado y cobertura explícita; por defecto solo zonas de semana objetivo.
    Garmin etiqueta intensidad realizada independientemente de lo planificado."""
    _running_validate_zones(z1_upper,z2_upper)
    if not 1 <= baseline_weeks <= 8 or not 1 <= max_fit_activities <= 60:
        raise ValueError("baseline_weeks 1–8 y max_fit_activities 1–60.")
    day = date.fromisoformat(_parse_date(week_start))
    monday = day - timedelta(days=day.weekday())
    today = _today_local()
    if monday > today:
        raise ValueError("No se puede analizar una semana futura.")
    sunday = monday + timedelta(days=6)
    cutoff = min(sunday,today)
    days = (cutoff-monday).days+1
    start = monday-timedelta(weeks=baseline_weeks)
    rows = _running_rows(start.isoformat(),cutoff.isoformat())
    errors = {}
    cal = _running_optional(errors,"calendar",_running_tool_call,get_calendar_range,monday.isoformat(),sunday.isoformat())
    plans = [p for p in (cal or {}).get("items",[]) if p.get("type") == "workout" and
             (p.get("sport") is None or str(p["sport"]).casefold() in ("running","run","carrera","1"))]
    def subset(first,last):
        return [r for r in rows if first.isoformat() <= r["date"] <= last.isoformat()]
    target = subset(monday,cutoff)
    _running_fill_recovery(target,errors)
    previous = [(monday-timedelta(weeks=i),subset(monday-timedelta(weeks=i),monday-timedelta(weeks=i)+timedelta(days=days-1))) for i in range(1,baseline_weeks+1)]
    requested = target[:max_fit_activities]
    if include_baseline_zones:
        pool = sorted([r for _,rs in previous for r in rs],key=lambda r:(r["date"],r["id"] or ""))
        requested += _running.balanced_sample(pool,max_fit_activities-len(requested))
    details = {}
    for r in requested:
        if not r["id"]:
            continue
        p = _running_optional(errors,"fit:"+r["id"],_stryd_parsed,int(r["id"]))
        if p is not None:
            z = _running_optional(errors,"zones:"+r["id"],_running.zones,p,z1_upper,z2_upper)
            if z is not None:
                details[r["id"]] = z
    summary = _running.aggregate(target)
    zones = _running.zone_aggregate(target,details,z1_upper,z2_upper)
    baseline = [{"week_start":d.isoformat(),**_running.aggregate(rs),
                 "zones":_running.zone_aggregate(rs,details,z1_upper,z2_upper) if include_baseline_zones else None} for d,rs in previous]
    averages = {k:_running.mean(b[k] for b in baseline if b["coverage"].get(k,b["count"]) == b["count"])
                for k in ("distance_m","timer_s","load","count","garmin_hard_count")}
    matches, unplanned = _running.match_plan(plans,target,today.isoformat()) if cal is not None else (None,None)
    day_rows = []
    for i in range(7):
        d = (monday+timedelta(days=i)).isoformat()
        rs = [r for r in target if r["date"] == d]
        day_rows.append({"date":d,"future":d>today.isoformat(),"running":rs,
            "planned":[x for x in matches if x["plan"]["date"] == d] if matches is not None else None,
            "planned_easy_but_garmin_hard":any(r["garmin_hard"] for r in rs) and _ca_planned_easy([x["title"] for x in plans if x["date"]==d and x.get("title")]) if cal is not None else None})
    hard_days = sorted({r["date"] for r in target if r["garmin_hard"]})
    gaps = [(date.fromisoformat(b)-date.fromisoformat(a)).days for a,b in zip(hard_days,hard_days[1:])]
    out = {"week_start":monday.isoformat(),"week_end":sunday.isoformat(),"data_through":cutoff.isoformat(),
           "partial_week":days<7 or cutoff==today,"days_compared":days,"includes_partial_today":cutoff==today,
           "summary":summary,"zones":zones,"zone_target_pct":{"Z1":[80,85],"Z2":[12,18],"Z3":[2,10]},
           "days":day_rows,"unmatched_running_ids":unplanned,"minimum_days_between_hard_days":min(gaps) if gaps else None,
           "consecutive_hard_days":sum(g==1 for g in gaps),"baseline":baseline,"baseline_mean":averages,
           "delta_vs_baseline":{k:_running.delta(averages[k],summary[k]) if summary["coverage"].get(k,summary["count"])==summary["count"] else _running.delta(None,None) for k in averages},
           "fit_requested_ids":[r["id"] for r in requested],"source_errors":errors,
           "note":"Día sin carrera no equivale a descanso total. Emparejamiento por ID/nombre exacto no demuestra cumplimiento de ritmo. Semana con hoy incluye día incompleto."}
    if include_wellness:
        hrv = _running_optional(errors,"hrv",_running_tool_call,get_hrv_trend,monday.isoformat(),cutoff.isoformat())
        sleep = _running_optional(errors,"sleep",_running_tool_call,get_sleep_summary_range,monday.isoformat(),cutoff.isoformat())
        out["wellness"] = {"hrv":hrv,"sleep_nights": [{k:n.get(k) for k in ("date","sleep_hours","sleep_score","resting_heart_rate_bpm")} for n in sleep.get("nights",[])] if sleep else None,
                           "sleep_hours_mean":_running.mean(n.get("sleep_hours") for n in sleep.get("nights",[])) if sleep else None}
        def status():
            with FETCH_LOCK:
                return _coach_training_status_day(_get_api(),cutoff.isoformat())
        out["garmin_training_load"] = _running_optional(errors,"training_load",status)
    return out


@mcp.tool
def get_running_progress(start_date: str, end_date: str | None = None, split_date: str | None = None,
                         activity_name: str | None = None, min_distance_km: float | None = None,
                         max_distance_km: float | None = None, min_avg_hr: int | None = None,
                         max_avg_hr: int | None = None, max_gain_m_km: float | None = None,
                         pace_min_s_km: float | None = None, pace_max_s_km: float | None = None,
                         include_stryd: bool = True, max_fit_activities: int = 24,
                         min_power_seconds: int = 120) -> dict:
    """Evolución numérica entre dos periodos (máximo 400 días; split_date primer día del segundo periodo).
    Filtra por fragmento de nombre, distancia, FC media, desnivel positivo/km. Compara ritmo, FC, velocidad/FC,
    recuperación disponible y Stryd/biomecánica; banda de ritmo opcional sobre records FIT (s/km),
    selección equilibrada de FIT en ambos periodos y cobertura por métrica. Medias por actividad no ponderadas.
    No confundir correlación con adaptación: usar filtros de sesiones comparables."""
    start,end,days = _ported_date_range(start_date,end_date or _today_local().isoformat(),400)
    if days < 2 or not 2 <= max_fit_activities <= 60 or min_power_seconds < 1:
        raise ValueError("Se necesitan dos días, max_fit_activities 2–60 y min_power_seconds positivo.")
    cut = date.fromisoformat(split_date) if split_date else start+timedelta(days=days//2)
    if not start < cut <= end:
        raise ValueError("split_date debe estar dentro del periodo y después de start_date.")
    for low,high in ((min_distance_km,max_distance_km),(min_avg_hr,max_avg_hr),(pace_min_s_km,pace_max_s_km)):
        if any(v is not None and (_running.number(v) is None or v<=0) for v in (low,high)) or (low is not None and high is not None and low>high):
            raise ValueError("Límites de filtro no válidos.")
    if max_gain_m_km is not None and (_running.number(max_gain_m_km) is None or max_gain_m_km<0):
        raise ValueError("max_gain_m_km no válido.")
    rows = _running_rows(start.isoformat(),end.isoformat())
    def match(r):
        if activity_name and _running.normalized_name(activity_name) not in _running.normalized_name(r["name"]):
            return False
        for val,lo,hi in ((r["distance_m"],min_distance_km*1000 if min_distance_km is not None else None,max_distance_km*1000 if max_distance_km is not None else None),(r["avg_hr"],min_avg_hr,max_avg_hr),(r["gain_m_km"],None,max_gain_m_km)):
            if (lo is not None and (val is None or val<lo)) or (hi is not None and (val is None or val>hi)):
                return False
        return True
    selected = [r for r in rows if match(r)]
    before = [r for r in selected if r["date"]<cut.isoformat()]
    after = [r for r in selected if r["date"]>=cut.isoformat()]
    errors,details = {},{}
    for period_rows in (before,after):
        _running_fill_recovery(period_rows,errors,_RUNNING_RECOVERY_MAX//2)
    n_before = min(len(before),max_fit_activities//2)
    n_after = min(len(after),max_fit_activities-n_before)
    n_before = min(len(before),max_fit_activities-n_after)
    sample = _running.balanced_sample(before,n_before)+_running.balanced_sample(after,n_after) if include_stryd else []
    for r in sample:
        if not r["id"]:
            continue
        p = _running_optional(errors,"fit:"+r["id"],_stryd_parsed,int(r["id"]))
        if p is not None:
            detail = _running_optional(errors,"stryd:"+r["id"],_stryd.trend_row,p,pace_min_s_km,pace_max_s_km,min_power_seconds)
            if detail is not None:
                details[r["id"]] = detail
    a,b = [_running.progress_period(rs,details) for rs in (before,after)]
    for period,first,last in ((a,start,cut-timedelta(days=1)),(b,cut,end)):
        period.update(start_date=first.isoformat(),end_date=last.isoformat(),days=(last-first).days+1)
        period["distance_m_per_week"] = _running.ratio(period["volume"]["distance_m"]*7,period["days"]) if period["volume"]["distance_m"] is not None and period["volume"]["coverage"]["distance_m"]==period["volume"]["count"] else None
    return {"before":a,"after":b,"total_running_activities":len(rows),"matching_activities":len(selected),
            "fit_sample_ids":[r["id"] for r in sample],"filters":{"activity_name":activity_name,"distance_km":[min_distance_km,max_distance_km],
            "avg_hr":[min_avg_hr,max_avg_hr],"max_gain_m_km":max_gain_m_km,"stryd_record_pace_s_km":[pace_min_s_km,pace_max_s_km],"min_power_seconds":min_power_seconds},
            "changes":{section:{k:_running.delta(a[section][k],b[section][k]) for k in a[section]} for section in ("summary_means","stryd_means")},
            "distance_m_per_week_change":_running.delta(a["distance_m_per_week"],b["distance_m_per_week"]),
            "source_errors":errors,"note":"Medias por actividad, no ponderadas. Banda de ritmo solo para Stryd; resúmenes Garmin de actividad completa. No se igualan terreno, clima ni tipo de sesión automáticamente."}


@mcp.tool
def get_training_context(target_date: str | None = None, event_priorities: dict[str, str] | None = None,
                         lookahead_days: int = 140, recent_days: int = 7) -> dict:
    """Contexto compacto para interpretar o planificar running: fase según próxima carrera A/B,
    calendario, sesiones recientes, carga Garmin, sueño, VFC y predisposición disponibles.
    event_priorities: mapa de UUID o título exacto a A/B/C; primary_event NO equivale a prioridad A.
    Si hay carreras anteriores sin clasificar, fase desconocida. Sin inventar VDOT ni ACWR externo.
    Límites de fase por distancia: <=15km, >15–30km, >30km. Horizonte 84–365 días."""
    day = _parse_date(target_date)
    d = date.fromisoformat(day)
    today = _today_local()
    if not 84 <= lookahead_days <= 365 or not 1 <= recent_days <= 28:
        raise ValueError("lookahead_days 84–365 y recent_days 1–28.")
    errors = {}
    events = _running_optional(errors,"events",_running_tool_call,get_calendar_events,day,(d+timedelta(days=lookahead_days)).isoformat())
    phase = _running.phase_for_events(events.get("events",[]),event_priorities or {},day) if events is not None else {"phase":None,"reason":"calendar_unavailable"}
    monday = d-timedelta(days=d.weekday())
    cal = _running_optional(errors,"calendar",_running_tool_call,get_calendar_range,monday.isoformat(),(monday+timedelta(days=13)).isoformat())
    last = min(d,today)
    recent = _running_optional(errors,"recent_running",_running_rows,(last-timedelta(days=recent_days-1)).isoformat(),last.isoformat())
    if recent:
        _running_fill_recovery(recent,errors)
    snap = _running_optional(errors,"snapshot",_collect_day_snapshot,day,include_recent_activities=False) if d<=today else None
    keys = ("resting_hr","resting_heart_rate_7d_avg","vo2max","sleep_hours","sleep_score","hrv_last_night","hrv_weekly_avg","hrv_status",
            "hrv_baseline_low","hrv_baseline_high","acute_load","acute_load_ratio","acute_load_status","training_status",
            "predisposicion_para_entrenar","training_readiness_recovery_hours_remaining","datos_hasta_local")
    return {"date":day,"phase_context":phase,"event_horizon_end":(d+timedelta(days=lookahead_days)).isoformat(),
            "calendar":cal,"recent_running":recent,"recent_summary":_running.aggregate(recent) if recent is not None else None,
            "recent_through":last.isoformat(),"daily_metrics":{k:(snap.get("metrics") or {}).get(k) for k in keys} if isinstance(snap,dict) else None,
            "source_errors":errors,"note":"ACWR y VO2max si disponibles son Garmin; VDOT y ACWR externo no se calculan aquí. Prioridades explícitas; fase Base limitada al horizonte consultado."}

# === ADVANCED RUNNING ANALYSIS END ===



if __name__ == "__main__":
    _run_server()


# === FRONTEND GARMIN CONNECT ES OUTPUT PATCH START ===
_FRONTEND_EXTRA_ES_INSTRUCTIONS = (
    " Para cualquier respuesta visible para el usuario, prioriza siempre salida_frontend_es, resumen_frontend_es y metricas_frontend_es."
    " No cites ni reutilices raw_sources, códigos internos, type keys ni estados en inglés salvo que el usuario pida expresamente el dato bruto."
    " Usa exactamente el vocabulario visible de Garmin Connect en español: Body Battery, Predisposición para entrenar, Estado de VFC, Puntuación de sueño, Carga aguda, Estado de entreno, Tiempo de recuperación, Calorías, Pasos, Minutos de intensidad, Pisos y Estrés."
    " NUNCA escribas 'HRV', 'RHR', 'Training Readiness', 'Training Effect' ni 'Stamina' en la respuesta: usa 'VFC', 'FC en reposo', 'Predisposición para entrenar', 'Efecto de entrenamiento' y 'Energía disponible'."
    " Para actividades, prioriza get_activity_visible_profile y visible_metrics frente a herramientas crudas."
)
try:
    _existing_instructions = getattr(mcp, "instructions", None)
    if isinstance(_existing_instructions, str) and _FRONTEND_EXTRA_ES_INSTRUCTIONS not in _existing_instructions:
        mcp.instructions = _existing_instructions + _FRONTEND_EXTRA_ES_INSTRUCTIONS
except Exception:
    pass


_ACTIVITY_FAMILY_ES = {
    "endurance": "Resistencia",
    "cycling": "Ciclismo",
    "strength": "Fuerza",
    "swimming": "Natación",
}


def _frontend_non_empty(value: Any) -> bool:
    return value not in (None, "", [], {})


def _frontend_pick(metrics: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = metrics.get(key)
        if _frontend_non_empty(value):
            return value
    return None


def _frontend_compact_dict(items: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for label, value in items:
        if _frontend_non_empty(value):
            out[label] = value
    return out


def _build_metricas_frontend_es(metrics: dict[str, Any]) -> dict[str, Any]:
    return _frontend_compact_dict([
        ("Body Battery", _frontend_pick(metrics, "body_battery_actual", "body_battery_current")),
        ("Resumen de Body Battery", _frontend_pick(metrics, "body_battery_resumen_humano", "body_battery_texto")),
        ("Predisposición para entrenar", _frontend_pick(metrics, "predisposicion_para_entrenar", "training_readiness_score")),
        ("Estado de Predisposición para entrenar", _frontend_pick(metrics, "predisposicion_para_entrenar_estado", "training_readiness_status_es", "training_readiness_status")),
        ("Resumen de Predisposición para entrenar", _frontend_pick(metrics, "predisposicion_para_entrenar_texto", "predisposicion_factores_resumen_humano")),
        ("Estado de VFC", _frontend_pick(metrics, "estado_vfc", "hrv_status_es", "hrv_status")),
        ("Resumen de VFC", _frontend_pick(metrics, "estado_vfc_resumen_humano")),
        ("Puntuación de sueño", _frontend_pick(metrics, "puntuacion_de_sueno", "sleep_score")),
        ("Duración del sueño", _frontend_pick(metrics, "duracion_de_sueno_texto")),
        ("Resumen de sueño", _frontend_pick(metrics, "sueno_resumen_para_llm", "sueno_resumen_humano", "sueno_texto_seguro")),
        ("Fases del sueño", _frontend_pick(metrics, "sueno_fases_para_llm", "sueno_fases_resumen_humano")),
        ("Tiempo de recuperación", _frontend_pick(metrics, "recuperacion_texto_seguro", "training_readiness_recovery_answer_for_llm", "training_readiness_recovery_safe_text")),
        ("Carga aguda", _frontend_pick(metrics, "acute_load")),
        ("Estado de carga aguda", _frontend_pick(metrics, "acute_load_status_es", "acute_load_status")),
        ("Estado de entreno", _frontend_pick(metrics, "training_status_es", "training_status")),
        ("Resumen de estado de entreno", _frontend_pick(metrics, "estado_entreno_resumen_humano")),
        ("VO2 máximo", _frontend_pick(metrics, "vo2max")),
        ("Pasos", _frontend_pick(metrics, "steps")),
        ("Resumen de pasos", _frontend_pick(metrics, "pasos_resumen_humano")),
        ("Calorías", _frontend_pick(metrics, "calorias_resumen_humano", "total_kcal")),
        ("Minutos de intensidad", _frontend_pick(metrics, "minutos_intensidad_resumen_humano")),
        ("Estrés", _frontend_pick(metrics, "estres_resumen_humano", "stress_avg")),
        ("Última sincronización", _frontend_pick(metrics, "snapshot_obtenido_local")),
        ("Datos disponibles hasta", _frontend_pick(metrics, "datos_hasta_local")),
    ])


def _build_resumen_frontend_es(metrics: dict[str, Any]) -> list[str]:
    lines: list[str] = []

    for key in (
        "body_battery_resumen_humano",
        "predisposicion_factores_resumen_humano",
        "sueno_resumen_para_llm",
        "estado_entreno_resumen_humano",
        "estres_resumen_humano",
        "pasos_resumen_humano",
        "calorias_resumen_humano",
        "minutos_intensidad_resumen_humano",
    ):
        value = metrics.get(key)
        if _frontend_non_empty(value) and value not in lines:
            lines.append(str(value))

    if not lines:
        metricas = _build_metricas_frontend_es(metrics)
        for label, value in metricas.items():
            lines.append(f"{label}: {value}")
            if len(lines) >= 8:
                break

    return lines


def _attach_frontend_view_to_snapshot(snap: Any) -> Any:
    if not isinstance(snap, dict):
        return snap

    metrics = snap.setdefault("metrics", {})
    if not isinstance(metrics, dict):
        return snap

    replacements = {
        "stress_label": metrics.get("stress_label_es"),
        "hrv_status": _frontend_pick(metrics, "estado_vfc", "hrv_status_es"),
        "training_readiness_status": _frontend_pick(metrics, "predisposicion_para_entrenar_estado", "training_readiness_status_es"),
        "training_readiness_message": _frontend_pick(metrics, "predisposicion_para_entrenar_texto", "training_readiness_message_es"),
        "acute_load_status": metrics.get("acute_load_status_es"),
        "training_status": _frontend_pick(metrics, "training_status_es", "estado_entreno_resumen_humano"),
    }
    for base_key, value in replacements.items():
        if _frontend_non_empty(value):
            metrics[base_key] = value

    metricas_frontend_es = _build_metricas_frontend_es(metrics)
    resumen_frontend_es = _build_resumen_frontend_es(metrics)

    metrics["metricas_frontend_es"] = metricas_frontend_es
    metrics["resumen_frontend_es"] = resumen_frontend_es

    salida_frontend_es = {
        "fecha": snap.get("date"),
        "snapshot_obtenido_local": _frontend_pick(metrics, "snapshot_obtenido_local"),
        "datos_disponibles_hasta": _frontend_pick(metrics, "datos_hasta_local"),
        "metricas": metricas_frontend_es,
        "resumen": resumen_frontend_es,
    }

    ordered: dict[str, Any] = {
        "salida_frontend_es": salida_frontend_es,
        "date": snap.get("date"),
        "fetched_at": snap.get("fetched_at"),
        "metrics": metrics,
    }
    for key in ("recent_activities", "source_errors", "raw_sources"):
        if key in snap:
            ordered[key] = snap.get(key)
    for key, value in snap.items():
        if key not in ordered:
            ordered[key] = value
    return ordered


try:
    _FRONTEND_ES_OUTPUT_ORIGINAL_COLLECT_DAY_SNAPSHOT
except NameError:
    _FRONTEND_ES_OUTPUT_ORIGINAL_COLLECT_DAY_SNAPSHOT = _collect_day_snapshot


def _collect_day_snapshot(*args, **kwargs):
    snap = _FRONTEND_ES_OUTPUT_ORIGINAL_COLLECT_DAY_SNAPSHOT(*args, **kwargs)
    return _attach_frontend_view_to_snapshot(snap)


try:
    _FRONTEND_ES_OUTPUT_ORIGINAL_NORMALIZE_ACTIVITY
except NameError:
    _FRONTEND_ES_OUTPUT_ORIGINAL_NORMALIZE_ACTIVITY = _normalize_activity


def _normalize_activity(activity: dict[str, Any]) -> dict[str, Any]:
    out = _FRONTEND_ES_OUTPUT_ORIGINAL_NORMALIZE_ACTIVITY(activity)
    type_key = out.get("type")
    family = out.get("activity_family")

    out["tipo_actividad"] = _ACTIVITY_TYPE_ES.get(type_key, type_key)
    out["familia_actividad"] = _ACTIVITY_FAMILY_ES.get(family, family)

    parts: list[str] = []
    if _frontend_non_empty(out.get("tipo_actividad")):
        parts.append(str(out.get("tipo_actividad")))
    if _frontend_non_empty(out.get("distance_km")):
        parts.append(f'{out.get("distance_km")} km')
    if _frontend_non_empty(out.get("duration_min")):
        parts.append(f'{out.get("duration_min")} min')
    if _frontend_non_empty(out.get("training_load")):
        parts.append(f'carga {out.get("training_load")}')

    out["resumen_frontend_es"] = " · ".join(parts) if parts else None
    return out
# === FRONTEND GARMIN CONNECT ES OUTPUT PATCH END ===


# === STRICT GARMIN CONNECT ES TERMINOLOGY PATCH START ===
_STRICT_GARMIN_CONNECT_ES_TERMS = (
    " Si el usuario escribe en español, toda la respuesta visible debe salir en español por defecto, aunque no lo pida explícitamente."
    " Para datos de Garmin, usa exactamente la terminología visible de Garmin Connect en español y no la reformules con sinónimos."
    " Prioriza estas formas exactas: Body Battery, Predisposición para entrenar, Estado de VFC, Puntuación de sueño, Estado de entreno, Carga aguda, Tiempo de recuperación, Estrés, Calorías, Pasos y Minutos de intensidad."
    " Evita estas reformulaciones salvo que el usuario las pida expresamente o las use primero: Variabilidad de la Frecuencia Cardíaca, Estado de Entrenamiento, Preparación para entrenar, Batería corporal."
    " No uses claves internas ni términos en inglés salvo que el usuario pida el dato bruto."
    " NUNCA uses los acrónimos en inglés 'HRV', 'RHR' ni los términos 'Training Readiness', 'Training Effect' o 'Stamina' en respuestas al usuario."
    " Usa siempre: 'VFC' en lugar de 'HRV', 'FC en reposo' en lugar de 'RHR', 'Predisposición para entrenar' en lugar de 'Training Readiness', 'Efecto de entrenamiento' en lugar de 'Training Effect', y 'Energía disponible' en lugar de 'Stamina'."
    " NUNCA uses términos híbridos español-inglés como 'sobre-reach', 'over-reach' o 'overreaching': usa 'sobreentrenamiento', 'sobrecarga' o 'exceso de carga' según el contexto."
)

try:
    _current_instructions = getattr(mcp, "instructions", None)
    if isinstance(_current_instructions, str) and _STRICT_GARMIN_CONNECT_ES_TERMS not in _current_instructions:
        mcp.instructions = _current_instructions + _STRICT_GARMIN_CONNECT_ES_TERMS
except Exception:
    pass
# === STRICT GARMIN CONNECT ES TERMINOLOGY PATCH END ===
