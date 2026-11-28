"""LAB 12 - APIs de Inteligencia Artificial.

Cliente de OpenAI para la plataforma de coworking. Tiene tres funciones:
  1. recommend_space()            -> recomienda el mejor espacio (JSON)
  2. generate_space_description() -> redacta una descripcion comercial (texto)
  3. analyze_booking_pattern()    -> analiza patrones de reservas (JSON)

CORRECCION (seccion 8 de la guia): el codigo original declaraba funciones
`async def` pero usaba el cliente sincrono `OpenAI`. Aqui se usa
`AsyncOpenAI` y se coloca `await` delante de cada solicitud.
"""
import json
import os
from typing import Dict, List

from dotenv import load_dotenv
from openai import AsyncOpenAI

# Carga OPENAI_API_KEY desde el archivo .env (nunca se escribe en el codigo)
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
load_dotenv()

MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Cliente ASINCRONO: compatible con `async def` + `await`
# (si aun no hay clave se usa un marcador para que el servidor arranque;
#  el backend responde "Falta OPENAI_API_KEY" antes de llamar a OpenAI)
client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY") or "sin-configurar")


async def recommend_space(user_preferences: Dict, available_spaces: List[Dict]) -> Dict:
    """Recomienda el espacio de coworking mas adecuado segun las preferencias."""
    prompt = f"""
Eres un asistente experto en espacios de coworking.

Preferencias del usuario:
- Necesidad: {user_preferences.get('need', 'No especificada')}
- Horas requeridas: {user_preferences.get('hours', 2)}
- Presupuesto maximo: ${user_preferences.get('budget', 'No especificado')}
- Numero de personas: {user_preferences.get('people', 1)}
- Notas adicionales: {user_preferences.get('notes', 'Ninguna')}

Preferencias completas (JSON):
{json.dumps(user_preferences, ensure_ascii=False)}

Espacios disponibles:
{json.dumps(available_spaces, indent=2, ensure_ascii=False)}

Recomienda el mejor espacio. Considera capacidad, costo frente al presupuesto
(si hay price_per_hour, costo = price_per_hour x horas; si hay price, comparalo directo),
ubicacion, servicios requeridos (needs), proposito (purpose) y las notas del usuario.
Usa SOLO ids que existan en la lista de espacios disponibles.

Responde en JSON con este formato:
{{
  "recommended_space_id": "id del espacio",
  "confidence": 0.0,
  "reasoning": "explicacion breve",
  "alternatives": ["id1", "id2"],
  "tips": ["consejo 1", "consejo 2"]
}}
"""

    response = await client.chat.completions.create(
        model=MODEL,
        messages=[
            {
                "role": "system",
                "content": "Eres un asistente de coworking. Responde exclusivamente en JSON valido y en espanol.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.3,
        response_format={"type": "json_object"},
    )

    result = json.loads(response.choices[0].message.content)
    return result


TONES = {"profesional": "profesional y confiable", "cercano": "cercano y amigable",
         "juvenil": "juvenil, fresco y con energia", "premium": "elegante, exclusivo y sofisticado"}
AUDIENCES = {"freelancers": "freelancers", "empresas": "equipos de empresa", "estudiantes": "estudiantes",
             "nomadas": "nomadas digitales"}
CHANNELS = {"web": "la pagina web (sin emojis)", "instagram": "una publicacion de Instagram (con emojis y 3-5 hashtags al final)",
            "whatsapp": "un mensaje de WhatsApp (breve, cercano, con un emoji y una invitacion a escribir)"}
WORDS = {"corta": 40, "media": 80, "larga": 120}


async def generate_space_description(space: Dict) -> str:
    """Genera una descripcion comercial atractiva para un espacio.
    LAB 14: acepta opciones tone, audience, length, language y channel (con valores por defecto)."""
    words = WORDS.get(space.get("length"), 100)
    language = "ingles" if space.get("language") == "en" else "espanol"
    prompt = f"""
Escribe una descripcion comercial para este espacio de coworking:

Nombre: {space.get('name')}
Ubicacion: {space.get('location', 'No especificada')}
Capacidad: {space.get('capacity')} personas
Precio: ${space.get('price_per_hour', space.get('price'))}
Servicios: {', '.join(space.get('amenities', [])) or 'No especificados'}

Requisitos:
- Maximo {words} palabras
- Escrita en {language}
- Destaca los beneficios
- Tono {TONES.get(space.get('tone'), 'profesional y amigable')}
- Dirigida a {AUDIENCES.get(space.get('audience'), 'profesionales')}
- Pensada para {CHANNELS.get(space.get('channel'), 'la pagina web')}
"""

    response = await client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.7,
        max_tokens=int(words * 2.2) + 40,
    )

    return response.choices[0].message.content.strip()


async def analyze_booking_pattern(usage_data: List[Dict]) -> Dict:
    """Analiza los patrones de uso de los espacios."""
    # Nota de la guia: solo se envian los primeros 20 registros. En un
    # proyecto real convendria enviar estadisticas agregadas de TODOS.
    prompt = f"""
Analiza estos datos de uso de espacios de coworking:

{json.dumps(usage_data[:20], indent=2, ensure_ascii=False)}

Responde en JSON con este formato:
{{
  "peak_hours": ["10:00", "14:00"],
  "most_popular_space": "id del espacio",
  "underutilized_spaces": ["id"],
  "recommendations": ["recomendacion 1", "recomendacion 2"],
  "predicted_demand": "alta | media | baja"
}}
"""

    response = await client.chat.completions.create(
        model=MODEL,
        messages=[
            {
                "role": "system",
                "content": "Eres un analista de datos de coworking. Responde exclusivamente en JSON valido y en espanol.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
        response_format={"type": "json_object"},
    )

    return json.loads(response.choices[0].message.content)


async def schedule_assistant(query: str, spaces: List[Dict], bookings: List[Dict], today: str) -> Dict:
    """EXTENSION: asistente de agenda en lenguaje natural.
    Recibe la consulta del usuario, los espacios y las reservas existentes,
    y propone espacio + fecha + hora SIN cruces de horario."""
    prompt = f"""
Hoy es {today}. El coworking abre de 08:00 a 20:00 (bloques de 1 hora).

Consulta del usuario: "{query}"

Espacios:
{json.dumps(spaces, indent=2, ensure_ascii=False)}

Reservas ya ocupadas (proximos dias; start/end en horas 0-24):
{json.dumps(bookings, indent=2, ensure_ascii=False)}

Propon la mejor reserva. Reglas:
- No debe cruzarse con ninguna reserva del mismo espacio en la misma fecha.
- La capacidad del espacio debe alcanzar para las personas indicadas.
- Si el usuario menciona un dia de la semana, usa la proxima fecha que caiga en ese dia.
- "en la manana" = 08-12, "tarde" = 12-18, "noche" = 18-20.
- NO inventes espacios. Si el usuario pide algo que no existe en la lista (ej. piscina,
  auditorio), un espacio sin capacidad suficiente, un horario imposible, o la consulta no
  tiene relacion con reservar un espacio, responde con "space_id": null y explica en
  "reasoning" por que no se puede (y que espacios si existen, si aplica).

Responde en JSON con este formato:
{{
  "space_id": "ESP001",
  "date": "YYYY-MM-DD",
  "start": 9,
  "hours": 2,
  "people": 1,
  "reasoning": "explicacion breve",
  "alternatives": [{{"space_id": "ESP002", "date": "YYYY-MM-DD", "start": 14}}],
  "tips": ["consejo 1"]
}}
"""

    response = await client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": "Eres el asistente de agenda de un coworking. Responde exclusivamente en JSON valido y en espanol."},
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
        response_format={"type": "json_object"},
    )

    return json.loads(response.choices[0].message.content)
