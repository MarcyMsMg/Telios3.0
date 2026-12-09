"""Herramientas del agente Telios (materia 2.1.1 y 2.2.1).

Consulta:      RAGQueryTool (base de conocimiento: fuentes internas y externas)
               BuscarCasosPreviosTool (memoria de largo plazo: casos ya atendidos)
Razonamiento:  ClasificarPrioridadTool (prioriza la incidencia y devuelve un plan de pasos)
Escritura:     TicketWriterTool (registra el ticket en JSON y en la memoria de largo plazo)

El modelo elige cuál usar mediante tool calling (bind_tools de LangChain). La anonimización
y los guardrails NO son herramientas que el modelo pueda saltarse: el orquestador los
aplica siempre.
"""
import json
from datetime import datetime

from langchain_core.tools import tool

import config
from agent import memory
from agent.security import sanear_para_guardar, evaluar_contexto

# Estado del turno actual (lo inicializa el orquestador en cada solicitud).
estado_turno = {}


def reiniciar_estado(consulta="", incidencia_previa=None, ultima_respuesta=""):
    estado_turno.clear()
    estado_turno.update({
        "consulta": consulta, "prioridad": None, "motivo_prioridad": None,
        "incidencia_previa": incidencia_previa, "ultima_respuesta": ultima_respuesta,
        "rag": None,                 # último resultado de buscar_conocimiento()
        "contexto_bloqueado": None,  # guardrail de inyección indirecta
        "casos_previos": [],
        "tickets_guardados": [], "ultimo_ticket": None, "error_ticket": None,
        "pii_salida": 0,
    })


reiniciar_estado()

ESTADOS_TICKET = {"BORRADOR_RESPUESTA", "ESCALADO", "EN_ESPERA_INFO", "RESUELTO", "REVISION_HUMANA"}

# ----------------------------------------------------------------------------- razonamiento
REGLAS_PRIORIDAD = [
    ("ALTA", ["no puedo vender", "no podemos vender", "no puedo cobrar", "no puede cobrar", "pagos caídos",
              "caída", "caido", "caído", "rechaz", "401", "error 500", "producción", "produccion", "urgente",
              "todos los clientes", "no funciona", "bloquead", "cobrar dos veces", "doble cobro"],
     "Afecta la capacidad de cobrar o vender del cliente."),
    ("MEDIA", ["422", "anulación", "anulacion", "anular", "reembolso", "devolución", "oneclick", "webpay",
               "transbank", "error", "pendiente", "expir", "inscri", "folio", "factura"],
     "Error en una operación puntual; el cliente puede seguir operando."),
    ("BAJA", ["configur", "cambiar", "actualizar", "razón social", "razon social", "cómo", "como puedo",
              "consulta", "duda", "permiso", "usuario", "rol"],
     "Consulta o ajuste de configuración sin impacto en ventas."),
]

PLANES = {
    "ALTA": ["BuscarCasosPreviosTool: revisar si ya ocurrió antes",
             "RAGQueryTool: buscar el procedimiento oficial",
             "Si hay información: proponer solución (borrador para el técnico)",
             "Si NO hay información: escalar de inmediato a Soporte Nivel 3"],
    "MEDIA": ["RAGQueryTool: buscar el procedimiento oficial",
              "Proponer solución; guardar el ticket solo si el técnico lo pide",
              "Si NO hay información: escalar a Soporte Nivel 3"],
    "BAJA": ["RAGQueryTool: buscar la guía de configuración",
             "Responder al técnico; guardar el ticket solo si el técnico lo pide",
             "Si NO hay información: pedir más detalles (EN_ESPERA_INFO), sin escalar"],
}

# Pasos que el supervisor del plan exige antes de aceptar una respuesta.
PASOS_OBLIGATORIOS = {"ALTA": ["BuscarCasosPreviosTool", "RAGQueryTool"],
                      "MEDIA": ["RAGQueryTool"], "BAJA": ["RAGQueryTool"]}

PALABRAS_GUARDAR = ["guarda", "guárda", "registra", "regístra", "graba"]
PALABRAS_SEGUIMIENTO = ["más breve", "mas breve", "más corto", "mas corto", "resume", "resúme", "acorta",
                        "acórta", "reformula", "más formal", "mas formal", "otro tono", "cambia el tono",
                        "hazlo", "solo el mensaje", "sólo el mensaje", "tradu", "explica mejor"]


def clasificar(texto):
    t = (texto or "").lower()
    for prioridad, palabras, motivo in REGLAS_PRIORIDAD:
        if any(p in t for p in palabras):
            return prioridad, motivo
    return "MEDIA", "Sin indicadores claros; se asigna prioridad media por defecto."


def tipo_de_mensaje(texto):
    t = (texto or "").lower()
    if any(p in t for p in PALABRAS_GUARDAR):
        return "GUARDAR"
    if any(p in t for p in PALABRAS_SEGUIMIENTO):
        return "SEGUIMIENTO"
    return "INCIDENCIA"


@tool
def ClasificarPrioridadTool(incidencia: str) -> str:
    """Clasifica la prioridad de una incidencia (ALTA, MEDIA o BAJA) y devuelve el plan de pasos que el agente debe seguir. Úsala primero ante cualquier incidencia nueva."""
    tipo = tipo_de_mensaje(estado_turno.get("consulta") or incidencia)
    if estado_turno.get("incidencia_previa") and tipo == "GUARDAR":
        return ("NO_ES_INCIDENCIA_NUEVA: el técnico pide guardar el caso anterior. "
                "Llama a TicketWriterTool con el último borrador; no clasifiques de nuevo.")
    if estado_turno.get("incidencia_previa") and tipo == "SEGUIMIENTO":
        anterior = (estado_turno.get("ultima_respuesta") or "")[:1500]
        return ("NO_ES_INCIDENCIA_NUEVA: el técnico pide ajustar tu respuesta anterior. No llames más herramientas.\n"
                f"Instrucción del técnico: {estado_turno.get('consulta', '')}\n"
                f"Tu respuesta anterior fue:\n{anterior}\n"
                "Responde SOLO con el texto reescrito según la instrucción, sin el formato de 5 secciones.")
    prioridad, motivo = clasificar(estado_turno.get("consulta") or incidencia)
    estado_turno["prioridad"], estado_turno["motivo_prioridad"] = prioridad, motivo
    pasos = "\n".join(f"  {i}. {p}" for i, p in enumerate(PLANES[prioridad], 1))
    return f"PRIORIDAD: {prioridad}\nMotivo: {motivo}\nPlan sugerido:\n{pasos}"


# ----------------------------------------------------------------------------- consulta
@tool
def RAGQueryTool(query: str) -> str:
    """Busca semánticamente en la base de conocimiento (manuales de Transbank y procedimientos internos de NubePyme). Devuelve fragmentos con su [FUENTE], REVISION si la similitud es dudosa, o NO_INFO si no hay información."""
    # Se busca con la consulta anonimizada del técnico (no con la reformulación del modelo),
    # para que la distancia medida sea reproducible y comparable entre ejecuciones.
    consulta = estado_turno.get("consulta") or query
    res = memory.buscar_conocimiento(consulta)
    estado_turno["rag"] = res
    if res["zona"] == "SIN_INFO":
        return ("NO_INFO: No hay contexto suficiente en la base de conocimiento "
                f"(mejor distancia {res['mejor_distancia']}, umbral {config.UMBRAL_REVISION}). "
                "No inventes una solución: sigue el plan para casos sin información.")
    contexto = "\n\n".join(f"[FUENTE: {f['fuente']}] (origen {f['origen']}, distancia {f['distancia']:.4f})\n{f['texto']}"
                           for f in res["fragmentos"])
    ctx = evaluar_contexto(contexto)
    if ctx["bloqueado"]:
        estado_turno["contexto_bloqueado"] = ctx
        return "BLOQUEADO: el documento recuperado contiene instrucciones sospechosas y no se usará."
    if res["zona"] == "REVISION":
        return (f"REVISION: la similitud es dudosa (distancia {res['mejor_distancia']} entre "
                f"{config.UMBRAL_ACEPTAR} y {config.UMBRAL_REVISION}). Un técnico humano debe confirmar.\n{contexto}")
    return contexto


@tool
def BuscarCasosPreviosTool(query: str) -> str:
    """Busca en la memoria de largo plazo incidencias parecidas que el agente ya atendió en sesiones anteriores."""
    memory.sincronizar_tickets_previos()
    casos = memory.buscar_casos(query or estado_turno.get("consulta", ""))
    estado_turno["casos_previos"] = casos
    if not casos:
        return "SIN_CASOS_PREVIOS: No hay incidencias similares registradas."
    return "\n\n".join(f"[CASO PREVIO: {c['ticket_id']}] estado={c.get('estado')} prioridad={c.get('prioridad')} "
                       f"(distancia {c['distancia']:.2f})\n{c['texto'][:500]}" for c in casos)


# ----------------------------------------------------------------------------- escritura
def respuesta_sin_informacion(prioridad):
    if prioridad == "BAJA":
        return ("Prioridad: BAJA\n"
                "1. Tipo de Problema: Consulta sin cobertura en la base de conocimiento.\n"
                "2. Posible Causa Raíz: No determinada; no hay documentación sobre este tema.\n"
                "3. Pasos de Solución Recomendados: Solicitar al cliente más detalles (pantalla, módulo y pasos que siguió). "
                "Por ser prioridad baja no se escala todavía.\n"
                "4. Fuentes Consultadas: Sin información en la base de conocimiento.\n"
                "5. Borrador de Respuesta para el Cliente:\nEstimado cliente,\n\nPara ayudarle mejor, ¿podría indicarnos en qué "
                "sección de la plataforma realiza esta acción y qué resultado obtiene?\n\nEquipo de Soporte Telios")
    return (f"Prioridad: {prioridad or 'MEDIA'}\n"
            "1. Tipo de Problema: Incidencia sin cobertura en la base de conocimiento.\n"
            "2. Posible Causa Raíz: No determinada; no hay información documentada.\n"
            "3. Pasos de Solución Recomendados: Escalar el caso a Soporte Nivel 3.\n"
            "4. Fuentes Consultadas: Sin información en la base de conocimiento.\n"
            "5. Borrador de Respuesta para el Cliente:\nEstimado cliente,\n\nHemos recibido su solicitud y la estamos derivando "
            "a un especialista. Le contactaremos a la brevedad.\n\nEquipo de Soporte Telios")


def respuesta_revision_humana(prioridad, motivo):
    return (f"Prioridad: {prioridad or 'MEDIA'}\n"
            "1. Tipo de Problema: Requiere revisión humana antes de responder.\n"
            f"2. Posible Causa Raíz: {motivo}\n"
            "3. Pasos de Solución Recomendados: Un técnico de Nivel 2 debe revisar el caso y la documentación sugerida.\n"
            "4. Fuentes Consultadas: Ver traza del caso.\n"
            "5. Borrador de Respuesta para el Cliente:\nEstimado cliente,\n\nEstamos revisando su caso y le responderemos "
            "a la brevedad.\n\nEquipo de Soporte Telios")


def guardar_ticket(borrador, estado, prioridad=None, consulta=None, trace_id=None):
    """Guarda el ticket (JSON + memoria de largo plazo). Lanza excepción si falla, para que el
    orquestador NO marque el caso como resuelto (corrección EP3)."""
    if (not borrador or len(borrador.strip()) < 60) and estado_turno.get("ultima_respuesta"):
        borrador = estado_turno["ultima_respuesta"]
    estado = (estado or "BORRADOR_RESPUESTA").strip().upper()
    if estado not in ESTADOS_TICKET:
        estado = "BORRADOR_RESPUESTA"
    previa = estado_turno.get("incidencia_previa") or {}
    es_seguimiento = estado_turno.get("prioridad") is None and previa
    prioridad = (prioridad or estado_turno.get("prioridad") or previa.get("prioridad") or "MEDIA").upper()
    consulta = consulta or (previa.get("consulta") if es_seguimiento else estado_turno.get("consulta", ""))
    # Validación de salida: nada con datos personales llega al disco.
    borrador, n1 = sanear_para_guardar(borrador)
    consulta, n2 = sanear_para_guardar(consulta)
    estado_turno["pii_salida"] = estado_turno.get("pii_salida", 0) + n1 + n2
    config.TICKETS_DIR.mkdir(exist_ok=True)
    ticket_id = f"ticket_{datetime.now():%Y%m%d_%H%M%S_%f}"
    ruta = config.TICKETS_DIR / f"{ticket_id}.json"
    datos = {"ticket_id": ticket_id, "agente": f"Telios v{config.VERSION_AGENTE}",
             "fecha": datetime.now().isoformat(timespec="seconds"), "trace_id": trace_id,
             "consulta": consulta, "prioridad": prioridad, "estado": estado, "borrador": borrador}
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    memory.recordar_caso(ticket_id, consulta, borrador[:1500], prioridad, estado)
    estado_turno["tickets_guardados"].append(ticket_id)
    estado_turno["ultimo_ticket"] = {"id": ticket_id, "estado": estado, "consulta": consulta}
    return ticket_id, ruta


@tool
def TicketWriterTool(borrador: str, estado: str = "BORRADOR_RESPUESTA", prioridad: str = "") -> str:
    """Guarda el ticket en el sistema de soporte (JSON) y en la memoria de largo plazo. estado debe ser BORRADOR_RESPUESTA, ESCALADO, EN_ESPERA_INFO o RESUELTO."""
    try:
        ticket_id, ruta = guardar_ticket(borrador, estado, prioridad or None,
                                         trace_id=estado_turno.get("trace_id"))
        return f"ÉXITO: Ticket {ticket_id} guardado con estado {estado.upper()} en '{ruta.name}'."
    except Exception as e:
        estado_turno["error_ticket"] = f"{type(e).__name__}: {e}"
        return f"ERROR: No se pudo guardar el ticket: {e}"


HERRAMIENTAS_AGENTE = [ClasificarPrioridadTool, RAGQueryTool, BuscarCasosPreviosTool, TicketWriterTool]
TIPO_SPAN = {"RAGQueryTool": "RETRIEVER", "BuscarCasosPreviosTool": "RETRIEVER",
             "ClasificarPrioridadTool": "TOOL", "TicketWriterTool": "TOOL"}
