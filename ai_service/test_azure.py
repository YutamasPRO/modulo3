"""LAB 13 - Prueba local de azure_client.py (antes de conectarlo con AWS).
Ejecutar dentro de ai_service:   python test_azure.py
Requiere AZURE_ENDPOINT y AZURE_KEY en ai_service/.env
"""
import json

from azure_client import (
    analyze_sentiment,
    extract_key_phrases,
    detect_language,
    azure_configured,
)

if not azure_configured():
    raise SystemExit("[!] Configura AZURE_ENDPOINT y AZURE_KEY en ai_service/.env (ver .env.example)")

# Comentario de prueba
feedback = """
El espacio de coworking es excelente.
La conexión a internet es muy rápida,
pero las sillas son incómodas y la atención
del personal es demasiado lenta.
"""

# 1. Analizar sentimiento
sentiment = analyze_sentiment(feedback)

print("\n--- ANÁLISIS DE SENTIMIENTOS ---")
print(json.dumps(sentiment, indent=2, ensure_ascii=False))
print("\nConfianza en porcentaje:",
      {k: f"{v * 100:.1f}%" for k, v in sentiment["confidence"].items()})

# 2. Extraer frases clave
phrases = extract_key_phrases(feedback)

print("\n--- FRASES CLAVE ---")
print(phrases)

# 3. Detectar idioma
language = detect_language(feedback)

print("\n--- IDIOMA DETECTADO ---")
print(language)
