"""Caché de respuestas validadas (materia 3.3.1/3.4: reducir cómputo y latencia).

[EFT] Correcciones pedidas en la retroalimentación de la EP3:
- Solo se guardan respuestas VALIDADAS: respuesta anclada a un documento aceptado, sin
  rechazo del modelo, sin reparación del validador y sin datos personales.
- La clave incluye el CONTEXTO DEL CLIENTE (cliente_id): dos cuentas distintas no comparten
  respuestas, aunque escriban lo mismo.
- La clave incluye la VERSIÓN DE LA BASE DE CONOCIMIENTO: si se edita un documento, las
  respuestas antiguas dejan de servirse (vigencia del contenido), además del TTL de 24 h.
"""
import hashlib
import json
from datetime import datetime, timedelta

import config
from agent import memory
from agent.security import pii_residual


def clave(consulta_normalizada: str, cliente_id: str) -> str:
    base = f"{cliente_id}|{memory.version_base_conocimiento()}|{consulta_normalizada}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:20]


def _cargar() -> dict:
    if config.CACHE_FILE.exists():
        try:
            return json.loads(config.CACHE_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def consultar(consulta_normalizada: str, cliente_id: str) -> dict | None:
    entrada = _cargar().get(clave(consulta_normalizada, cliente_id))
    if not entrada:
        return None
    if datetime.now() - datetime.fromisoformat(entrada["timestamp"]) > timedelta(hours=config.CACHE_TTL_HORAS):
        return None
    return entrada


def guardar(consulta_normalizada: str, cliente_id: str, respuesta: str, fuente: str, distancia: float,
            prioridad: str, calidad: dict) -> bool:
    """Guarda la respuesta solo si pasó todos los controles. Devuelve True si se guardó."""
    validada = (calidad.get("anclada_a_fuente") and not calidad.get("rechazo_modelo")
                and not calidad.get("reparada") and not pii_residual(respuesta))
    if not validada:
        return False
    config.CACHE_FILE.parent.mkdir(exist_ok=True)
    datos = _cargar()
    datos[clave(consulta_normalizada, cliente_id)] = {
        "cliente_id": cliente_id, "version_kb": memory.version_base_conocimiento(),
        "respuesta": respuesta, "mensaje_cliente": calidad.get("mensaje_cliente"), "fuente": fuente, "distancia": distancia, "prioridad": prioridad,
        "timestamp": datetime.now().isoformat(timespec="seconds")}
    config.CACHE_FILE.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


def limpiar():
    if config.CACHE_FILE.exists():
        config.CACHE_FILE.write_text("{}", encoding="utf-8")
