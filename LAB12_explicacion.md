# LAB 12 – APIs de Inteligencia Artificial (OpenAI en la plataforma de coworking)

## 1. Objetivo
Integrar la API de OpenAI en la app de coworking para que, en vez de solo filtrar por precio o capacidad,
el usuario **describa lo que necesita** y la IA recomiende el espacio más adecuado, explique por qué,
proponga alternativas y dé consejos.

## 2. Arquitectura

```
Navegador (templates/index.html)
      │  fetch POST /api/recommend | /api/describe | /api/analyze   (JSON)
      ▼
Backend FastAPI (ai_service/main.py, puerto 8004)
      │  controla los datos, valida la respuesta, maneja errores
      ▼
openai_client.py  ── AsyncOpenAI + await ──►  API de OpenAI (gpt-4o-mini)
      ◄──────────────── respuesta JSON ───────────────┘
```

| Componente | Rol |
|---|---|
| Python | Lenguaje del backend |
| OpenAI (gpt-4o-mini) | Modelo de IA |
| API / SDK `openai` | Comunicación app ↔ modelo |
| JSON | Formato estructurado de intercambio |
| FastAPI | Expone los endpoints, valida y sirve la interfaz |

## 3. Estructura y entorno

```
modulo3/
├── ai_service/
│   ├── __init__.py          ← permite "from ai_service.openai_client import ..."
│   ├── openai_client.py     ← las 3 funciones de IA
│   ├── main.py              ← backend FastAPI: IA, reservas, calendario, validación
│   ├── local_fallback.py    ← respaldo sin API key (reglas, no IA)
│   ├── templates/index.html ← interfaz web
│   ├── requirements.txt
│   ├── .env.example
│   └── .env                 ← tu API key (NO se sube a GitHub, está en .gitignore)
├── test_ai.py               ← prueba por consola
└── iniciar_lab12.bat        ← arranca todo
```

```bash
pip install -r ai_service/requirements.txt     # openai, python-dotenv, fastapi, uvicorn
copy ai_service\.env.example ai_service\.env    # y pegar la clave: OPENAI_API_KEY=sk-...
```

La clave se lee con `os.getenv("OPENAI_API_KEY")` (cargada por `python-dotenv`): nunca se escribe en el código.

## 4. Las tres funciones (`openai_client.py`)

### 4.1 `recommend_space(user_preferences, available_spaces) -> Dict`
- **Prompt** con `f"""..."""`: inserta las preferencias; `.get('hours', 2)` da un valor por defecto si falta un dato;
  `json.dumps(available_spaces, indent=2)` convierte la lista de espacios en texto JSON legible.
- **Formato pedido**: `recommended_space_id`, `confidence`, `reasoning`, `alternatives`, `tips`.
- **Mensajes**: `system` (actúa como asistente de coworking, solo JSON) y `user` (la solicitud concreta).
- `temperature=0.3` → respuestas consistentes. `response_format={"type": "json_object"}` → JSON válido.
- `json.loads(response.choices[0].message.content)` → diccionario de Python.
- `confidence` **no** es una probabilidad calibrada: es una estimación del modelo.

### 4.2 `generate_space_description(space) -> str`
- Pide un texto comercial: máx. 100 palabras, beneficios, tono profesional y amigable.
- `temperature=0.7` (más creativo: cada clic da una versión distinta), `max_tokens=150`.
- `.strip()` limpia espacios. Uso real: al registrar un espacio nuevo.

### 4.3 `analyze_booking_pattern(usage_data) -> Dict`
- Devuelve `peak_hours`, `most_popular_space`, `underutilized_spaces`, `recommendations`, `predicted_demand`.
- `temperature=0.2` → resultados consistentes.
- **Limitación**: `usage_data[:20]` solo envía los primeros 20 registros (la interfaz muestra "recibidos vs enviados").
  Con 500 reservas, las conclusiones podrían no ser representativas; lo correcto sería enviar estadísticas agregadas.
- La "demanda estimada" no es un pronóstico estadístico validado.

## 5. Corrección importante (sección 8): async + cliente asíncrono
El código original declaraba `async def` pero usaba el cliente **síncrono** `OpenAI`, lo que bloquea el servidor
mientras espera a OpenAI. Corrección aplicada:

```python
from openai import AsyncOpenAI
client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))

response = await client.chat.completions.create(...)   # await en las 3 funciones
```

## 6. Mejora adicional: validar lo que responde la IA
`response_format` garantiza JSON válido, **no** que el contenido sea correcto. Por eso `main.py`
(`validate_recommendation`) verifica que:
1. el `recommended_space_id` exista en el catálogo,
2. la capacidad alcance para el número de personas,
3. el costo total (`price_per_hour × horas`) no supere el presupuesto.

Las alternativas con ids inventados se descartan. La interfaz muestra estos chequeos en verde/rojo.

## 6.1 Extensión: asistente de agenda y reservas sin cruces
- **`schedule_assistant()`** (cuarta función en `openai_client.py`): el usuario escribe en lenguaje natural
  ("Sala Ejecutiva 2h el jueves en la mañana"); se envían a OpenAI la consulta, la fecha de hoy, los espacios y
  las reservas ya ocupadas, y el modelo devuelve en JSON `space_id`, `date`, `start`, `hours`, `reasoning`, `alternatives`.
- **El backend no confía ciegamente**: comprueba que el espacio exista, que la capacidad alcance y que la franja
  no se cruce con otra reserva. Si la IA propone una hora ocupada, la corrige a la franja libre más cercana.
- **Reservas** (`/api/bookings`): rechaza con **409** cualquier cruce de horario (`inicio < fin_otra && inicio_otra < fin`),
  con 422 si se excede la capacidad o la hora ya pasó; solo el dueño puede cancelar su reserva.
- **Calendario**: 7 días con el número de reservas por día, franjas libres del espacio elegido y reservas bloqueadas.
- **Modo local**: si no hay `OPENAI_API_KEY`, `local_fallback.py` responde con reglas simples (no es IA) para que la
  interfaz siga funcionando. La interfaz siempre indica si la respuesta vino de **OpenAI** o del **modo local**.

## 7. Ejecución y pruebas

**Interfaz web** (para la demostración):
```bash
iniciar_lab12.bat          # o: python -m uvicorn ai_service.main:app --port 8004
```
Abrir http://localhost:8004 → iniciar sesión con un correo.
- **Inicio**: tarjetas de espacios, asistente IA, formulario de reserva y calendario.
- **Mis reservas**: listar y cancelar.
- **Recomendar espacio**: las tres funciones del laboratorio (recomendar, describir, analizar).
Swagger: http://localhost:8004/docs

**Consola** (el `test_ai.py` de la guía):
```bash
python test_ai.py
```
`asyncio.run(main())` inicia el ciclo asíncrono y ejecuta las tres funciones con `await`.

### Resultado esperado
1. Una recomendación de espacio (ej. Sala Ejecutiva: 6 personas, 3 h × $40.000 = $120.000 ≤ $150.000).
2. Una descripción comercial generada por IA.
3. Un análisis de patrones de reservas.

Las respuestas concretas varían según el modelo.

## 8. Extensión: análisis de sentimientos (Azure)
OpenAI recomienda y genera contenido; Azure AI Language puede clasificar las opiniones de los clientes
("buena conexión, personal amable" → positivo; "sala sucia, internet fallaba" → negativo) para detectar
problemas recurrentes y oportunidades de mejora.
