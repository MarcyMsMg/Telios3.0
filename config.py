"""Configuración central de Telios v3.0 (EFT).

Todos los parámetros que se citan en el informe están aquí, para que el código,
los logs, el dashboard y el informe digan siempre lo mismo.

Origen de cada bloque:
- EP1: pipeline RAG local (Ollama + ChromaDB, citación [FUENTE: archivo]).
- EP2: agente ReAct con herramientas, memoria de corto/largo plazo y prioridades.
- EP3: observabilidad (trazas, métricas), guardrails de seguridad y caché.
- EFT: correcciones de la retroalimentación de la EP3 (calidad en 4 dimensiones,
  revisión humana, consistencia sin caché, caché validada por cliente, etc.).
"""
from pathlib import Path

VERSION_AGENTE = "3.0"

# ----------------------------------------------------------------------------- rutas
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CHROMA_DIR = BASE_DIR / "chroma_db"
TICKETS_DIR = BASE_DIR / "tickets_output"
SESIONES_DIR = BASE_DIR / "sesiones"
CACHE_FILE = BASE_DIR / "cache" / "respuestas_validadas.json"
LOGS_DIR = BASE_DIR / "logs"
RESULTADOS_DIR = BASE_DIR / "resultados"

# Los logs se separan por origen para que el uso interactivo (demo, app) NO se mezcle
# con las métricas de evaluación (en la v2.1 la demo contaminó el resumen: "29/32").
LOG_EVALUACION = LOGS_DIR / "evaluacion.jsonl"
LOG_CONSISTENCIA = LOGS_DIR / "consistencia.jsonl"
LOG_INTERACTIVO = LOGS_DIR / "interactivo.jsonl"
LOG_PROLONGADA = LOGS_DIR / "prueba_prolongada.jsonl"
LOG_MAX_MB = 5                      # rotación: al superar este tamaño el archivo se archiva

# ----------------------------------------------------------------------------- modelos
MODELO_LLM = "llama3.2:3b"          # soporta tool calling en Ollama (el 1b no lo hace bien)
EMBED_MODEL = "nomic-embed-text"
TEMPERATURA = 0.0                   # decisiones reproducibles (justificado en EP1: 0.1 vs 0.5 vs 0.9)
NUM_PREDICT = 600                   # tope de tokens de salida: la latencia del LLM es proporcional a los tokens (EP3, r = 0,996)
KEEP_ALIVE = "30m"                  # mantiene los modelos cargados (EP3: picos de 6,6 s por recarga)

# ----------------------------------------------------------------------------- RAG
COLECCION_KB = "telios_kb_v3"
CHUNK_PALABRAS = 150
CHUNK_SOLAPE = 30
N_RESULTADOS = 2
# Zona de decisión por distancia coseno (menor = más parecido):
#   d <= UMBRAL_ACEPTAR            -> se responde con el documento
#   UMBRAL_ACEPTAR < d <= UMBRAL_REVISION -> zona gris: REVISION_HUMANA (no se responde solo)
#   d >  UMBRAL_REVISION           -> sin información: escalar o pedir datos según prioridad
# EP3: la consulta legítima escalada quedó en 0,2926 y la de criptomonedas en 0,2854;
# un único umbral (0,28) con margen de 0,04 era frágil. Revisar con
# evaluacion/calibrar_umbral.py (conjunto de calibración + conjunto de validación).
UMBRAL_ACEPTAR = 0.26
UMBRAL_REVISION = 0.32
MARGEN = 0.08                       # solo se aceptan fragmentos cercanos al mejor resultado

# ----------------------------------------------------------------------------- memoria
COLECCION_MEMORIA = "telios_memoria_v3"
UMBRAL_DISTANCIA_MEMORIA = 0.35
VENTANA_K = 5                       # turnos que se reinyectan al modelo (memoria de corto plazo)

# ----------------------------------------------------------------------------- planificación
MAX_ITERACIONES = 6                 # tope del ciclo ReAct (evita bucles, limita costo y latencia)

# ----------------------------------------------------------------------------- seguridad
MAX_CARACTERES_CONSULTA = 1000      # anti-DoS (OWASP LLM10)

# ----------------------------------------------------------------------------- caché
CACHE_TTL_HORAS = 24                # vigencia de una respuesta guardada

# ----------------------------------------------------------------------------- calidad
# Una respuesta del modelo con menos de esto se considera vacía (EP3, anomalía 5:
# un rechazo de 14 tokens quedó como RESUELTO).
MIN_PALABRAS_MENSAJE_CLIENTE = 12
