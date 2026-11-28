"""Modo local (sin OpenAI): reglas simples para que la interfaz funcione
cuando no hay OPENAI_API_KEY. La interfaz lo marca como "Modo local".
NO es inteligencia artificial: es un respaldo determinista."""
import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional

OPEN, CLOSE = 8, 20
WEEKDAYS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
SPACE_WORDS = {
    "ESP001": ["ejecutiva"],
    "ESP002": ["oficina", "privada"],
    "ESP003": ["conferencia", "conferencias", "taller", "workshop", "evento"],
    "ESP004": ["escritorio", "flex"],
    "ESP005": ["cabina", "silencio", "silenciosa", "concentr", "llamada"],
}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def parse_query(query: str, today: date) -> Dict:
    q = _norm(query)
    space_ids = [sid for sid, words in SPACE_WORDS.items() if any(w in q for w in words)]
    people = re.search(r"(\d+)\s*(personas|pers|people)", q)
    hours = re.search(r"(\d+)\s*(h\b|hr|hora)", q)

    # periodo del dia ("en la manana" = franja; "manana" sola = dia siguiente)
    period = None
    if re.search(r"(la|por la|en la)\s+manana", q):
        period = (OPEN, 12)
    elif "tarde" in q:
        period = (12, 18)
    elif "noche" in q:
        period = (18, CLOSE)

    days: List[date] = []
    if "pasado manana" in q:
        days.append(today + timedelta(days=2))
    elif re.search(r"(?<!la )(?<!por la )(?<!en la )\bmanana\b", q):
        days.append(today + timedelta(days=1))
    if "hoy" in q:
        days.append(today)
    for i, name in enumerate(WEEKDAYS):
        if name in q:
            delta = (i - today.weekday()) % 7 or 7
            days.append(today + timedelta(days=delta))

    return {
        "space_ids": space_ids,
        "people": int(people.group(1)) if people else 1,
        "hours": int(hours.group(1)) if hours else 2,
        "period": period,
        "days": sorted(set(days)),
    }


# Palabras que indican que la consulta es sobre reservar un espacio de trabajo
GENERIC = ["sala", "espacio", "reunion", "oficina", "escritorio", "trabaj", "reserv", "puesto",
           "equipo", "persona", "agendar", "agenda", "lugar", "sitio", "junta", "cliente", "estudiar"]
# Cosas que el coworking NO ofrece
# (se comparan como palabras completas, con plural opcional: "cama" -> "cama", "camas")
NOT_OFFERED = ["piscina", "gimnasio", "gym", "parqueadero", "parqueo", "garaje", "cocina", "auditorio",
               "restaurante", "comida", "almuerzo", "bar", "discoteca", "fiesta", "terraza", "habitacion",
               "cama", "hotel", "hospedaje", "dormir", "dormitorio", "estudio de grabacion", "laboratorio",
               "cancha", "spa", "sauna", "jacuzzi", "bano turco", "masaje", "mascota", "guarderia",
               "carro", "moto", "bicicleta", "casa", "apartamento", "tienda", "ropa", "comprar", "vender"]


def _has_word(word: str, text: str) -> bool:
    return re.search(rf"\b{re.escape(word)}(s|es)?\b", text) is not None


def _no_match(reason: str, p: Dict, suggestions: List[Dict] = ()) -> Dict:
    return {"space_id": None, "found": False, "reasoning": reason, "tips": [],
            "alternatives": list(suggestions), "hours": p["hours"], "people": p["people"]}


def schedule(query: str, spaces: List[Dict], today: date, free_starts: Callable) -> Dict:
    p = parse_query(query, today)
    q = _norm(query)
    by_id = {s["id"]: s for s in spaces}
    names = ", ".join(s["name"] for s in spaces)
    max_cap = max(s["capacity"] for s in spaces)

    # 1) piden algo que no existe en el coworking
    missing = [w for w in NOT_OFFERED if _has_word(w, q)]
    if missing:
        return _no_match(f"Lo sentimos, no ofrecemos \"{missing[0]}\". Este coworking solo alquila espacios "
                         f"de trabajo: {names}.", p)
    # 2) la consulta no tiene nada que ver con reservar un espacio
    if not p["space_ids"] and not any(w in q for w in GENERIC) and not p["days"] and not re.search(r"\d", q):
        return _no_match("No entendí qué espacio necesitas. Prueba algo como "
                         "\"Sala Ejecutiva 2h el jueves en la mañana\". "
                         f"Espacios disponibles: {names}.", p)
    # 3) limites que ningun espacio puede cumplir
    if p["people"] > max_cap:
        return _no_match(f"No hay ningún espacio para {p['people']} personas: el más grande "
                         f"admite {max_cap}.", p)
    if p["hours"] > CLOSE - OPEN:
        return _no_match(f"El coworking abre de {OPEN:02d}:00 a {CLOSE:02d}:00; no se pueden reservar "
                         f"{p['hours']} horas seguidas.", p)

    if p["space_ids"]:
        candidates = [by_id[i] for i in p["space_ids"] if by_id[i]["capacity"] >= p["people"]]
        if not candidates:  # pidio un espacio concreto pero no cabe la gente: no lo cambiamos en silencio
            asked = by_id[p["space_ids"][0]]
            fits = [s["name"] for s in spaces if s["capacity"] >= p["people"]]
            return _no_match(f"{asked['name']} admite máximo {asked['capacity']} personas y pediste "
                             f"{p['people']}. Espacios que sí sirven: {', '.join(fits)}.", p)
    else:
        candidates = sorted([s for s in spaces if s["capacity"] >= p["people"]],
                            key=lambda s: (s["capacity"], s["price_per_hour"]))

    # 4) caracteristicas pedidas (proyector, wifi, silencio...): el espacio debe tenerlas
    feats = {w: (lambda s, w=w: w in _norm(" ".join(s.get("amenities", []))))
             for w in ["proyector", "pantalla", "pizarra", "monitor", "microfono", "audio",
                       "cafe", "locker", "insonoriz", "ergonomic"] if w in q}
    if "internet" in q or "wifi" in q:
        feats["wifi"] = lambda s: s.get("wifi")
    if "tranquil" in q or "silenc" in q:
        feats["tranquilidad"] = lambda s: s.get("quiet")
    if feats:
        ok = [s for s in candidates if all(f(s) for f in feats.values())]
        if not ok:
            label = ", ".join(feats)
            have = [s["name"] for s in spaces if all(f(s) for f in feats.values()) and s["capacity"] >= p["people"]]
            return _no_match(f"No hay un espacio de los que pediste que tenga: {label}."
                             + (f" Espacios que sí lo tienen: {', '.join(have)}." if have else ""), p)
        candidates = ok
    days = p["days"] or [today + timedelta(days=d) for d in range(14)]
    lo, hi = p["period"] or (OPEN, CLOSE)

    options = []
    for d in days:
        for s in candidates:
            for h in free_starts(s["id"], d.isoformat(), p["hours"]):
                if lo <= h and h + p["hours"] <= max(hi, lo + p["hours"]):
                    options.append({"space_id": s["id"], "date": d.isoformat(), "start": h})
    if not options:
        return _no_match("Ese espacio está ocupado o no tiene una franja libre que cumpla todas las "
                         "condiciones. Prueba otro día, otra franja horaria o menos horas.", p)

    best = options[0]
    s = by_id[best["space_id"]]
    seen, alts = {best["space_id"] + best["date"]}, []
    for o in options[1:]:
        key = o["space_id"] + o["date"]
        if key not in seen:
            seen.add(key)
            alts.append(o)
        if len(alts) == 3:
            break
    return {
        **best, "hours": p["hours"], "people": p["people"],
        "reasoning": f"{s['name']} tiene capacidad para {s['capacity']} personas y está libre "
                     f"{best['date']} desde las {best['start']:02d}:00 durante {p['hours']} h, "
                     f"sin cruzarse con otras reservas.",
        "alternatives": alts,
        "tips": ["Confirma la reserva pronto: los horarios de la mañana se llenan primero."],
    }


def recommend(prefs: Dict, spaces: List[Dict]) -> Dict:
    notes = _norm(prefs.get("notes", "") + " " + prefs.get("need", ""))
    hours, budget, people = prefs.get("hours", 2), prefs.get("budget", 0), prefs.get("people", 1)

    def score(s):
        sc = 0
        sc += 50 if s["capacity"] >= people else -100
        sc += 30 if s["price_per_hour"] * hours <= budget else -50
        sc += 10 if ("internet" in notes or "wifi" in notes) and s.get("wifi") else 0
        sc += 10 if ("tranquil" in notes or "silenc" in notes) and s.get("quiet") else 0
        sc -= s["capacity"] - people if s["capacity"] >= people else 0  # evitar sobredimensionar
        return sc

    ranked = sorted(spaces, key=score, reverse=True)
    best = ranked[0]
    fits = best["capacity"] >= people and best["price_per_hour"] * hours <= budget
    reason = (f"{best['name']} cubre {people} personas (capacidad {best['capacity']}) y cuesta "
              f"${best['price_per_hour'] * hours:,.0f} por {hours} h.")
    if not fits:
        reason = ("Ningún espacio cumple todas tus condiciones (capacidad y presupuesto). "
                  f"El más cercano es {best['name']}: " + reason)
    return {
        "recommended_space_id": best["id"],
        "confidence": 0.6 if fits else 0.2,
        "reasoning": reason,
        "alternatives": [s["id"] for s in ranked[1:3]],
        "tips": ["Configura la API key de OpenAI para obtener una recomendación real con IA."],
    }


def describe(space: Dict) -> str:
    return (f"{space['name']} es un espacio pensado para trabajar con comodidad y enfoque. "
            f"Tiene capacidad para {space['capacity']} persona(s) y cuesta "
            f"${space['price_per_hour']:,.0f} por hora. (Texto de plantilla: con la API key de "
            f"OpenAI esta descripción la redacta la IA.)")


def analyze(usage: List[Dict]) -> Dict:
    by_space, by_hour = defaultdict(int), defaultdict(int)
    for u in usage:
        by_space[u["space_id"]] += u.get("bookings", 0)
        by_hour[u["hour"]] += u.get("bookings", 0)
    top_hours = sorted(by_hour, key=by_hour.get, reverse=True)[:2]
    total = sum(by_space.values())
    return {
        "peak_hours": [f"{h:02d}:00" for h in top_hours],
        "most_popular_space": max(by_space, key=by_space.get) if by_space else None,
        "underutilized_spaces": [s for s, v in by_space.items() if v <= 1],
        "recommendations": ["Ofrece descuentos en los espacios subutilizados.",
                            "Refuerza la disponibilidad en las horas pico."],
        "predicted_demand": "alta" if total > 30 else "media" if total > 10 else "baja",
    }


# ---------------------------------------------------------------- LAB 13/14 (sin Azure)
POSITIVE_WORDS = ["excelente", "rapid", "comod", "buen", "bonit", "agradable", "limpi", "amable",
                  "genial", "perfect", "moderno", "tranquil", "recomend", "encant", "increible"]
NEGATIVE_WORDS = ["lent", "incomod", "mal", "sucio", "ruid", "caro", "pesim", "terrible",
                  "horrible", "frio", "deficien", "demor", "falla", "problema", "nunca"]
ASPECT_WORDS = {
    "conexión a internet": ["internet", "wifi", "conexion", "red"],
    "atención al cliente": ["atencion", "personal", "servicio", "recepcion"],
    "instalaciones": ["instalaciones", "espacio", "sala", "oficina"],
    "mobiliario": ["silla", "escritorio", "mesa"],
    "precio": ["precio", "costo", "tarifa"],
    "limpieza": ["limpieza", "bano", "aseo"],
    "ruido": ["ruido", "silencio"],
}


def _polarity(fragment: str) -> int:
    tokens = fragment.split()
    pos = sum(any(t.startswith(w) for w in POSITIVE_WORDS) for t in tokens)
    neg = sum(any(t.startswith(w) for w in NEGATIVE_WORDS) for t in tokens)
    if re.search(r"\bno\s+(es|son|esta|estan|hay|tiene)?\s*\w*", fragment) and pos > neg:
        pos, neg = neg, pos  # negacion simple: "no es comodo"
    return (pos > neg) - (neg > pos)


def analyze_feedback(text: str) -> Dict:
    """Mismo formato que azure_client.analyze_sentiment, con reglas simples (NO es IA)."""
    q = _norm(text)
    fragments = [f.strip() for f in re.split(r"[.;!?,]|\s+pero\s+|\s+aunque\s+|\s+y\s+", q) if f.strip()]
    labels = {1: "positive", 0: "neutral", -1: "negative"}
    aspects, pols = [], []
    for frag in fragments:
        p = _polarity(frag)
        pols.append(p)
        for aspect, words in ASPECT_WORDS.items():
            if any(w in frag for w in words) and p != 0:
                stems = POSITIVE_WORDS if p > 0 else NEGATIVE_WORDS
                opinions = [t for t in frag.split() if any(t.startswith(st) for st in stems)]
                aspects.append({"aspect": aspect, "sentiment": labels[p], "opinions": opinions})
                break
    npos, nneg = pols.count(1), pols.count(-1)
    total = max(1, npos + nneg + pols.count(0))
    overall = "mixed" if npos and nneg else "positive" if npos else "negative" if nneg else "neutral"
    conf = {"positive": round(npos / total, 2), "neutral": round(pols.count(0) / total, 2),
            "negative": round(nneg / total, 2)}
    return {"sentiment": overall, "confidence": conf, "aspects": aspects}


def key_phrases(text: str) -> List[str]:
    q = _norm(text)
    found = [a for a, words in ASPECT_WORDS.items() if any(w in q for w in words)]
    return found or [w for w in re.findall(r"[a-z]{6,}", q)[:5]]


# ---------------------------------------------------------------- LAB 14: recomendacion por criterios
PURPOSE_TIPS = {
    "reunion": "Reserva 15 minutos extra para preparar la sala y probar la pantalla o el proyector.",
    "individual": "Si trabajas solo, un puesto más pequeño suele ser más económico y silencioso.",
    "capacitacion": "Confirma que haya proyector y sillas suficientes para todos los asistentes.",
    "llamadas": "Para llamadas importantes prioriza un espacio silencioso o insonorizado.",
    "evento": "Revisa con anticipación la capacidad máxima y los servicios de cafetería.",
}


def rank_spaces(prefs: Dict, spaces: List[Dict]) -> List[Dict]:
    """Evalua TODOS los espacios contra las preferencias. Es la validacion del backend:
    se usa tanto con OpenAI (para verificar) como en modo local (para recomendar)."""
    budget = prefs.get("budget")
    people = prefs.get("capacity") or prefs.get("people") or 1
    location = _norm(str(prefs.get("location") or ""))
    needs = [n for n in prefs.get("needs", []) if n]
    ranked = []
    for s in spaces:
        price = s.get("price", s.get("price_per_hour"))
        amen = _norm(" ".join(s.get("amenities", [])))
        checks = []
        if budget:
            ok = price is not None and price <= budget
            detail = f"${price:,.0f} {'≤' if ok else '>'} ${budget:,.0f}" if price is not None else "sin precio"
            checks.append({"criterion": "Presupuesto", "ok": ok, "detail": detail})
        cap = s.get("capacity", 0)
        checks.append({"criterion": "Capacidad", "ok": cap >= people, "detail": f"{cap} para {people} personas"})
        if location and location not in ("cualquiera", "cualquier") and s.get("location"):
            ok = location in _norm(str(s.get("location", "")))
            checks.append({"criterion": "Ubicación", "ok": ok, "detail": s.get("location") or "sin ubicación"})
        if prefs.get("internet"):
            ok = bool(s.get("internet", s.get("wifi"))) or "internet" in amen or "wifi" in amen
            checks.append({"criterion": "Internet", "ok": ok, "detail": "sí" if ok else "no"})
        for n in needs:
            ok = _norm(n) in amen
            checks.append({"criterion": n, "ok": ok, "detail": "incluido" if ok else "no incluido"})
        met = sum(c["ok"] for c in checks)
        score = round(100 * met / max(1, len(checks)))
        waste = max(0, cap - people)  # evitar recomendar un espacio sobredimensionado
        # Orden: primero los requisitos "duros" (capacidad, ubicacion, internet y servicios
        # obligatorios); el presupuesto pesa menos porque se puede ajustar.
        hard_fails = sum(not c["ok"] for c in checks if c["criterion"] != "Presupuesto")
        budget_fail = any(not c["ok"] for c in checks if c["criterion"] == "Presupuesto")
        ranked.append({"id": s.get("id"), "name": s.get("name"), "price": price, "capacity": cap,
                       "location": s.get("location"), "score": score,
                       "meets_all": met == len(checks), "checks": checks,
                       "_key": (hard_fails, budget_fail, waste, price if price is not None else 1e18)})
    ranked.sort(key=lambda r: r["_key"])
    for r in ranked:
        r.pop("_key")
    return ranked


def recommend_ranked(prefs: Dict, ranking: List[Dict]) -> Dict:
    """Recomendacion del modo local a partir de la comparacion por criterios."""
    best = ranking[0]
    ok = [c["criterion"].lower() for c in best["checks"] if c["ok"]]
    fail = [c["criterion"].lower() for c in best["checks"] if not c["ok"]]
    if best["meets_all"]:
        price = f" y tiene el precio más conveniente (${best['price']:,.0f})" if best["price"] is not None else ""
        reason = (f"{best['name']} cumple todos tus criterios ({', '.join(ok)}). "
                  f"Entre los que cumplen, es el que mejor se ajusta a tu grupo{price}.")
    else:
        reason = (f"Ningún espacio cumple todo. {best['name']} es el más cercano: cumple "
                  f"{', '.join(ok) or 'pocos criterios'}, pero no {', '.join(fail)}.")
    tips = []
    if PURPOSE_TIPS.get(prefs.get("purpose")):
        tips.append(PURPOSE_TIPS[prefs["purpose"]])
    if prefs.get("budget") and best["price"] is not None and best["price"] <= prefs["budget"]:
        tips.append(f"Te sobran ${prefs['budget'] - best['price']:,.0f} del presupuesto para servicios adicionales.")
    return {
        "recommended_space_id": best["id"],
        "confidence": round(best["score"] / 100 * (0.9 if best["meets_all"] else 0.5), 2),
        "reasoning": reason,
        "alternatives": [r["id"] for r in ranking[1:3]],
        "tips": tips or ["Reserva con anticipación en horas pico."],
    }


def suggestions(prefs: Dict, ranking: List[Dict]) -> List[str]:
    """Si ningun espacio cumple todo, dice QUE cambiar para conseguir uno que si cumpla:
    busca espacios a los que solo les falla un criterio."""
    if not ranking or ranking[0]["meets_all"]:
        return []
    out = []
    for r in ranking:
        fails = [c["criterion"] for c in r["checks"] if not c["ok"]]
        if len(fails) != 1:
            continue
        f = fails[0]
        if f == "Presupuesto":
            out.append(f"Si subes el presupuesto a ${r['price']:,.0f}, {r['name']} cumple todo.")
        elif f == "Ubicación":
            out.append(f"Si aceptas {r['location']}, {r['name']} cumple todo (${r['price']:,.0f}).")
        elif f == "Capacidad":
            out.append(f"Si son máximo {r['capacity']} personas, {r['name']} cumple todo.")
        elif f == "Internet":
            out.append(f"Si no necesitas internet, {r['name']} cumple todo.")
        else:
            out.append(f"Si quitas «{f}» de los servicios obligatorios, {r['name']} cumple todo.")
        if len(out) == 3:
            break
    return out or ["Ningún espacio está a un solo cambio de cumplir: prueba ajustar varios criterios a la vez."]


# ---------------------------------------------------------------- LAB 14: descripciones con opciones
WORD_LIMITS = {"corta": 40, "media": 80, "larga": 120}

_TXT = {
    "es": {
        "open": {"profesional": "{name} es un espacio de trabajo diseñado para la productividad{loc}.",
                 "cercano": "¿Buscas un lugar cómodo para trabajar{loc}? {name} es para ti.",
                 "juvenil": "¡Dile adiós al trabajo aburrido! {name} es el spot ideal para crear{loc}.",
                 "premium": "{name} redefine la experiencia de trabajo{loc} con un ambiente exclusivo y sofisticado."},
        "cap": "Tiene capacidad para {cap} personas",
        "amen": " y cuenta con {amen}",
        "aud": {"freelancers": "Perfecto para freelancers que necesitan concentración y flexibilidad.",
                "empresas": "Ideal para equipos de empresa que necesitan reunirse y presentar a clientes.",
                "estudiantes": "Una gran opción para estudiantes que preparan proyectos y trabajos en grupo.",
                "nomadas": "Pensado para nómadas digitales que necesitan buena conexión y un ambiente agradable."},
        "extra": ["El ambiente es tranquilo, iluminado y fácil de adaptar a tu forma de trabajar.",
                  "Su ubicación facilita llegar rápido y concentrarte en lo que importa."],
        "price": "Desde ${price} COP.",
        "cta": {"web": "Reserva hoy y empieza a trabajar mejor.",
                "instagram": "📍 Reserva por mensaje directo y ven a conocerlo ✨",
                "whatsapp": "Escríbenos por WhatsApp y te ayudamos con tu reserva 👋"},
    },
    "en": {
        "open": {"profesional": "{name} is a workspace designed for productivity{loc}.",
                 "cercano": "Looking for a comfortable place to work{loc}? {name} is for you.",
                 "juvenil": "Say goodbye to boring work! {name} is the perfect spot to create{loc}.",
                 "premium": "{name} redefines the work experience{loc} with an exclusive, sophisticated setting."},
        "cap": "It fits {cap} people",
        "amen": " and offers {amen}",
        "aud": {"freelancers": "Perfect for freelancers who need focus and flexibility.",
                "empresas": "Ideal for company teams that meet and present to clients.",
                "estudiantes": "A great option for students working on group projects.",
                "nomadas": "Built for digital nomads who need fast internet and a pleasant setting."},
        "extra": ["The atmosphere is quiet, bright and easy to adapt to the way you work.",
                  "Its location makes it easy to arrive quickly and focus on what matters."],
        "price": "From ${price} COP.",
        "cta": {"web": "Book today and start working better.",
                "instagram": "📍 Book via DM and come visit us ✨",
                "whatsapp": "Message us on WhatsApp and we will help you book 👋"},
    },
}


def describe_options(d: Dict) -> str:
    """Plantilla (NO es IA) que cambia segun tono, publico, extension, idioma y canal."""
    lang = d.get("language") if d.get("language") in _TXT else "es"
    t = _TXT[lang]
    loc = ((" en " if lang == "es" else " in ") + d["location"]) if d.get("location") else ""
    amen = ", ".join(a.lower() if lang == "es" else a for a in d.get("amenities", [])[:5])
    parts = [t["open"].get(d.get("tone"), t["open"]["profesional"]).format(name=d["name"], loc=loc),
             t["cap"].format(cap=d["capacity"]) + (t["amen"].format(amen=amen) if amen else "") + "."]
    length = d.get("length", "media")
    if length != "corta":
        parts.append(t["aud"].get(d.get("audience"), t["aud"]["freelancers"]))
    if length == "larga":
        parts.extend(t["extra"])
    if d.get("price"):
        parts.append(t["price"].format(price=f"{d['price']:,.0f}".replace(",", ".")))
    parts.append(t["cta"].get(d.get("channel"), t["cta"]["web"]))
    text = " ".join(parts)
    if d.get("channel") == "instagram":
        tags = ["#Coworking", "#TrabajoRemoto" if lang == "es" else "#RemoteWork"]
        if d.get("location"):
            city = re.sub(r"[^A-Za-z0-9]", "", _norm(d["location"].split(",")[0]).title())
            if city:
                tags.append("#" + city)
        text += "\n\n" + " ".join(tags)
    return text
