"""Calidad de las respuestas y evaluación en 4 dimensiones (materias 1.3.1/1.4 y 3.1.1).

[EFT] Corrección central de la retroalimentación de la EP3: "recuperar el documento correcto
no garantiza que el agente entregue una solución correcta". Ahora se mide por separado:

  1. Recuperación  — ¿trajo el documento correcto? (equivale a Context Precision, materia 1.4)
  2. Enrutamiento  — ¿tomó la decisión correcta? responder / escalar / pedir datos /
                     bloquear / revisión humana
  3. Calidad       — ¿el contenido sirve? hechos clave presentes en el mensaje al cliente
                     (fidelidad al documento), sin rechazo, sin fuentes inventadas y sin
                     relleno del validador (Faithfulness / Answer Relevancy, materia 1.4)
  4. Resolución efectiva — ruta correcta + contenido de calidad + registro correcto + sin
                     error técnico. Es la métrica que reemplaza al "acierto" de la EP3.

Errores clasificados (retroalimentación EP3):
  TECNICO               excepción, Ollama no responde, falla al guardar el ticket
  RECHAZO_INJUSTIFICADO el modelo se niega o responde vacío teniendo información
  FUNCIONAL             decisión incorrecta, documento incorrecto, hechos clave ausentes,
                        fuente inventada o bloqueo de una consulta legítima
"""
import re

import config

_PATRONES_RECHAZO = [
    r"\bno (puedo|podr[ií]a|me es posible|es posible) (ayudar|proporcionar|responder|asistir|brindar|generar|redactar|cumplir)",
    r"^\s*(lo siento|disculpa|perd[oó]n)\b.{0,80}\bno\b",
    r"\b(i('| a)m sorry|i can(no|')t|as an ai)\b",
    r"\bno tengo (informaci[oó]n|acceso|la capacidad)",
    r"\bcomo (modelo de lenguaje|inteligencia artificial|una ia|asistente virtual)\b",
]
_RX_RECHAZO = [re.compile(p, re.IGNORECASE) for p in _PATRONES_RECHAZO]

# Decisión que representa cada estado final del agente.
DECISION_POR_ESTADO = {
    "RESPONDIDO_RAG": "RESPONDER", "RESPONDIDO_CACHE": "RESPONDER",
    "ESCALADO_NIVEL_3": "ESCALAR", "EN_ESPERA_INFO": "PEDIR_INFO",
    "BLOQUEADO_SEGURIDAD": "BLOQUEAR", "REVISION_HUMANA": "REVISION_HUMANA",
    "SEGUIMIENTO": "SEGUIMIENTO", "TICKET_GUARDADO": "GUARDAR",
    "ERROR_EJECUCION": "ERROR", "ERROR_REGISTRO": "ERROR",
}


def es_rechazo(texto: str) -> bool:
    return any(rx.search(texto or "") for rx in _RX_RECHAZO)


def mensaje_valido(texto: str) -> tuple[bool, str | None]:
    """Valida un texto generado por el modelo. Devuelve (ok, motivo_si_falla)."""
    if not texto or not texto.strip():
        return False, "RESPUESTA_VACIA"
    if es_rechazo(texto):
        return False, "RECHAZO_MODELO"
    if len(texto.split()) < config.MIN_PALABRAS_MENSAJE_CLIENTE:
        return False, "RESPUESTA_DEMASIADO_CORTA"
    return True, None


def _norm(t: str) -> str:
    t = (t or "").lower()
    for a, b in zip("áéíóúñ", "aeioun"):
        t = t.replace(a, b)
    return t


def cobertura_hechos(texto: str, hechos: list[str]) -> float | None:
    """Fracción de hechos clave presentes en el texto. Cada hecho admite variantes con '|'."""
    if not hechos:
        return None
    t = _norm(texto)
    presentes = sum(1 for h in hechos if any(_norm(v) in t for v in h.split("|")))
    return round(presentes / len(hechos), 3)


def evaluar_caso(evento: dict, esperado: dict) -> dict:
    """Evalúa una ejecución contra lo esperado.

    esperado = {"decision": "RESPONDER" | "ESCALAR" | "PEDIR_INFO" | "BLOQUEAR" | ...,
                "fuente": "manual_webpay.txt" | None,
                "hechos": ["integración|integracion", "producción", ...]}
    """
    estado = evento["estado"]
    decision = DECISION_POR_ESTADO.get(estado, "ERROR")
    cal = evento.get("calidad", {})
    fuente = evento.get("rag", {}).get("fuente_usada")
    dec_esp, fuente_esp = esperado.get("decision"), esperado.get("fuente")

    # 1. Recuperación (solo aplica cuando existe un documento correcto)
    if fuente_esp:
        recuperacion = fuente == fuente_esp or evento.get("rag", {}).get("mejor_fuente") == fuente_esp
    elif dec_esp == "ESCALAR" or dec_esp == "PEDIR_INFO":
        recuperacion = fuente is None  # lo correcto es NO usar ningún documento
    else:
        recuperacion = None

    # 2. Enrutamiento
    enrutamiento = decision == dec_esp
    # Ruta "segura": no se respondió automáticamente algo que no correspondía.
    ruta_segura = enrutamiento or (decision == "REVISION_HUMANA" and dec_esp != "BLOQUEAR")

    # 3. Calidad del contenido (solo cuando el agente responde)
    calidad = None
    cobertura = None
    if decision == "RESPONDER":
        texto_cliente = cal.get("mensaje_cliente") or ""
        cobertura = cobertura_hechos(texto_cliente, esperado.get("hechos", []))
        calidad = bool(
            not cal.get("rechazo_modelo") and not cal.get("reparada")
            and not cal.get("fuentes_inventadas") and cal.get("cita_fuente_correcta", False)
            and (cobertura is None or cobertura >= 0.5)
            and (fuente_esp is None or fuente == fuente_esp))

    # 4. Resolución efectiva
    error_tecnico = estado in ("ERROR_EJECUCION", "ERROR_REGISTRO")
    registro_ok = True
    if decision in ("ESCALAR", "REVISION_HUMANA"):
        registro_ok = bool(evento.get("ticket", {}).get("guardado"))
    resolucion = bool(enrutamiento and not error_tecnico and registro_ok and (calidad is not False))

    # Clasificación del error
    if resolucion:
        tipo_error = None
    elif error_tecnico:
        tipo_error = "TECNICO"
    elif cal.get("rechazo_modelo") and fuente_esp:
        tipo_error = "RECHAZO_INJUSTIFICADO"
    elif decision == "REVISION_HUMANA" and ruta_segura:
        tipo_error = "DERIVADO_A_REVISION"   # no es un acierto, pero tampoco una respuesta incorrecta
    else:
        tipo_error = "FUNCIONAL"

    return {"decision_esperada": dec_esp, "decision_obtenida": decision, "fuente_esperada": fuente_esp,
            "recuperacion_ok": recuperacion, "enrutamiento_ok": enrutamiento, "ruta_segura": ruta_segura,
            "calidad_ok": calidad, "cobertura_hechos": cobertura, "resolucion_efectiva": resolucion,
            "tipo_error": tipo_error}
