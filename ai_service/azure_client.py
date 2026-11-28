"""LAB 13 - Azure Cognitive Services: Analisis de Sentimientos.

Cliente de Azure AI Language para la plataforma de coworking.
Funciones:
  1. analyze_sentiment()   -> sentimiento general, confianza y aspectos (opinion mining)
  2. extract_aspects()     -> aspectos mencionados (internet, sillas, atencion...) y su opinion
  3. extract_key_phrases() -> frases clave del comentario
  4. detect_language()     -> idioma del comentario

AWS sigue administrando la infraestructura; esta funcion (AI Svc Lambda o el
servicio FastAPI) solo se conecta a Azure por HTTPS para procesar el texto.

Credenciales: AZURE_ENDPOINT y AZURE_KEY se leen del entorno (.env en local,
AWS Secrets Manager en Lambda). NUNCA se escriben en el codigo.
"""
import os
from typing import Dict, List, Optional

from dotenv import load_dotenv
from azure.ai.textanalytics import TextAnalyticsClient
from azure.core.credentials import AzureKeyCredential

# Carga ai_service/.env (si existe) y luego el .env del directorio actual
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
load_dotenv()

DEFAULT_LANGUAGE = "es"      # los comentarios de la plataforma son principalmente en espanol
MAX_TEXT_LENGTH = 5120       # limite de caracteres por documento de Azure AI Language

_client: Optional[TextAnalyticsClient] = None


# --------------------------------------------------
# 1. CONFIGURACION Y VALIDACION DE CREDENCIALES
# --------------------------------------------------
def azure_configured() -> bool:
    """True si hay endpoint y clave reales (no los valores ficticios del ejemplo)."""
    endpoint = os.getenv("AZURE_ENDPOINT", "")
    key = os.getenv("AZURE_KEY", "")
    return endpoint.startswith("https://") and bool(key) and "mi-recurso" not in endpoint \
        and "TU_CLAVE" not in key


def get_client() -> TextAnalyticsClient:
    """Crea (una sola vez) el cliente que se comunica con Azure.

    Se crea de forma perezosa para que el servicio pueda arrancar aunque
    todavia no se hayan configurado las credenciales.
    """
    global _client
    if _client is None:
        endpoint = os.getenv("AZURE_ENDPOINT")          # direccion del servicio
        key = os.getenv("AZURE_KEY")                    # clave privada
        if not endpoint or not key:
            raise ValueError("Faltan AZURE_ENDPOINT o AZURE_KEY en las variables de entorno")
        credential = AzureKeyCredential(key)            # clave -> credencial del SDK
        _client = TextAnalyticsClient(endpoint=endpoint, credential=credential)
    return _client


def _validate_text(text: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("El comentario es obligatorio")
    text = text.strip()
    if len(text) > MAX_TEXT_LENGTH:
        raise ValueError(f"El comentario supera el maximo de {MAX_TEXT_LENGTH} caracteres")
    return text


# --------------------------------------------------
# 2. ANALISIS DE SENTIMIENTOS
# --------------------------------------------------
def analyze_sentiment(feedback_text: str, language: str = DEFAULT_LANGUAGE) -> Dict:
    """Analiza el sentimiento de un comentario.

    Devuelve:
      sentiment  -> positive | neutral | negative | mixed
      confidence -> puntuaciones entre 0 y 1 (x100 para porcentaje)
      sentences  -> sentimiento por oracion
      aspects    -> opiniones sobre aspectos concretos
    """
    text = _validate_text(feedback_text)
    documents = [text]  # Azure recibe una LISTA de documentos, aunque sea uno

    # show_opinion_mining=True activa el analisis por aspectos (internet, atencion...)
    response = get_client().analyze_sentiment(
        documents, language=language, show_opinion_mining=True
    )
    result = response[0]

    if result.is_error:
        raise RuntimeError(f"Azure no pudo procesar el comentario: {result.error.message}")

    scores = result.confidence_scores
    return {
        "sentiment": result.sentiment,
        "confidence": {
            "positive": round(scores.positive, 4),
            "neutral": round(scores.neutral, 4),
            "negative": round(scores.negative, 4),
        },
        "sentences": [
            {
                "text": s.text,
                "sentiment": s.sentiment,
                "confidence": {
                    "positive": round(s.confidence_scores.positive, 4),
                    "neutral": round(s.confidence_scores.neutral, 4),
                    "negative": round(s.confidence_scores.negative, 4),
                },
            }
            for s in result.sentences
        ],
        "aspects": extract_aspects(result),
    }


# --------------------------------------------------
# 3. EXTRACCION DE ASPECTOS (OPINION MINING)
# --------------------------------------------------
def extract_aspects(result) -> List[Dict]:
    """Recorre las oraciones y extrae cada aspecto (target) con sus evaluaciones.

    Ej.: "La conexion a internet es excelente, pero las sillas son incomodas"
      -> [{"aspect": "conexion a internet", "sentiment": "positive", "opinions": ["excelente"]},
          {"aspect": "sillas", "sentiment": "negative", "opinions": ["incomodas"]}]
    """
    aspects = []
    for sentence in result.sentences:                       # 1. cada oracion
        for mined in sentence.mined_opinions or []:         # 2. opiniones detectadas
            target = mined.target                           # 3. aspecto mencionado
            aspects.append({
                "aspect": target.text,
                "sentiment": target.sentiment,              # 4. positivo / negativo
                "confidence": {
                    "positive": round(target.confidence_scores.positive, 4),
                    "negative": round(target.confidence_scores.negative, 4),
                },
                "opinions": [a.text for a in mined.assessments],   # 5. palabras usadas
                "opinion_details": [
                    {"text": a.text, "sentiment": a.sentiment, "is_negated": a.is_negated}
                    for a in mined.assessments
                ],
            })
    return aspects


# --------------------------------------------------
# 4. FRASES CLAVE
# --------------------------------------------------
def extract_key_phrases(text: str, language: str = DEFAULT_LANGUAGE) -> List[str]:
    """Extrae los conceptos mas importantes del comentario."""
    text = _validate_text(text)
    result = get_client().extract_key_phrases([text], language=language)[0]
    if result.is_error:
        raise RuntimeError(f"Azure no pudo extraer frases clave: {result.error.message}")
    return list(result.key_phrases)


# --------------------------------------------------
# 5. DETECCION DE IDIOMA
# --------------------------------------------------
def detect_language(text: str) -> Dict:
    """Identifica el idioma del comentario (util con usuarios de varios paises)."""
    text = _validate_text(text)
    result = get_client().detect_language([text])[0]
    if result.is_error:
        raise RuntimeError(f"Azure no pudo detectar el idioma: {result.error.message}")
    lang = result.primary_language
    return {
        "language": lang.name,
        "iso_code": lang.iso6391_name,
        "confidence": round(lang.confidence_score, 4),
    }
