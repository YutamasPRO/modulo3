"""LAB 13 - AI Svc Lambda: invoca azure_client.py desde AWS Lambda.

En AWS:
  - Empaquetar las dependencias (azure-ai-textanalytics, python-dotenv) en el zip o en una Layer.
  - AZURE_ENDPOINT / AZURE_KEY desde AWS Secrets Manager (secreto JSON indicado en
    AZURE_SECRET_NAME); la Lambda necesita permiso IAM secretsmanager:GetSecretValue.
  - Si la Lambda esta en una VPC privada, necesita salida HTTPS (NAT Gateway) hacia Azure.
  - Timeout recomendado: 15-30 s (servicio externo).
"""
import json
import os

MAX_FEEDBACK = 5000


def _load_azure_secret():
    """Lee las credenciales de Secrets Manager una sola vez (arranque en frio)."""
    secret_name = os.getenv("AZURE_SECRET_NAME")
    if not secret_name or os.getenv("AZURE_KEY"):
        return  # en local se usan las variables de entorno / .env
    import boto3  # incluido en el runtime de Lambda
    secret = boto3.client("secretsmanager").get_secret_value(SecretId=secret_name)
    values = json.loads(secret["SecretString"])
    os.environ["AZURE_ENDPOINT"] = values["AZURE_ENDPOINT"]
    os.environ["AZURE_KEY"] = values["AZURE_KEY"]


_load_azure_secret()

from azure_client import (  # noqa: E402  (despues de cargar el secreto)
    analyze_sentiment,
    extract_key_phrases,
    detect_language,
)


def _response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def lambda_handler(event, context):
    try:
        # Obtener comentario recibido (API Gateway envia el body como string)
        body = (event or {}).get("body") or {}
        if isinstance(body, str):
            body = json.loads(body)

        feedback = str(body.get("feedback", ""))

        if not feedback.strip():
            return _response(400, {"error": "El comentario es obligatorio"})
        if len(feedback) > MAX_FEEDBACK:
            return _response(400, {"error": f"El comentario supera {MAX_FEEDBACK} caracteres"})

        # Procesar comentario con Azure
        sentiment = analyze_sentiment(feedback)
        phrases = extract_key_phrases(feedback)
        language = detect_language(feedback)

        # Construir respuesta (sin datos personales: no se reenvia el email)
        response = {
            "space_id": body.get("space_id"),
            "sentiment": sentiment,
            "key_phrases": phrases,
            "language": language,
        }
        return _response(200, response)

    except json.JSONDecodeError:
        return _response(400, {"error": "El body no es un JSON válido"})

    except ValueError as error:
        return _response(400, {"error": str(error)})

    except Exception as error:
        # Trazabilidad en CloudWatch; al cliente no se le exponen detalles
        request_id = getattr(context, "aws_request_id", "local")
        print(f"[{request_id}] Error en AI Service: {type(error).__name__}: {error}")
        return _response(500, {"error": "No fue posible analizar el comentario"})
