"""Observabilidad y trazabilidad de Telios (materias 3.1.1 y 3.2.1).

Cada solicitud del técnico es una TRAZA (trace_id) dentro de una SESIÓN (session_id).
La traza contiene SPANS anidados (span_id / parent_span_id) con el tipo de operación,
como en OpenTelemetry / OpenInference y en el Laboratorio 4 del curso:
  AGENT (raíz) > CHAIN (iteración ReAct) > LLM | TOOL | RETRIEVER | GUARDRAIL

Se registran además: tokens, TTFT estimado, tokens/s, RAM de Python y de Ollama, CPU,
VRAM usada por el modelo (desde la API de Ollama) y el EQUIPO donde se ejecutó, para
que el dashboard advierta cuando se comparan corridas hechas en computadores distintos
(retroalimentación EP3).
"""
import json
import os
import platform
import time
import uuid
from contextlib import contextmanager
from datetime import datetime

import psutil

import config

_PROCESO = psutil.Process(os.getpid())
psutil.cpu_percent(interval=None)  # inicializa el contador de CPU


def nuevo_session_id() -> str:
    return "ses-" + uuid.uuid4().hex[:12]


class Traza:
    """Una traza = una solicitud. Los spans se anidan con un stack (span padre = el abierto)."""

    def __init__(self, session_id: str, nombre_raiz: str = "AgenteTelios.atender"):
        self.session_id = session_id
        self.trace_id = uuid.uuid4().hex
        self.inicio_iso = datetime.now().isoformat(timespec="milliseconds")
        self._t0 = time.perf_counter()
        self.raiz = {"span_id": uuid.uuid4().hex[:16], "parent_span_id": None, "nombre": nombre_raiz,
                     "tipo": "AGENT", "inicio_ms": 0.0, "duracion_ms": None, "estado": "OK", "atributos": {}}
        self.spans = []
        self._pila = [self.raiz["span_id"]]

    @contextmanager
    def span(self, nombre: str, tipo: str, **atributos):
        registro = {"span_id": uuid.uuid4().hex[:16], "parent_span_id": self._pila[-1], "nombre": nombre,
                    "tipo": tipo, "inicio_ms": round((time.perf_counter() - self._t0) * 1000, 2),
                    "duracion_ms": None, "estado": "OK", "atributos": dict(atributos)}
        self._pila.append(registro["span_id"])
        t = time.perf_counter()
        try:
            yield registro
        except Exception as e:
            registro["estado"] = "ERROR"
            registro["atributos"]["error"] = f"{type(e).__name__}: {str(e)[:200]}"
            raise
        finally:
            registro["duracion_ms"] = round((time.perf_counter() - t) * 1000, 2)
            self._pila.pop()
            self.spans.append(registro)

    def duracion_tipo(self, tipo: str) -> float:
        """Suma de duraciones de los spans hoja de un tipo (LLM, RETRIEVER, TOOL, GUARDRAIL)."""
        return round(sum(s["duracion_ms"] or 0 for s in self.spans if s["tipo"] == tipo), 2)

    def duracion_nombre(self, nombre: str) -> float:
        return round(sum(s["duracion_ms"] or 0 for s in self.spans if s["nombre"] == nombre), 2)

    def cerrar(self, estado_raiz: str = "OK") -> dict:
        total = round((time.perf_counter() - self._t0) * 1000, 2)
        self.raiz.update({"duracion_ms": total, "estado": estado_raiz})
        orden = sorted(self.spans, key=lambda s: s["inicio_ms"])
        return {"total_ms": total, "spans": [self.raiz] + orden}


# ----------------------------------------------------------------------------- equipo y recursos
def info_equipo() -> dict:
    """Identifica el computador (para no comparar latencias entre equipos distintos)."""
    return {"equipo": platform.node() or "desconocido", "sistema": f"{platform.system()} {platform.release()}",
            "procesador": platform.processor() or platform.machine(),
            "nucleos_logicos": psutil.cpu_count(logical=True),
            "ram_total_gb": round(psutil.virtual_memory().total / 1024 ** 3, 1)}


def _ram_ollama_mb() -> float:
    total = 0
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            if "ollama" in (p.info["name"] or "").lower() and p.info["memory_info"] is not None:
                total += p.info["memory_info"].rss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return round(total / 1024 ** 2, 2)


def _modelos_cargados() -> dict:
    """VRAM y RAM que Ollama reporta para cada modelo cargado (ollama ps). Permite saber
    si el modelo corre en GPU (size_vram > 0) o en CPU, que la EP3 no podía afirmar."""
    try:
        import ollama
        resp = ollama.ps()
        modelos = resp.get("models", []) if isinstance(resp, dict) else getattr(resp, "models", [])
        salida = {}
        for m in modelos:
            g = (lambda k: m.get(k) if isinstance(m, dict) else getattr(m, k, None))
            tam, vram = g("size") or 0, g("size_vram") or 0
            salida[g("model") or g("name")] = {"tamano_mb": round(tam / 1024 ** 2, 1),
                                               "vram_mb": round(vram / 1024 ** 2, 1),
                                               "pct_en_gpu": round(100 * vram / tam, 1) if tam else 0.0}
        return salida
    except Exception:
        return {}


def recursos_actuales() -> dict:
    modelos = _modelos_cargados()
    return {"ram_proceso_mb": round(_PROCESO.memory_info().rss / 1024 ** 2, 2),
            "ram_ollama_mb": _ram_ollama_mb(),
            "cpu_porcentaje": round(psutil.cpu_percent(interval=None), 2),
            "ram_sistema_porcentaje": round(psutil.virtual_memory().percent, 2),
            "vram_modelos_mb": round(sum(v["vram_mb"] for v in modelos.values()), 1),
            "modelos_cargados": modelos}


# ----------------------------------------------------------------------------- registro
def _rotar_si_corresponde(ruta):
    if ruta.exists() and ruta.stat().st_size > config.LOG_MAX_MB * 1024 * 1024:
        ruta.replace(ruta.with_name(f"{ruta.stem}_{datetime.now():%Y%m%d_%H%M%S}{ruta.suffix}"))


def registrar(evento: dict, ruta_log) -> dict:
    """Agrega el evento (sin datos personales) al archivo JSONL indicado."""
    from pathlib import Path
    ruta_log = Path(ruta_log)
    ruta_log.parent.mkdir(parents=True, exist_ok=True)
    _rotar_si_corresponde(ruta_log)
    with open(ruta_log, "a", encoding="utf-8") as f:
        f.write(json.dumps(evento, ensure_ascii=False, default=str) + "\n")
    return evento
