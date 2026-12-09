# Telios v3.0 — Agente de soporte técnico Nivel 2 para NubePyme (EFT ISY0101)

Proyecto semestral de *Ingeniería de Soluciones con Inteligencia Artificial* (ISY0101, Duoc UC).
Integrantes: Christopher Calderón y Marcela Mena · Docente: Michael Palomino Barrera.

Telios ayuda a los técnicos de soporte de **NubePyme Soluciones** (SaaS para pymes con pagos
Transbank) a resolver incidencias: anonimiza los datos del cliente, clasifica la prioridad,
busca el procedimiento en la documentación, propone una respuesta citando la fuente, escala
o pide más datos cuando no hay información, y registra el caso. Todo corre **en local con
Ollama** (sin APIs externas, costo por token $0, los datos no salen del equipo).

La versión 3.0 une las tres entregas del semestre y corrige lo observado en la EP3:

| Entrega | Qué aportó | Dónde está |
|---|---|---|
| EP1 | RAG local con ChromaDB y citación `[FUENTE: archivo]` | `agent/memory.py`, `agent/prompts.py` |
| EP2 | Agente ReAct con *tool calling*, memoria de corto y largo plazo, prioridades y supervisor del plan | `agent/core.py`, `agent/tools.py` |
| EP3 | Observabilidad (trazas, métricas, dashboard), guardrails y caché | `agent/observer.py`, `agent/security.py`, `dashboard.py` |
| EFT | Correcciones de la retroalimentación de la EP3 (ver abajo) | todo el proyecto |

![Arquitectura](docs/arquitectura_telios_v3.png)

## Requisitos

- Windows 10/11, macOS o Linux con **Python 3.10+**
- **Ollama** instalado y abierto: <https://ollama.com>
- Modelos: `ollama pull llama3.2:3b` y `ollama pull nomic-embed-text`

## Instalación

En Windows basta con doble clic en `Instalar.bat`. A mano:

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
ollama pull llama3.2:3b
ollama pull nomic-embed-text
```

## Ejecución (en este orden)

| Paso | Comando | Qué hace | Tiempo aprox. |
|---|---|---|---|
| 1 | `python tests/test_unitarios.py` | 13 pruebas de la lógica **sin Ollama** (simulador) | 1 min |
| 2 | `python evaluacion/calibrar_umbral.py` | Calibra el umbral con la EP3 y lo valida con consultas nuevas (solo embeddings). `--aplicar` actualiza `config.py` | segundos |
| 3 | `python evaluacion/bateria.py` | 34 casos en 6 escenarios + 5 flujos de memoria y planificación | 5–15 min |
| 4 | `python evaluacion/consistencia.py --repeticiones 5` | Repite 6 consultas sin caché y compara decisión y contenido | 3–8 min |
| 5 | `python evaluacion/prueba_prolongada.py --n 60` | RAM, RAM de Ollama y VRAM durante 60 solicitudes (fugas y uso de GPU) | 5–10 min |
| 6 | `python analizar_logs.py` | Genera `resultados/resumen_metricas.md` y CSV para el informe | segundos |
| 7 | `streamlit run dashboard.py` (o `Iniciar_Dashboard.bat`) | Dashboard de observabilidad | — |

Uso interactivo: `python main_agent.py` (CLI con comandos `memoria`, `traza`, `cola`) o
`python app_escritorio.py` (app de escritorio). El notebook `notebooks/Telios_EFT.ipynb`
contiene todo el código y ejecuta la demostración y la evaluación de punta a punta.

> **Importante:** compare latencias solo entre corridas hechas en el **mismo computador**.
> Cada registro guarda el equipo donde se ejecutó y el dashboard advierte si se mezclan equipos.

## Estructura

```
config.py                  parámetros únicos (modelos, umbrales, memoria, seguridad, rutas)
main_agent.py              CLI del técnico
app_escritorio.py          app de escritorio (CustomTkinter)
dashboard.py               dashboard Streamlit
analizar_logs.py           tablas para el informe
agent/
  core.py                  orquestador: ciclo ReAct, supervisor, decisión, validación, registro
  tools.py                 herramientas de consulta, razonamiento y escritura
  memory.py                base de conocimiento, memoria de corto y largo plazo
  prompts.py               prompts (rol, tarea, formato, restricciones, input; few-shot)
  security.py              anonimización, guardrails de entrada/contexto, validación de salida
  quality.py               validación de respuestas y evaluación en 4 dimensiones
  cache.py                 caché de respuestas validadas por cliente
  observer.py              trazas (session/trace/span), métricas, recursos y equipo
evaluacion/                casos, batería, consistencia, calibración, prueba prolongada
data/                      7 documentos simulados (4 externos Transbank, 3 internos NubePyme) + fuentes.json
tests/                     pruebas sin Ollama y simulador
docs/                      diagrama de arquitectura (.dot, .png, .svg)
notebooks/Telios_EFT.ipynb notebook de entrega (todo el código + ejecución)
```

## Estados del agente

| Estado | Significado | ¿Se registra ticket? |
|---|---|---|
| `RESPONDIDO_RAG` | Respuesta anclada a un documento aceptado; el modelo solo redacta el mensaje al cliente | Solo prioridad ALTA (o si el técnico lo pide) |
| `RESPONDIDO_CACHE` | Respuesta validada reutilizada (mismo cliente, misma versión de la base, < 24 h) | No |
| `ESCALADO_NIVEL_3` | Sin información y prioridad ALTA/MEDIA | Sí (`ESCALADO`) |
| `EN_ESPERA_INFO` | Sin información y prioridad BAJA: se piden más datos | No |
| `REVISION_HUMANA` | Zona gris de similitud, rechazo o respuesta vacía del modelo, o análisis incompleto | Sí (`REVISION_HUMANA`) |
| `BLOQUEADO_SEGURIDAD` | Prompt injection directa/indirecta o consulta demasiado larga | No |
| `SEGUIMIENTO` / `TICKET_GUARDADO` | Repregunta resuelta con la memoria / ticket guardado a pedido | — |
| `ERROR_REGISTRO` / `ERROR_EJECUCION` | Falló el guardado del ticket / error técnico. **Nunca** cuentan como resueltos | — |

## Correcciones de la retroalimentación de la EP3

| Observación del docente | Corrección en v3.0 |
|---|---|
| La "precisión" solo miraba estado + documento; un rechazo del modelo quedó como acierto | Evaluación en 4 dimensiones: **recuperación, enrutamiento, calidad del contenido y resolución efectiva** (`agent/quality.py`) |
| El validador rellenaba encabezados y el caso quedaba resuelto | La respuesta se arma desde el documento; si el modelo rechaza o responde vacío dos veces, el caso pasa a `REVISION_HUMANA`. No hay relleno silencioso |
| Consistencia de formato ≠ consistencia de respuestas | `evaluacion/consistencia.py`: repeticiones sin caché, compara decisión, documento y contenido |
| Diferenciar errores técnicos, rechazos y errores funcionales | Clasificación `TECNICO`, `RECHAZO_INJUSTIFICADO`, `FUNCIONAL`, `DERIVADO_A_REVISION` |
| Latencias medidas en computadores distintos | Cada registro guarda el equipo; el dashboard advierte; las comparaciones se hacen en un solo equipo |
| No se pueden afirmar fugas ni uso de GPU | `evaluacion/prueba_prolongada.py` (pendiente de RAM) y VRAM real desde `ollama ps` |
| Umbral único calibrado con pocos documentos | Base ampliada a 7 documentos, **zona gris** a revisión humana y calibración con conjunto de validación independiente |
| Dashboard sin explicación de indicadores ni errores/consistencia | Definición de cada indicador, frecuencia de errores, consistencia, matriz de decisiones y aviso de vistas que no responden a filtros |
| La anonimización por patrones no garantiza eliminar todo | Detección de nombres en minúscula, tarjetas, y **validación de la salida** antes de guardar ticket, caché, memoria o log |
| Logs y tickets publicados con datos | Repositorio nuevo sin logs históricos; datos de prueba **ficticios** y declarados (`evaluacion/casos.py`) |
| `guardar_ticket` fallaba y el caso seguía resuelto | La falla cambia el estado a `ERROR_REGISTRO` |
| La caché guardaba respuestas reparadas | Solo respuestas validadas, separadas por cliente y por versión de la base, con TTL |
| La demo se mezclaba con las métricas | Logs separados: `evaluacion`, `consistencia`, `interactivo`, `prueba_prolongada` |

## Datos y privacidad

- Los documentos de `data/` son **simulados** con fines académicos (formato *Problema: causa. Solución: pasos*).
- Todos los nombres, RUT, correos y teléfonos de las pruebas son **ficticios** (RUT de prueba 11.111.111-1, dominios @ejemplo.cl).
- Los logs, tickets, caché y sesiones solo guardan texto anonimizado. `chroma_db/`, `cache/`, `sesiones/` y `tickets_output/` no se suben al repositorio.

## Limitaciones conocidas

- La anonimización y la detección de inyección son por patrones: bloquean lo evidente, pero un dato o ataque reformulado puede pasar. En producción: NER y un clasificador dedicado.
- La prioridad se asigna por reglas de palabras clave (explicable y estable, pero no entiende contexto complejo).
- Con 7 documentos los umbrales son una calibración inicial; deben revisarse al crecer la base.
- `llama3.2:3b` a veces no sigue el plan; por eso existe el supervisor y se mide cuántas veces interviene.
