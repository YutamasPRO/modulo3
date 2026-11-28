"""ai-service (LAB 12): backend FastAPI que expone las funciones de IA,
gestiona reservas sin cruces de horario y sirve la interfaz web.
http://localhost:8004   (Swagger: /docs)

Flujo:  Navegador (index.html) -> FastAPI (este archivo) -> openai_client.py -> API de OpenAI
                               <- JSON validado          <- JSON del modelo
Si no hay OPENAI_API_KEY se usa local_fallback.py y la interfaz lo indica.
"""
import logging
import os
from datetime import date, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Dict, List, Literal, Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

try:  # funciona como paquete (ai_service.main) o con --app-dir ai_service
    from ai_service import local_fallback as local
    from ai_service import openai_client as ai
except ImportError:  # pragma: no cover
    import local_fallback as local
    import openai_client as ai

try:  # LAB 13: Azure AI Language (si falta el SDK el servicio igual arranca)
    try:
        from ai_service import azure_client as az
    except ImportError:
        import azure_client as az
except ImportError:  # pragma: no cover
    az = None

app = FastAPI(title="Coworking AI Service", version="3.0.0",
              description="LAB 12-14: OpenAI (recomendaciones, descripciones) + Azure AI Language (comentarios)")
BASE_DIR = Path(__file__).parent
OPEN, CLOSE = local.OPEN, local.CLOSE
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

# ---------------------------------------------------------------- datos
SPACES: List[Dict] = [
    {"id": "ESP001", "name": "Sala Ejecutiva", "type": "Reuniones & Pitch", "capacity": 6,
     "price_per_hour": 40000, "wifi": True, "quiet": True,
     "tagline": "Presentaciones con clientes y juntas", "amenities": ["Pantalla 4K", "WiFi 500M", "Pizarra"]},
    {"id": "ESP002", "name": "Oficina Privada", "type": "Privacidad & Focus", "capacity": 2,
     "price_per_hour": 25000, "wifi": True, "quiet": True,
     "tagline": "Trabajo individual y videollamadas", "amenities": ["Silla ergonómica", "Monitor 27\"", "Aislamiento acústico"]},
    {"id": "ESP003", "name": "Sala de Conferencias", "type": "Talleres & Workshop", "capacity": 15,
     "price_per_hour": 70000, "wifi": True, "quiet": False,
     "tagline": "Capacitaciones, eventos y equipos grandes", "amenities": ["Audio profesional", "Proyector", "Micrófonos"]},
    {"id": "ESP004", "name": "Escritorio Flex", "type": "Coworking abierto", "capacity": 1,
     "price_per_hour": 10000, "wifi": True, "quiet": False,
     "tagline": "Un puesto ágil en zona compartida", "amenities": ["WiFi", "Café incluido", "Locker"]},
    {"id": "ESP005", "name": "Cabina Silenciosa", "type": "Llamadas & Concentración", "capacity": 1,
     "price_per_hour": 15000, "wifi": False, "quiet": True,
     "tagline": "Cero ruido para llamadas importantes", "amenities": ["Insonorizada", "Luz regulable", "Toma USB-C"]},
]
SPACE_BY_ID = {s["id"]: s for s in SPACES}

_ids = count(1)
BOOKINGS: List[Dict] = []


def _seed():
    t = date.today()
    seed = [(0, "ESP001", 14, 16), (0, "ESP003", 16, 18), (0, "ESP002", 17, 19),
            (1, "ESP001", 9, 11), (2, "ESP003", 8, 12), (3, "ESP001", 10, 12),
            (3, "ESP002", 14, 16), (5, "ESP001", 8, 10), (5, "ESP004", 9, 13)]
    for d, sid, s, e in seed:
        BOOKINGS.append({"id": next(_ids), "space_id": sid, "date": (t + timedelta(days=d)).isoformat(),
                         "start": s, "end": e, "people": 2, "contact": "Reserva existente", "user": "sistema"})


_seed()

USAGE_SAMPLE: List[Dict] = [
    {"space_id": "ESP001", "hour": 9, "bookings": 6}, {"space_id": "ESP001", "hour": 10, "bookings": 8},
    {"space_id": "ESP001", "hour": 14, "bookings": 5}, {"space_id": "ESP002", "hour": 10, "bookings": 1},
    {"space_id": "ESP002", "hour": 15, "bookings": 2}, {"space_id": "ESP003", "hour": 10, "bookings": 4},
    {"space_id": "ESP003", "hour": 16, "bookings": 3}, {"space_id": "ESP004", "hour": 8, "bookings": 7},
    {"space_id": "ESP004", "hour": 10, "bookings": 9}, {"space_id": "ESP005", "hour": 11, "bookings": 0},
]


# ---------------------------------------------------------------- agenda
def _day_bookings(space_id: Optional[str], day: str) -> List[Dict]:
    return sorted([b for b in BOOKINGS if b["date"] == day and (space_id is None or b["space_id"] == space_id)],
                  key=lambda b: (b["start"], b["space_id"]))


def _min_start(day: str) -> int:
    """Hoy no se puede reservar una hora que ya empezo."""
    if day == date.today().isoformat():
        return max(OPEN, datetime.now().hour + 1)
    return OPEN


def free_starts(space_id: str, day: str, hours: int) -> List[int]:
    if day < date.today().isoformat():
        return []
    taken = _day_bookings(space_id, day)
    return [h for h in range(_min_start(day), CLOSE - hours + 1)
            if all(not (h < b["end"] and b["start"] < h + hours) for b in taken)]


def conflict(space_id: str, day: str, start: int, hours: int) -> Optional[Dict]:
    for b in _day_bookings(space_id, day):
        if start < b["end"] and b["start"] < start + hours:
            return b
    return None


# ---------------------------------------------------------------- IA o local
def ai_enabled() -> bool:
    key = os.getenv("OPENAI_API_KEY", "")
    return key.startswith("sk-") and "tu-clave" not in key


async def run_ai(ai_fn, local_fn, *args):
    """Usa OpenAI si hay clave; si no, el modo local. Devuelve (resultado, fuente)."""
    if not ai_enabled():
        return local_fn(*args), "local"
    try:
        return await ai_fn(*args), "openai"
    except Exception as exc:  # AuthenticationError, RateLimitError, JSONDecodeError...
        raise HTTPException(502, f"OpenAI respondió con error -> {type(exc).__name__}: {exc}")


def _slot_ok(space_id, day, start, hours):
    return day >= date.today().isoformat() and _min_start(day) <= start <= CLOSE - hours \
        and conflict(space_id, day, start, hours) is None


# ---------------------------------------------------------------- modelos
class Preferences(BaseModel):
    need: str = "Sala de reuniones"
    hours: int = 3
    budget: float = 150000
    people: int = 5
    notes: str = ""


class DescribeRequest(BaseModel):
    space_id: str


class AnalyzeRequest(BaseModel):
    usage: Optional[List[Dict]] = None


class AssistantRequest(BaseModel):
    query: str = Field(min_length=3, max_length=400)


class BookingIn(BaseModel):
    space_id: str
    date: str
    start: int = Field(ge=0, le=23)
    hours: int = Field(ge=1, le=12)
    people: int = Field(ge=1)
    contact: str = Field(min_length=1, max_length=120)
    user: str = Field(min_length=1, max_length=120)


# ---------------------------------------------------------------- rutas base
NO_CACHE = {"Cache-Control": "no-store, max-age=0"}  # el navegador siempre pide la ultima version


@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse((BASE_DIR / "templates" / "index.html").read_text(encoding="utf-8"), headers=NO_CACHE)


@app.get("/taller7", response_class=HTMLResponse, tags=["LAB 14 - IA"])
def taller7():
    """Interfaz del Taller 7 (LAB 13 + LAB 14)."""
    return HTMLResponse((BASE_DIR / "templates" / "taller7.html").read_text(encoding="utf-8"), headers=NO_CACHE)


@app.get("/health")
def health():
    return {"status": "healthy", "service": "ai-service", "model": ai.MODEL,
            "openai_key_configured": ai_enabled(), "mode": "openai" if ai_enabled() else "local",
            "azure_configured": azure_enabled(), "feedback_mode": "azure" if azure_enabled() else "local",
            "today": date.today().isoformat()}


@app.get("/api/spaces")
def list_spaces():
    return SPACES


# ---------------------------------------------------------------- reservas
@app.get("/api/calendar")
def calendar(start: Optional[str] = None, days: int = 7):
    d0 = date.fromisoformat(start) if start else date.today()
    out = []
    for i in range(days):
        d = d0 + timedelta(days=i)
        out.append({"date": d.isoformat(), "weekday": DIAS[d.weekday()],
                    "count": len(_day_bookings(None, d.isoformat())), "past": d < date.today()})
    return out


@app.get("/api/bookings")
def get_bookings(day: Optional[str] = None, user: Optional[str] = None):
    items = BOOKINGS
    if day:
        items = _day_bookings(None, day)
    if user:
        items = [b for b in items if b["user"] == user]
    return [{**b, "space_name": SPACE_BY_ID[b["space_id"]]["name"]} for b in
            sorted(items, key=lambda b: (b["date"], b["start"]))]


@app.get("/api/availability")
def availability(space_id: str, day: str, hours: int = 2):
    if space_id not in SPACE_BY_ID:
        raise HTTPException(404, f"Espacio {space_id} no existe")
    return {"space_id": space_id, "date": day, "hours": hours,
            "free_starts": free_starts(space_id, day, hours)}


@app.post("/api/bookings", status_code=201)
def create_booking(b: BookingIn):
    space = SPACE_BY_ID.get(b.space_id)
    if not space:
        raise HTTPException(404, f"Espacio {b.space_id} no existe")
    try:
        date.fromisoformat(b.date)
    except ValueError:
        raise HTTPException(422, "Fecha inválida (use YYYY-MM-DD)")
    if b.people > space["capacity"]:
        raise HTTPException(422, f"{space['name']} admite máximo {space['capacity']} personas")
    if b.date < date.today().isoformat() or b.start < _min_start(b.date):
        raise HTTPException(422, "No se puede reservar en una fecha u hora que ya pasó")
    if b.start < OPEN or b.start + b.hours > CLOSE:
        raise HTTPException(422, f"Horario de atención: {OPEN:02d}:00 a {CLOSE:02d}:00")
    clash = conflict(b.space_id, b.date, b.start, b.hours)
    if clash:
        raise HTTPException(409, f"Cruce de horario: {space['name']} ya está reservado "
                                 f"de {clash['start']:02d}:00 a {clash['end']:02d}:00")
    booking = {"id": next(_ids), "space_id": b.space_id, "date": b.date, "start": b.start,
               "end": b.start + b.hours, "people": b.people, "contact": b.contact, "user": b.user}
    BOOKINGS.append(booking)
    return {**booking, "space_name": space["name"], "total": space["price_per_hour"] * b.hours}


@app.delete("/api/bookings/{booking_id}")
def cancel_booking(booking_id: int, user: str):
    for b in BOOKINGS:
        if b["id"] == booking_id:
            if b["user"] != user:
                raise HTTPException(403, "Solo puedes cancelar tus propias reservas")
            BOOKINGS.remove(b)
            return {"cancelled": booking_id}
    raise HTTPException(404, "Reserva no encontrada")


# ---------------------------------------------------------------- IA
def validate_recommendation(rec: Dict, prefs: Preferences) -> Dict:
    """El modelo devuelve JSON valido, pero NO garantiza que el id exista
    ni que el espacio cumpla las condiciones. El backend lo verifica."""
    space = SPACE_BY_ID.get(str(rec.get("recommended_space_id")))
    checks = [{"check": "El id recomendado existe en el catálogo", "ok": space is not None}]
    if space:
        total = space["price_per_hour"] * prefs.hours
        checks.append({"check": f"Capacidad {space['capacity']} ≥ {prefs.people} personas",
                       "ok": space["capacity"] >= prefs.people})
        checks.append({"check": f"Costo total ${total:,.0f} ≤ presupuesto ${prefs.budget:,.0f}",
                       "ok": total <= prefs.budget})
        rec["total_cost"] = total
    rec["recommended_space"] = space
    rec["alternatives_detail"] = [SPACE_BY_ID[a] for a in rec.get("alternatives", []) if a in SPACE_BY_ID]
    rec["validation"] = checks
    rec["valid"] = all(c["ok"] for c in checks)
    return rec


@app.post("/api/recommend")
async def recommend(prefs: Preferences):
    rec, src = await run_ai(ai.recommend_space, local.recommend, prefs.model_dump(), SPACES)
    return {**validate_recommendation(rec, prefs), "source": src}


@app.post("/api/describe")
async def describe(body: DescribeRequest):
    space = SPACE_BY_ID.get(body.space_id)
    if not space:
        raise HTTPException(404, f"Espacio {body.space_id} no existe")
    text, src = await run_ai(ai.generate_space_description, local.describe, space)
    return {"space": space, "description": text, "words": len(text.split()), "source": src}


@app.get("/api/usage-sample")
def usage_sample():
    return USAGE_SAMPLE


@app.get("/api/usage-from-bookings")
def usage_from_bookings():
    agg: Dict = {}
    for b in BOOKINGS:
        for h in range(b["start"], b["end"]):
            agg[(b["space_id"], h)] = agg.get((b["space_id"], h), 0) + 1
    return [{"space_id": s, "hour": h, "bookings": n} for (s, h), n in sorted(agg.items())]


@app.post("/api/analyze")
async def analyze(body: AnalyzeRequest):
    usage = body.usage or USAGE_SAMPLE
    result, src = await run_ai(ai.analyze_booking_pattern, local.analyze, usage)
    return {"records_received": len(usage), "records_sent": min(len(usage), 20),
            "analysis": result, "source": src}


@app.post("/api/assistant")
async def assistant(body: AssistantRequest):
    """Asistente de agenda: lenguaje natural -> propuesta de reserva sin cruces."""
    today = date.today()
    horizon = [(today + timedelta(days=i)).isoformat() for i in range(14)]
    taken = [{"space_id": b["space_id"], "date": b["date"], "start": b["start"], "end": b["end"]}
             for b in BOOKINGS if b["date"] in horizon]
    today_txt = f"{DIAS[today.weekday()]} {today.isoformat()}"

    if ai_enabled():
        res, src = await run_ai(ai.schedule_assistant, None, body.query, SPACES, taken, today_txt)
    else:
        res, src = local.schedule(body.query, SPACES, today, free_starts), "local"

    # ---- validacion del backend: la IA puede proponer un horario ocupado
    sid, day = res.get("space_id"), res.get("date")
    try:
        day = date.fromisoformat(day).isoformat() if day else None
    except (TypeError, ValueError):
        day = None
    try:
        hours = max(1, min(12, int(res.get("hours") or 2)))
        people = max(1, int(res.get("people") or 1))
    except (TypeError, ValueError):
        hours, people = 2, 1
    start = res.get("start")
    try:
        start = int(str(start).split(":")[0]) if start is not None else None
    except ValueError:
        start = None
    space = SPACE_BY_ID.get(sid)
    checks, corrected = [], False
    if space and day and start is not None:
        checks.append({"check": "El espacio existe en el catálogo", "ok": True})
        checks.append({"check": f"Capacidad {space['capacity']} ≥ {people} personas", "ok": space["capacity"] >= people})
        free = _slot_ok(sid, day, start, hours)
        if not free:  # corregir con la franja libre mas cercana del mismo dia
            opts = free_starts(sid, day, hours)
            if opts:
                new = min(opts, key=lambda h: abs(h - start))
                checks.append({"check": f"{start:02d}:00 estaba ocupado o no válido → corregido a {new:02d}:00", "ok": True})
                start, corrected = new, True
            else:
                checks.append({"check": f"Sin franjas libres de {hours} h ese día", "ok": False})
        else:
            checks.append({"check": f"Sin cruces de horario el {day} de {start:02d}:00 a {start + hours:02d}:00", "ok": True})
    else:
        checks.append({"check": "La propuesta tiene espacio, fecha y hora válidos", "ok": False})

    alts = []
    for a in res.get("alternatives", []) or []:
        try:
            a_start = int(str(a.get("start")).split(":")[0])
        except (TypeError, ValueError):
            continue
        if a.get("space_id") in SPACE_BY_ID and a.get("date") and _slot_ok(a["space_id"], a["date"], a_start, hours):
            alts.append({**a, "start": a_start, "space_name": SPACE_BY_ID[a["space_id"]]["name"]})

    return {
        "source": src, "query": body.query, "space": space, "date": day, "start": start,
        "hours": hours, "people": people, "reasoning": res.get("reasoning", ""),
        "tips": res.get("tips", []), "alternatives": alts, "validation": checks, "corrected": corrected,
        "valid": bool(space) and all(c["ok"] for c in checks),
        "weekday": DIAS[date.fromisoformat(day).weekday()] if day else None,
        "total": space["price_per_hour"] * hours if space else None,
    }


# ==================================================================
# LAB 14 - ENDPOINT DE IA INTEGRADO (OpenAI + Azure AI Language)
# main.py es la puerta de entrada: recibe y valida la solicitud y
# delega el trabajo en openai_client.py y azure_client.py.
# ==================================================================

# --------------------------------------------------
# 1. CONFIGURACIÓN DE LA APLICACIÓN
# --------------------------------------------------
logger = logging.getLogger("ai-service")


def azure_enabled() -> bool:
    return az is not None and az.azure_configured()


# --------------------------------------------------
# 2. MODELOS DE DATOS
# --------------------------------------------------
class RecommendationRequest(BaseModel):
    user_preferences: Dict = Field(..., description="Preferencias: budget, location, capacity, internet...")
    available_spaces: List[Dict] = Field(..., min_length=1, max_length=50,
                                         description="Espacios entre los que se recomienda")


class FeedbackRequest(BaseModel):
    text: str = Field(..., min_length=3, max_length=5000, description="Comentario del usuario")
    user_email: Optional[str] = Field(None, description="Opcional. NO se envía a Azure")
    space_id: Optional[str] = None


class SpaceDescriptionRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    location: Optional[str] = None
    capacity: int = Field(..., ge=1, le=500)
    price: Optional[float] = Field(None, ge=0)
    amenities: List[str] = Field(default_factory=list, max_length=20)
    # Opciones de redacción (todas opcionales, con valor por defecto)
    tone: Literal["profesional", "cercano", "juvenil", "premium"] = "profesional"
    audience: Literal["freelancers", "empresas", "estudiantes", "nomadas"] = "freelancers"
    length: Literal["corta", "media", "larga"] = "media"
    language: Literal["es", "en"] = "es"
    channel: Literal["web", "instagram", "whatsapp"] = "web"


# --------------------------------------------------
# 3. ENDPOINT DE RECOMENDACIONES
# --------------------------------------------------
@app.post("/ai/recommend", tags=["LAB 14 - IA"])
async def ai_recommend(request: RecommendationRequest):
    """Recomienda el espacio más adecuado según las preferencias (OpenAI).

    Además, el backend compara TODOS los espacios contra cada criterio (`ranking`)
    para verificar la recomendación: la IA sugiere, el backend comprueba.
    """
    prefs, spaces = request.user_preferences, request.available_spaces
    ranking = local.rank_spaces(prefs, spaces)
    if ai_enabled():
        try:
            rec = await ai.recommend_space(prefs, spaces)
            src = "openai"
        except Exception:
            logger.exception("Error en OpenAI /ai/recommend")
            raise HTTPException(500, "No fue posible generar la recomendación")
    else:
        rec, src = local.recommend_ranked(prefs, ranking), "local"

    ids = {str(s.get("id")) for s in spaces}
    rec_id = str(rec.get("recommended_space_id"))
    checked = next((r for r in ranking if str(r["id"]) == rec_id), None)
    return {
        "recommendation": rec,
        "recommended_space": next((s for s in spaces if str(s.get("id")) == rec_id), None),
        "valid_id": rec_id in ids,  # el modelo no garantiza que el id exista
        "meets_all_criteria": bool(checked and checked["meets_all"]),
        "suggestions": local.suggestions(prefs, ranking),  # que cambiar si nada cumple todo
        "ranking": ranking,
        "source": src,
    }


# --------------------------------------------------
# 4. ENDPOINT DE ANÁLISIS DE SENTIMIENTOS
# --------------------------------------------------
@app.post("/ai/analyze-feedback", tags=["LAB 14 - IA"])
def ai_analyze_feedback(request: FeedbackRequest):
    """Analiza un comentario con Azure AI Language (sentimiento + aspectos + frases clave).

    Es `def` (no `async def`) porque el cliente de Azure es SÍNCRONO: FastAPI lo
    ejecuta en su grupo de hilos y no bloquea el bucle de eventos.
    El correo del usuario NO se envía a Azure (dato personal).
    """
    if not request.text.strip():
        raise HTTPException(422, "El comentario es obligatorio")
    if azure_enabled():
        try:
            sentiment = az.analyze_sentiment(request.text)
            key_phrases = az.extract_key_phrases(request.text)
            src = "azure"
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except Exception:
            logger.exception("Error en Azure /ai/analyze-feedback")
            raise HTTPException(500, "No fue posible analizar el comentario")
    else:
        sentiment, key_phrases, src = local.analyze_feedback(request.text), local.key_phrases(request.text), "local"

    return {
        "space_id": request.space_id,
        "sentiment": sentiment,
        "key_phrases": key_phrases,
        "source": src,
    }


# --------------------------------------------------
# 5. ENDPOINT DE GENERACIÓN DE DESCRIPCIONES
# --------------------------------------------------
@app.post("/ai/generate-description", tags=["LAB 14 - IA"])
async def ai_generate_description(space: SpaceDescriptionRequest):
    """Genera una descripción comercial del espacio (OpenAI)."""
    data = space.model_dump()  # en Pydantic 1 sería space.dict()
    if ai_enabled():
        try:
            text, src = await ai.generate_space_description(data), "openai"
        except Exception:
            logger.exception("Error en OpenAI /ai/generate-description")
            raise HTTPException(500, "No fue posible generar la descripción")
    else:
        text, src = local.describe_options(data), "local"
    options = {k: data[k] for k in ("tone", "audience", "length", "language", "channel")}
    words = len([w for w in text.split() if not w.startswith("#")])  # los hashtags no cuentan
    return {"name": space.name, "description": text, "words": words,
            "word_limit": local.WORD_LIMITS[space.length], "options": options, "source": src}


# --------------------------------------------------
# 6. ENDPOINT DE SALUD  -> ver /health (arriba). Solo confirma que FastAPI
#    está activo; indica si hay credenciales, no si Azure/OpenAI responden.
# --------------------------------------------------


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8004")))
