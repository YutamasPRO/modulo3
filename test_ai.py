"""LAB 12 - Prueba de las tres funciones de IA desde consola.
Ejecutar desde la raiz del proyecto:  python test_ai.py
"""
import asyncio
import json

from ai_service.openai_client import (
    recommend_space,
    generate_space_description,
    analyze_booking_pattern,
)


def show(title, data):
    print("\n" + "=" * 60)
    print(title)
    print("=" * 60)
    print(json.dumps(data, indent=2, ensure_ascii=False) if isinstance(data, dict) else data)


async def main():
    # Datos del usuario
    preferences = {
        "need": "Sala de reuniones",
        "hours": 3,
        "budget": 150000,
        "people": 5,
        "notes": "Buena conexión a internet",
    }

    # Espacios disponibles
    spaces = [
        {"id": "ESP001", "name": "Sala Ejecutiva", "capacity": 6, "price_per_hour": 40000, "wifi": True},
        {"id": "ESP002", "name": "Oficina Privada", "capacity": 2, "price_per_hour": 25000, "wifi": True},
    ]

    # 1. Probar recomendacion
    recommendation = await recommend_space(preferences, spaces)
    show("RECOMENDACIÓN:", recommendation)

    # Validacion: el JSON no garantiza que el id exista
    ids = {s["id"] for s in spaces}
    print("¿El id recomendado existe?", recommendation.get("recommended_space_id") in ids)

    # 2. Probar descripcion
    description = await generate_space_description(spaces[0])
    show("DESCRIPCIÓN:", description)

    # 3. Probar analisis de reservas
    usage = [
        {"space_id": "ESP001", "hour": 10, "bookings": 8},
        {"space_id": "ESP001", "hour": 14, "bookings": 5},
        {"space_id": "ESP002", "hour": 10, "bookings": 1},
    ]
    analysis = await analyze_booking_pattern(usage)
    show("ANÁLISIS:", analysis)


asyncio.run(main())
