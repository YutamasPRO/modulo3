# LAB 13 – Azure AI Language (Análisis de Sentimientos) · LAB 14 – Endpoint de IA integrado (FastAPI)

## 1. Objetivo
- **LAB 13:** conectar el `ai-service` (que corre en AWS) con **Azure AI Language** para interpretar los
  comentarios de los usuarios: sentimiento, confianza, aspectos, frases clave e idioma.
- **LAB 14:** exponer todas las funciones de IA (OpenAI + Azure) mediante **endpoints HTTP con FastAPI**,
  para que el resto de la plataforma las use sin conocer cómo funcionan los modelos por dentro.

## 2. Arquitectura

```
Usuario ──► orders-service / comentarios
                    │ HTTP (JSON)
                    ▼
        API Gateway ──► AI Svc Lambda / ai-service (FastAPI, main.py)
                    │                         │
     openai_client.py (async)        azure_client.py (síncrono)
                    │ HTTPS                   │ HTTPS
                    ▼                         ▼
            API de OpenAI             Azure AI Language
     (recomendar / describir)   (sentimiento, aspectos, frases, idioma)
```

AWS **no se migra**: sigue administrando los servicios. Azure solo procesa el lenguaje natural por HTTPS.

## 3. Estructura

```
modulo3/
├── ai_service/
│   ├── main.py              ← LAB 12 + LAB 14: puerta de entrada (rutas /ai/* y /health)
│   ├── openai_client.py     ← LAB 12: recomendaciones y descripciones (AsyncOpenAI)
│   ├── azure_client.py      ← LAB 13: cliente de Azure AI Language
│   ├── lambda_function.py   ← LAB 13: handler de AWS Lambda que usa azure_client.py
│   ├── test_azure.py        ← LAB 13: prueba local
│   ├── local_fallback.py    ← respaldo sin claves (reglas, NO es IA)
│   ├── requirements.txt
│   ├── .env.example
│   └── .env                 ← claves reales (en .gitignore, NO se sube)
└── iniciar_lab14.bat        ← instala dependencias y arranca en :8000
```

| Archivo | Responsabilidad |
|---|---|
| `main.py` | Recibe y valida solicitudes; **delega** en los clientes. No contiene la lógica de IA |
| `openai_client.py` | Habla con OpenAI (`async def` + `await`) |
| `azure_client.py` | Habla con Azure AI Language (SDK síncrono) |
| `lambda_function.py` | Adapta el evento de API Gateway a `azure_client.py` |

## 4. Preparar Azure
1. Portal de Azure → buscar **Language** → *Crear* recurso de **Azure AI Language**.
2. Elegir suscripción, grupo de recursos, región y nivel de precios (**Free F0**).
3. En el recurso → **Keys and Endpoint** → copiar *Endpoint* y *Key 1*.

## 5. Entorno

```bash
cd ai_service
pip install -r requirements.txt          # incluye azure-ai-textanalytics==5.4.0
# o directamente: pip install azure-ai-textanalytics==5.4.0
copy .env.example .env                   # y pegar las claves reales
```

`.env`:
```
AZURE_ENDPOINT=https://<tu-recurso>.cognitiveservices.azure.com/
AZURE_KEY=<tu clave>
OPENAI_API_KEY=sk-...
```

El `.gitignore` ya contiene `.env`, `**/.env` y `*.env` (con excepción de `.env.example`), así nadie
puede usar nuestra cuenta de Azure/OpenAI si el repositorio se publica en GitHub.

## 6. LAB 13 – `azure_client.py` explicado

| Parte | Qué hace |
|---|---|
| `from typing import Dict, List, Optional` | Declara el tipo de dato que devuelve cada función |
| `os.getenv("AZURE_ENDPOINT")` / `os.getenv("AZURE_KEY")` | Lee la dirección y la clave del entorno |
| `AzureKeyCredential(key)` | Convierte la clave en una credencial del SDK |
| `TextAnalyticsClient(endpoint, credential)` | Objeto con el que enviamos textos a Azure |
| `get_client()` | Crea el cliente **una sola vez** y valida credenciales (si faltan → `ValueError`) |
| `analyze_sentiment(text)` | `documents=[text]` (Azure recibe una lista), `language="es"`, `show_opinion_mining=True`; si `is_error` lanza excepción; devuelve `sentiment`, `confidence`, `sentences`, `aspects` |
| `extract_aspects(result)` | Recorre `sentences → mined_opinions → target + assessments` |
| `extract_key_phrases(text)` | Frases clave (`language="es"`) |
| `detect_language(text)` | Nombre, código ISO y confianza del idioma |

**Mejoras respecto al código original**
- `show_opinion_mining=True`: sin esto Azure **no** devuelve los aspectos.
- `language="es"`: si no se indica, algunas operaciones asumen inglés.
- Validación de texto vacío y del límite de 5 120 caracteres.
- Cliente perezoso: el servicio arranca aunque aún no haya credenciales.
- Las confianzas son valores **0–1**; en la prueba se muestran ×100 como porcentaje.

**Prueba:** `cd ai_service` y luego `python test_azure.py`

Interpretación del comentario de prueba: espacio excelente (+), internet rápida (+), sillas incómodas (–),
atención lenta (–) → el sentimiento general probablemente sea **`mixed`**. No se debe asumir que siempre
será positivo o negativo.

## 7. LAB 13 – Integración con AWS Lambda (`lambda_function.py`)
- Lee `body` (string en API Gateway → `json.loads`), valida `feedback` (obligatorio, máx. 5 000).
- Llama `analyze_sentiment`, `extract_key_phrases`, `detect_language` y responde `200` en JSON (`ensure_ascii=False`).
- `400` para JSON inválido o validación; `500` genérico (el detalle se registra en CloudWatch con el `aws_request_id`).
- No reenvía el email del usuario (dato personal).

Para desplegarlo:
1. Empaquetar dependencias en el zip o en una **Lambda Layer**.
2. Guardar `AZURE_ENDPOINT` y `AZURE_KEY` en **AWS Secrets Manager** (secreto JSON) y poner su nombre en
   la variable `AZURE_SECRET_NAME`; `lambda_function.py` lo carga al iniciar.
3. Permiso IAM `secretsmanager:GetSecretValue` para el rol de la Lambda.
4. Si la Lambda está en una **VPC privada**, salida HTTPS mediante **NAT Gateway**.
5. **Timeout** de 15–30 s (servicio externo).

## 8. LAB 14 – `main.py` (rutas nuevas)

| Método | Ruta | Modelo | Delega en | Tipo |
|---|---|---|---|---|
| POST | `/ai/recommend` | `RecommendationRequest` (`user_preferences`, `available_spaces`) | `openai_client.recommend_space` | `async def` + `await` |
| POST | `/ai/analyze-feedback` | `FeedbackRequest` (`text`, `user_email?`, `space_id?`) | `azure_client.analyze_sentiment` + `extract_key_phrases` | **`def`** |
| POST | `/ai/generate-description` | `SpaceDescriptionRequest` (`name`, `location`, `capacity`, `price`, `amenities`) | `openai_client.generate_space_description` | `async def` + `await` |
| GET | `/health` | — | — | indica si hay claves de OpenAI/Azure |

**Mejoras aplicadas al código original**
1. `/ai/analyze-feedback` es **`def`**: el SDK de Azure es síncrono; FastAPI lo ejecuta en su grupo de hilos y
   no bloquea el bucle de eventos.
2. **Validación con `Field`**: texto 3–5 000 caracteres, al menos 1 espacio, capacidad ≥ 1, precio ≥ 0 → `422`.
3. **Errores**: se registran con `logger.exception` y al cliente solo se le devuelve un mensaje genérico `500`
   (sin detalles técnicos ni credenciales).
4. **Privacidad**: `user_email` es opcional y **nunca** se envía a Azure.
5. **Validación de la IA**: `/ai/recommend` comprueba que el id recomendado exista (`valid_id`).
6. `space.model_dump()` (Pydantic 2; en Pydantic 1 sería `space.dict()`).
7. Si faltan claves, responde con el **modo local** y lo indica en `"source": "local"`; con claves, `"openai"` / `"azure"`.

## 9. Ejecutar

```bash
cd ai_service
uvicorn main:app --reload        # o doble clic en iniciar_lab14.bat
```
- `main` = archivo `main.py`, `app` = objeto FastAPI, `--reload` = reinicia al guardar cambios.
- Swagger: **http://127.0.0.1:8000/docs**

## 9.1 Interfaz web y links

| Qué | Local | Desplegado en Render |
|---|---|---|
| **Interfaz del Taller 7** | http://127.0.0.1:8000/taller7 | https://coworking-ai-service.onrender.com/taller7 |
| Swagger (documentación interactiva) | http://127.0.0.1:8000/docs | https://coworking-ai-service.onrender.com/docs |
| Salud | http://127.0.0.1:8000/health | https://coworking-ai-service.onrender.com/health |

La página `/taller7` (`templates/taller7.html`) permite (también está como pestaña **☺ Comentarios IA** en `/`):
- Escribir un comentario (o usar ejemplos positivo / negativo / mixto) y analizarlo con `POST /ai/analyze-feedback`:
  muestra el sentimiento general, barras de confianza en %, los aspectos con su opinión y las frases clave.
- Probar con un clic `GET /health`, `POST /ai/recommend`, `POST /ai/generate-description` y la validación `422`,
  viendo la solicitud JSON y la respuesta.
- Abrir Swagger con el botón **Abrir Swagger /docs**.

Despliegue: `render.yaml` incluye el servicio `coworking-ai-service` (`ai_service/Dockerfile`). En Render →
*Blueprints* → sincronizar el repositorio y configurar `OPENAI_API_KEY`, `AZURE_ENDPOINT` y `AZURE_KEY` como
variables de entorno (no se suben al repositorio).

### Opciones de la interfaz `/taller7`

**Recomendar espacio** (`POST /ai/recommend`) — *para qué sirve:* el usuario dice qué necesita y la IA elige el espacio
más adecuado y explica por qué, sin revisar uno por uno.
- Preferencias: **propósito** (reunión, trabajo individual, capacitación, llamadas, evento), **personas**, **presupuesto**,
  **ubicación** (Mocoa, Pasto o cualquiera), **internet** y **servicios obligatorios** (sala de reuniones, proyector,
  aire acondicionado, parqueadero, cafetería, espacio silencioso).
- **Escenarios de ejemplo** con un clic (incluye uno imposible para ver qué pasa cuando ningún espacio cumple).
- Catálogo de 6 espacios (editable en JSON).
- **Validación del backend** (`ranking`): compara todos los espacios contra cada criterio (✔/✖ y % de cumplimiento).
  La IA sugiere y el backend comprueba (`valid_id`, `meets_all_criteria`).

**Generar descripción** (`POST /ai/generate-description`) — *para qué sirve:* crear textos de venta listos para publicar.
- **Tono:** profesional, cercano, juvenil, premium.
- **Público:** freelancers, empresas, estudiantes, nómadas digitales.
- **Canal:** página web, Instagram (emojis + hashtags), WhatsApp (mensaje corto).
- **Extensión:** corta (≤ 40), media (≤ 80), larga (≤ 120 palabras) · **Idioma:** español o inglés.
- Vista previa según el canal, contador de palabras contra el límite y botón **Copiar**.
- Opciones inválidas (p. ej. `"tone": "malo"`) → `422`.

## 10. Pruebas (Swagger)

**Prueba 1 – `GET /health`** → `200`
```json
{"status":"healthy","service":"ai-service","openai_key_configured":true,"azure_configured":true,"feedback_mode":"azure"}
```

**Prueba 2 – `POST /ai/recommend`**
```json
{
  "user_preferences": {"budget": 500000, "location": "Mocoa", "capacity": 4, "internet": true},
  "available_spaces": [
    {"id": "SPACE001", "name": "Coworking Centro", "price": 350000, "capacity": 4, "internet": true},
    {"id": "SPACE002", "name": "Coworking Premium", "price": 600000, "capacity": 8, "internet": true}
  ]
}
```
Esperado: recomienda **SPACE001** (cabe en el presupuesto y la capacidad), `valid_id: true`.

**Prueba 3 – `POST /ai/analyze-feedback`**
```json
{"text": "El espacio es excelente, tiene internet rápido y las instalaciones son cómodas, pero la atención al cliente es muy lenta.", "space_id": "SPACE001"}
```
Respuesta (estructura; los valores exactos los decide Azure):
```json
{
  "space_id": "SPACE001",
  "sentiment": {
    "sentiment": "mixed",
    "confidence": {"positive": 0.6, "neutral": 0.05, "negative": 0.35},
    "sentences": [ ... ],
    "aspects": [
      {"aspect": "internet", "sentiment": "positive", "opinions": ["rápido"]},
      {"aspect": "instalaciones", "sentiment": "positive", "opinions": ["cómodas"]},
      {"aspect": "atención al cliente", "sentiment": "negative", "opinions": ["lenta"]}
    ]
  },
  "key_phrases": ["espacio", "internet rápido", "instalaciones", "atención al cliente"],
  "source": "azure"
}
```

**Prueba 4 – `POST /ai/generate-description`**
```json
{"name": "Coworking Centro", "location": "Mocoa, Putumayo", "capacity": 4, "price": 350000,
 "amenities": ["Internet de alta velocidad", "Aire acondicionado", "Sala de reuniones", "Cafetería"]}
```
Esperado: descripción comercial de máximo 100 palabras.

**Prueba de validación:** `{"text": ""}` en `/ai/analyze-feedback` → `422`.

## 11. Relación con los laboratorios anteriores

| Lab | Componente | Aporta |
|---|---|---|
| 8 | orders-service (PostgreSQL) | Reservas / órdenes |
| 9 | analytics-service (MongoDB) | Métricas: puede guardar el sentimiento para reportes |
| 12 | openai_client.py | Recomendaciones y descripciones |
| 13 | azure_client.py + Lambda | Análisis de comentarios |
| 14 | main.py `/ai/*` | Une todo en una API HTTP |

Ejecutar con Uvicorn en local **no** significa que ya esté en Lambda: para producción hay que empaquetarlo con
un adaptador ASGI (p. ej. **Mangum**: `handler = Mangum(app)`) y configurar API Gateway para dirigir las rutas `/ai/*`.

## 12. Problemas comunes

| Problema | Causa | Solución |
|---|---|---|
| `Faltan AZURE_ENDPOINT o AZURE_KEY` | No existe `.env` o nombres distintos | Copiar `.env.example` → `.env` |
| `401 Access denied` | Clave incorrecta o de otro recurso | Copiar Key 1 de *Keys and Endpoint* |
| `aspects` vacío | Falta `show_opinion_mining=True` | Ya incluido en `analyze_sentiment` |
| Resultados raros en español | Se analizó como inglés | `language="es"` |
| `ModuleNotFoundError: azure` | SDK no instalado | `pip install azure-ai-textanalytics==5.4.0` |
| `await` sobre función no async | Cliente síncrono en ruta async | Ruta `def` (Azure) / `AsyncOpenAI` (OpenAI) |
| Timeout en Lambda | VPC sin salida o timeout bajo | NAT Gateway y timeout 15–30 s |
| `"source": "local"` | No hay claves configuradas | Configurar `.env` y reiniciar |

## 13. Lista de verificación (entrega)
- [ ] Recurso Azure AI Language creado (captura del portal y de *Keys and Endpoint* **ocultando la clave**)
- [ ] `.env` configurado y fuera de GitHub (`.gitignore`)
- [ ] `azure_client.py` con sentimiento, aspectos, frases clave e idioma
- [ ] `python test_azure.py` ejecutado (captura de la salida)
- [ ] `lambda_function.py` invocando `azure_client.py`
- [ ] `main.py` con `/ai/recommend`, `/ai/analyze-feedback`, `/ai/generate-description`, `/health`
- [ ] `uvicorn main:app --reload` y Swagger en `/docs` (captura)
- [ ] Las 4 pruebas en Swagger con código 200 (capturas) y una prueba de validación 422
