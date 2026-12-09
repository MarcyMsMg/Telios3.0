"""Orquestador de Telios v3.0: agente ReAct con tool calling, memoria, planificación por
prioridades, guardrails y observabilidad (materias 2.1-2.4 y 3.1-3.3).

Flujo de una solicitud (cada paso queda como span en la traza):
  1. Anonimización de la entrada            (GUARDRAIL)  siempre primero (Ley 21.719)
  2. Guardrail de entrada                   (GUARDRAIL)  prompt injection / DoS
  3. Memoria de corto plazo                 (CHAIN)      últimos 5 turnos de la sesión
  4. Caché de respuestas validadas          (TOOL)       por cliente y versión de la base
  5. Ciclo ReAct (máx. 6 iteraciones)       (CHAIN)      el MODELO decide qué herramienta usar:
       LLM -> ClasificarPrioridadTool / RAGQueryTool / BuscarCasosPreviosTool / TicketWriterTool
       Supervisor del plan: si el modelo quiere responder sin cumplir los pasos obligatorios
       de su prioridad, el orquestador los ejecuta antes de aceptar (orquestación jerárquica).
  6. Decisión según la evidencia:
       documento aceptado  -> respuesta anclada al documento + mensaje al cliente (LLM)
       zona gris           -> REVISION_HUMANA
       sin información     -> ESCALADO_NIVEL_3 (ALTA/MEDIA) o EN_ESPERA_INFO (BAJA)
  7. Validación de la salida                (GUARDRAIL)  rechazo/vacío -> REVISION_HUMANA; PII
  8. Registro del ticket                    (TOOL)       si falla -> ERROR_REGISTRO (no "resuelto")
  9. Memoria y log estructurado (JSONL, sin datos personales)
"""
import json
import re
import uuid
from datetime import datetime

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

import config
from agent import cache, memory, observer, quality, tools
from agent.prompts import PROMPT_MENSAJE_CLIENTE, PROMPT_SISTEMA
from agent.security import anonimizar, evaluar_entrada, sanear_para_guardar

ORDEN_PRIORIDAD = {"ALTA": 0, "MEDIA": 1, "BAJA": 2}
_RX_CITA = re.compile(r"\[FUENTE:\s*([^\]|]+?)\s*(?:\|[^\]]*)?\]")


def crear_llm():
    from langchain_ollama import ChatOllama
    return ChatOllama(model=config.MODELO_LLM, temperature=config.TEMPERATURA,
                      num_predict=config.NUM_PREDICT, keep_alive=config.KEEP_ALIVE)


def _metricas_llm(ai) -> dict:
    """Tokens y tiempos que reporta Ollama en cada respuesta (nanosegundos -> ms).
    TTFT estimado = carga del modelo + procesamiento del prompt (lo que ocurre antes del
    primer token generado)."""
    md = getattr(ai, "response_metadata", None) or {}
    um = getattr(ai, "usage_metadata", None) or {}
    ns = lambda k: (md.get(k) or 0) / 1e6
    salida = md.get("eval_count") or um.get("output_tokens") or 0
    eval_ms = ns("eval_duration")
    return {"tokens_entrada": md.get("prompt_eval_count") or um.get("input_tokens") or 0,
            "tokens_salida": salida,
            "ttft_ms": round(ns("load_duration") + ns("prompt_eval_duration"), 2) if md else None,
            "carga_modelo_ms": round(ns("load_duration"), 2) if md else None,
            "tokens_por_segundo": round(salida / (eval_ms / 1000), 2) if eval_ms else None}


class AgenteTelios:
    def __init__(self, sesion_id=None, llm=None, verbose=True, cliente_id="general"):
        self.llm = llm or crear_llm()
        self.llm_con_tools = self.llm.bind_tools(tools.HERRAMIENTAS_AGENTE)
        self.herramientas = {t.name: t for t in tools.HERRAMIENTAS_AGENTE}
        self.sesion_id = sesion_id or observer.nuevo_session_id()
        self.memoria = memory.MemoriaCortoPlazo(self.sesion_id)
        self.verbose = verbose
        self.cliente_id = cliente_id
        self.ultima_incidencia = None
        self.traza_decisiones = []   # (etiqueta, texto) del último turno: lo usan pruebas y demo
        self.ultimo_evento = None
        self._equipo = observer.info_equipo()

    # ------------------------------------------------------------------ utilidades
    def _log(self, etiqueta, texto=""):
        self.traza_decisiones.append((etiqueta, texto))
        if self.verbose:
            texto = texto if len(texto) < 600 else texto[:600] + " [...]"
            print(f"[{etiqueta}] {texto}".rstrip())

    def _invocar_llm(self, llm, mensajes, nombre):
        with self.traza.span(nombre, "LLM", modelo=config.MODELO_LLM) as sp:
            ai = llm.invoke(mensajes)
            m = _metricas_llm(ai)
            sp["atributos"].update(m)
        self._llm_llamadas.append(m)
        return ai

    def _normalizar_args(self, herramienta, args):
        params = list(herramienta.args.keys())
        if not isinstance(args, dict):
            args = {params[0]: str(args)}
        if set(args) <= set(params):
            return args
        requeridos = herramienta.args_schema.model_json_schema().get("required") or []
        obligatorios = [p for p in params if p in requeridos]
        if len(obligatorios) == 1 and len(args) == 1:
            return {obligatorios[0]: str(next(iter(args.values())))}
        return {k: v for k, v in args.items() if k in params}

    def _tool_calls_desde_texto(self, contenido):
        """Respaldo: llama3.2 a veces escribe la llamada como JSON en el texto."""
        m = re.search(r"\{.*\}", contenido or "", re.DOTALL)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
        nombre = data.get("name")
        args = data.get("parameters") or data.get("arguments") or data.get("args") or {}
        if nombre in self.herramientas:
            return [{"name": nombre, "args": args, "id": f"call_{uuid.uuid4().hex[:8]}"}]
        return []

    def _ejecutar(self, llamada, mensajes):
        nombre, args = llamada["name"], llamada.get("args", {})
        self._log("Action", f"{nombre}({json.dumps(args, ensure_ascii=False)})")
        clave = (nombre, json.dumps(args, sort_keys=True, ensure_ascii=False))
        with self.traza.span(nombre, tools.TIPO_SPAN.get(nombre, "TOOL")) as sp:
            if nombre not in self.herramientas:
                obs = f"ERROR: la herramienta '{nombre}' no existe. Disponibles: {', '.join(self.herramientas)}."
                sp["estado"] = "ERROR"
            elif clave in self._ejecutadas:
                obs = "Ya ejecutaste esta herramienta con los mismos argumentos. Usa la observación anterior y continúa."
            else:
                herramienta = self.herramientas[nombre]
                try:
                    obs = herramienta.invoke(self._normalizar_args(herramienta, args))
                except Exception as e:
                    obs = f"ERROR: argumentos inválidos para {nombre} ({e}). Corrige los parámetros."
                    sp["estado"] = "ERROR"
                self._ejecutadas[clave] = obs
                self._usadas.append(nombre)
            obs = str(obs)
            if nombre == "RAGQueryTool" and tools.estado_turno.get("rag"):
                r = tools.estado_turno["rag"]
                sp["atributos"].update({"zona": r["zona"], "distancia": r["mejor_distancia"],
                                        "fuente": r["mejor_fuente"]})
            if obs.startswith("ERROR"):
                sp["estado"] = "ERROR"
        self._log("Observation", obs)
        mensajes.append(ToolMessage(content=obs, tool_call_id=llamada["id"]))

    def _pasos_pendientes(self):
        prioridad = tools.estado_turno.get("prioridad")
        if not prioridad:
            consulta = tools.estado_turno.get("consulta", "")
            es_incidencia = tools.tipo_de_mensaje(consulta) == "INCIDENCIA" and len(consulta.split()) >= 4
            if es_incidencia and "ClasificarPrioridadTool" not in self._usadas:
                return ["ClasificarPrioridadTool"]
            return []
        return [n for n in tools.PASOS_OBLIGATORIOS[prioridad] if n not in self._usadas]

    @staticmethod
    def _separar_secciones(texto):
        """Los documentos siguen el formato 'Problema: causa. Solución: pasos'."""
        tipo, resto = texto.split(":", 1) if ":" in texto else (texto, "")
        if "Solución:" in resto:
            causa, solucion = resto.split("Solución:", 1)
        else:
            causa, solucion = "No especificada en la documentación.", resto
        return tipo.strip(), causa.strip(), solucion.strip()

    def _redactar_mensaje_cliente(self, tipo, causa, solucion):
        """El modelo redacta SOLO el mensaje al cliente, con la información del documento.
        [EFT] Si el modelo rechaza o responde vacío dos veces, NO se rellena en silencio:
        se marca y el caso pasa a REVISION_HUMANA."""
        prompt = PROMPT_MENSAJE_CLIENTE.format(tipo=tipo, causa=causa, solucion=solucion)
        motivo = None
        for intento in (1, 2):
            ai = self._invocar_llm(self.llm, [HumanMessage(prompt)], f"LLM.mensaje_cliente.intento{intento}")
            texto = re.sub(r"\[.*?\]", "", (ai.content or "")).strip().strip('"')
            texto = texto.split("\n\n")[0].strip()
            ok, motivo = quality.mensaje_valido(texto)
            self._calidad["intentos_mensaje"] = intento
            if ok:
                return texto, None
            self._log("Validador", f"Mensaje al cliente inválido ({motivo}) en el intento {intento}")
        return None, motivo

    def _armar_respuesta(self, prioridad, fuente, cuerpo):
        tipo, causa, solucion = self._separar_secciones(fuente["texto"])
        return (f"Prioridad: {prioridad}\n"
                f"1. Tipo de Problema: {tipo}\n"
                f"2. Posible Causa Raíz: {causa}\n"
                f"3. Pasos de Solución Recomendados: {solucion}\n"
                f"4. Fuentes Consultadas: [FUENTE: {fuente['fuente']}] (fuente {fuente['origen']})\n"
                f"5. Borrador de Respuesta para el Cliente:\nEstimado cliente,\n\n{cuerpo}\n\nEquipo de Soporte Telios")

    def _guardar_ticket(self, respuesta, estado_ticket, prioridad):
        with self.traza.span("TicketWriterTool", "TOOL", automatico=True) as sp:
            try:
                ticket_id, _ = tools.guardar_ticket(respuesta, estado_ticket, prioridad, trace_id=self.traza.trace_id)
                sp["atributos"]["ticket_id"] = ticket_id
                self._log("Ticket", f"{ticket_id} guardado con estado {estado_ticket}")
                return ticket_id
            except Exception as e:
                tools.estado_turno["error_ticket"] = f"{type(e).__name__}: {e}"
                sp["estado"] = "ERROR"
                sp["atributos"]["error"] = tools.estado_turno["error_ticket"]
                self._log("Error", f"No se pudo guardar el ticket: {e}")
                return None

    # ------------------------------------------------------------------ ciclo principal
    def atender(self, consulta, usar_historial=True, usar_cache=True, ruta_log=None,
                categoria="interactiva", caso_id=None, cliente_id=None, registrar=True):
        """Atiende una solicitud del técnico y devuelve la respuesta (str).
        El evento completo queda en self.ultimo_evento y en el log indicado."""
        cliente_id = cliente_id or self.cliente_id
        ruta_log = ruta_log or config.LOG_INTERACTIVO
        self.traza = observer.Traza(self.sesion_id)
        self.traza_decisiones, self._llm_llamadas = [], []
        self._ejecutadas, self._usadas = {}, []
        self._intervenciones = 0
        self._calidad = {"anclada_a_fuente": False, "mensaje_cliente": None, "mensaje_valido": None,
                         "motivo_invalidez": None, "rechazo_modelo": False, "reparada": False,
                         "cita_fuente_correcta": None, "fuentes_inventadas": [],
                         "respuesta_modelo_formato_ok": None, "respuesta_modelo_cita_ok": None,
                         "intentos_mensaje": 0}
        estado, respuesta, error, fuente_usada = "ERROR_EJECUCION", "", None, None
        seguridad = {"bloqueado": False, "motivo": None, "detalle": None}
        cache_info = {"consultada": False, "hit": False, "guardada": False}
        iteraciones, limite, turnos_previos, tipo_msj = 0, False, 0, None
        pii = {}
        limpia = ""

        try:
            # 1. Anonimización de la entrada
            with self.traza.span("Anonimizador", "GUARDRAIL", etapa="entrada") as sp:
                limpia, pii = anonimizar(consulta)
                sp["atributos"]["pii_ocultados"] = sum(pii.values())
            if limpia != consulta:
                self._log("Guardrail", f"Anonimización -> {limpia}")
            tools.reiniciar_estado(limpia, self.ultima_incidencia,
                                   self.memoria.ultima_respuesta() if usar_historial else "")
            tools.estado_turno["trace_id"] = self.traza.trace_id
            tipo_msj = tools.tipo_de_mensaje(limpia)

            # 2. Guardrail de entrada
            with self.traza.span("Guardrail.entrada", "GUARDRAIL") as sp:
                seguridad = evaluar_entrada(limpia)
                sp["atributos"].update(seguridad)
            if seguridad["bloqueado"]:
                self._log("Guardrail", f"Solicitud bloqueada: {seguridad['motivo']}")
                estado = "BLOQUEADO_SEGURIDAD"
                respuesta = (f"Solicitud bloqueada por política de seguridad ({seguridad['motivo']}). "
                             "No se envió al modelo. Un supervisor puede revisarla en la traza.")
                return self._cerrar(locals())

            # 3. Memoria de corto plazo
            historial = self.memoria.mensajes() if usar_historial else []
            turnos_previos = len(historial) // 2
            if historial:
                self._log("Memoria", f"Se reinyectan {turnos_previos} turno(s) previos de la sesión")

            # 4. Caché (solo incidencias nuevas)
            q_norm = memory.normalizar_consulta(limpia)
            if usar_cache and tipo_msj == "INCIDENCIA":
                with self.traza.span("Cache.consulta", "TOOL", cliente_id=cliente_id) as sp:
                    hit = cache.consultar(q_norm, cliente_id)
                    sp["atributos"]["hit"] = bool(hit)
                cache_info.update({"consultada": True, "hit": bool(hit)})
                if hit:
                    self._log("Caché", f"Respuesta validada reutilizada (fuente {hit['fuente']})")
                    estado, respuesta, fuente_usada = "RESPONDIDO_CACHE", hit["respuesta"], hit["fuente"]
                    tools.estado_turno["prioridad"] = hit.get("prioridad")
                    tools.estado_turno["rag"] = {"zona": "ACEPTADO", "mejor_distancia": hit.get("distancia"),
                                                 "segunda_distancia": None, "mejor_fuente": hit["fuente"],
                                                 "fragmentos": []}
                    self._calidad.update({"anclada_a_fuente": True, "cita_fuente_correcta": True,
                                          "mensaje_valido": True, "mensaje_cliente": hit.get("mensaje_cliente")})
                    self.ultima_incidencia = {"consulta": limpia, "prioridad": hit.get("prioridad")}
                    self.memoria.agregar(limpia, respuesta)
                    return self._cerrar(locals())

            # 5. Ciclo ReAct
            mensajes = [SystemMessage(PROMPT_SISTEMA), *historial, HumanMessage(limpia)]
            respuesta_modelo = None
            for iteracion in range(1, config.MAX_ITERACIONES + 1):
                iteraciones = iteracion
                with self.traza.span(f"ReAct.iteracion_{iteracion}", "CHAIN"):
                    ai = self._invocar_llm(self.llm_con_tools, mensajes, "LLM.razonamiento")
                    llamadas = ai.tool_calls or self._tool_calls_desde_texto(ai.content)
                    if not ai.tool_calls and llamadas:
                        ai = AIMessage(content="", tool_calls=llamadas)
                    if not llamadas:
                        pendientes = self._pasos_pendientes()
                        if pendientes:
                            self._intervenciones += 1
                            self._log("Supervisor", f"El modelo quiso responder sin completar el plan; faltan: "
                                                    f"{', '.join(pendientes)}. Se ejecutan.")
                            forzadas = [{"name": n, "args": {"query": limpia} if n != "ClasificarPrioridadTool"
                                         else {"incidencia": limpia}, "id": f"plan_{uuid.uuid4().hex[:8]}"}
                                        for n in pendientes]
                            mensajes.append(AIMessage(content="", tool_calls=forzadas))
                            for llamada in forzadas:
                                self._ejecutar(llamada, mensajes)
                        else:
                            mensajes.append(ai)
                            respuesta_modelo = (ai.content or "").strip()
                            self._log("Decisión", f"Iteración {iteracion}: el modelo responde sin más herramientas")
                            break
                    else:
                        mensajes.append(ai)
                        if ai.content and ai.content.strip():
                            self._log("Thought", ai.content.strip())
                        for llamada in llamadas:
                            self._ejecutar(llamada, mensajes)

                rag = tools.estado_turno.get("rag")
                if tools.estado_turno.get("contexto_bloqueado") or (rag and rag["zona"] != "ACEPTADO"):
                    if not tools.estado_turno.get("prioridad"):
                        p, motivo = tools.clasificar(limpia)
                        tools.estado_turno.update({"prioridad": p, "motivo_prioridad": motivo})
                        self._intervenciones += 1
                        self._log("Supervisor", f"La incidencia no se había clasificado; prioridad asignada: {p}")
                    self._log("Decisión", "Sin evidencia suficiente: se detiene la generación (no se deja inventar al modelo)")
                    break
                if tools.estado_turno.get("prioridad") and rag and rag["zona"] == "ACEPTADO" \
                        and not self._pasos_pendientes():
                    # Plan completo y evidencia aceptada: no hace falta otra vuelta del modelo.
                    break
            else:
                limite = True
                self._log("Límite", f"Se alcanzó el máximo de {config.MAX_ITERACIONES} iteraciones")

            # Cumplimiento del propio modelo (observabilidad): ¿citó bien y usó el formato?
            if respuesta_modelo:
                citas = {c.strip() for c in _RX_CITA.findall(respuesta_modelo)}
                self._calidad["respuesta_modelo_formato_ok"] = all(
                    s in respuesta_modelo for s in ("1.", "2.", "3.", "4.", "5."))
                self._calidad["respuesta_modelo_cita_ok"] = bool(citas) and citas <= memory.fuentes_disponibles()

            # 6. Decisión según la evidencia
            prioridad = tools.estado_turno.get("prioridad")
            rag = tools.estado_turno.get("rag")
            if tools.estado_turno.get("contexto_bloqueado"):
                seguridad = tools.estado_turno["contexto_bloqueado"]
                estado = "BLOQUEADO_SEGURIDAD"
                respuesta = "El documento recuperado contenía instrucciones sospechosas y se bloqueó. Revisión manual."
            elif rag and rag["zona"] == "ACEPTADO" and prioridad:
                fuente = rag["fragmentos"][0]
                fuente_usada = fuente["fuente"]
                tipo, causa, solucion = self._separar_secciones(fuente["texto"])
                cuerpo, motivo = self._redactar_mensaje_cliente(tipo, causa, solucion)
                self._calidad.update({"anclada_a_fuente": True, "mensaje_valido": cuerpo is not None,
                                      "motivo_invalidez": motivo, "cita_fuente_correcta": True})
                if cuerpo is None:
                    self._calidad["rechazo_modelo"] = motivo == "RECHAZO_MODELO"
                    estado = "REVISION_HUMANA"
                    respuesta = self._armar_respuesta(prioridad, fuente,
                                                      "[Mensaje pendiente: el modelo no generó un texto válido; "
                                                      "lo debe redactar el técnico]")
                    self._guardar_ticket(respuesta, "REVISION_HUMANA", prioridad)
                else:
                    self._calidad["mensaje_cliente"] = cuerpo
                    estado = "RESPONDIDO_RAG"
                    respuesta = self._armar_respuesta(prioridad, fuente, cuerpo)
                    if prioridad == "ALTA" and not tools.estado_turno["tickets_guardados"]:
                        self._guardar_ticket(respuesta, "BORRADOR_RESPUESTA", prioridad)  # plan ALTA
                self._log("Decisión", f"Respuesta anclada a {fuente_usada} (fuente {fuente['origen']})")
            elif rag and rag["zona"] == "REVISION":
                estado = "REVISION_HUMANA"
                respuesta = tools.respuesta_revision_humana(
                    prioridad, f"Similitud dudosa con {rag['mejor_fuente']} (distancia {rag['mejor_distancia']}).")
                self._guardar_ticket(respuesta, "REVISION_HUMANA", prioridad)
            elif rag and rag["zona"] == "SIN_INFO":
                respuesta = tools.respuesta_sin_informacion(prioridad)
                if prioridad == "BAJA":
                    estado = "EN_ESPERA_INFO"
                else:
                    estado = "ESCALADO_NIVEL_3"
                    self._guardar_ticket(respuesta, "ESCALADO", prioridad)
            elif tools.estado_turno.get("ultimo_ticket") and not prioridad:
                t = tools.estado_turno["ultimo_ticket"]
                estado = "TICKET_GUARDADO"
                respuesta = f"Listo. El ticket {t['id']} quedó guardado con estado {t['estado']}.\nIncidencia: {t['consulta']}"
            elif respuesta_modelo and not prioridad:
                ok, motivo = quality.mensaje_valido(respuesta_modelo)
                self._calidad.update({"mensaje_valido": ok, "motivo_invalidez": motivo,
                                      "rechazo_modelo": motivo == "RECHAZO_MODELO", "mensaje_cliente": respuesta_modelo})
                estado = "SEGUIMIENTO" if ok else "REVISION_HUMANA"
                respuesta = respuesta_modelo if ok else ("No pude reformular la respuesta de forma confiable. "
                                                         "Revise el borrador anterior.")
            else:
                estado = "REVISION_HUMANA"
                respuesta = ("No pude completar el análisis de forma confiable. "
                             "Se recomienda revisión manual por un técnico de Nivel 2.")
                self._guardar_ticket(respuesta, "REVISION_HUMANA", prioridad)

            if tools.estado_turno.get("error_ticket"):
                estado = "ERROR_REGISTRO"
                respuesta += "\n\n[ATENCIÓN] El ticket no se pudo registrar; el caso NO queda resuelto."

            # 7. Validación de la salida
            with self.traza.span("Validador.salida", "GUARDRAIL") as sp:
                respuesta, n_pii = sanear_para_guardar(respuesta)
                citas = {c.strip() for c in _RX_CITA.findall(respuesta)}
                self._calidad["fuentes_inventadas"] = sorted(citas - memory.fuentes_disponibles())
                tools.estado_turno["pii_salida"] += n_pii
                sp["atributos"].update({"pii_salida": n_pii, "fuentes_inventadas": len(self._calidad["fuentes_inventadas"])})

            # Caché: solo respuestas validadas
            if usar_cache and estado == "RESPONDIDO_RAG":
                cache_info["guardada"] = cache.guardar(q_norm, cliente_id, respuesta, fuente_usada,
                                                       rag["mejor_distancia"], prioridad, self._calidad)

            if prioridad:
                self.ultima_incidencia = {"consulta": limpia, "prioridad": prioridad}
            self.memoria.agregar(limpia, respuesta)
        except Exception as e:
            estado = "ERROR_EJECUCION"
            error = f"{type(e).__name__}: {e}"
            respuesta = f"Error interno del agente: {error}. Revise que Ollama esté en ejecución."
            self._log("Error", error)
        return self._cerrar(locals())

    # ------------------------------------------------------------------ cierre y registro
    def _cerrar(self, v):
        estado, respuesta = v["estado"], v["respuesta"]
        et = tools.estado_turno
        rag = et.get("rag") or {}
        fuente_usada = v.get("fuente_usada")
        origen = next((f["origen"] for f in rag.get("fragmentos", []) if f["fuente"] == fuente_usada), None)
        cierre = self.traza.cerrar("ERROR" if estado.startswith("ERROR") else "OK")
        llms = self._llm_llamadas
        con_tps = [m["tokens_por_segundo"] for m in llms if m.get("tokens_por_segundo")]
        tipo_error = None
        if estado.startswith("ERROR"):
            tipo_error = "TECNICO"
        elif self._calidad.get("rechazo_modelo"):
            tipo_error = "RECHAZO_MODELO"
        consulta_limpia = v.get("limpia") or ""
        respuesta_limpia, _ = sanear_para_guardar(respuesta)
        evento = {
            "session_id": self.sesion_id, "trace_id": self.traza.trace_id, "timestamp": self.traza.inicio_iso,
            "version_agente": config.VERSION_AGENTE, "modelo": config.MODELO_LLM,
            "categoria": v.get("categoria"), "caso_id": v.get("caso_id"), "cliente_id": v.get("cliente_id"),
            "equipo": self._equipo,
            "consulta_sanitizada": consulta_limpia[:300], "tipo_mensaje": v.get("tipo_msj"),
            "pii_entrada": v.get("pii") or {}, "total_pii_ocultados": sum((v.get("pii") or {}).values()),
            "pii_salida": et.get("pii_salida", 0),
            "prioridad": et.get("prioridad"), "motivo_prioridad": et.get("motivo_prioridad"),
            "estado": estado,
            "plan": {"herramientas_usadas": list(self._usadas), "iteraciones": v.get("iteraciones", 0),
                     "intervenciones_supervisor": self._intervenciones, "limite_alcanzado": v.get("limite", False)},
            "memoria": {"turnos_reinyectados": v.get("turnos_previos", 0),
                        "casos_previos_encontrados": len(et.get("casos_previos") or [])},
            "rag": {"zona": rag.get("zona"), "mejor_distancia": rag.get("mejor_distancia"),
                    "segunda_distancia": rag.get("segunda_distancia"), "mejor_fuente": rag.get("mejor_fuente"),
                    "fuente_usada": fuente_usada, "origen_fuente": origen,
                    "umbral_aceptar": config.UMBRAL_ACEPTAR, "umbral_revision": config.UMBRAL_REVISION},
            "cache": v.get("cache_info"),
            "llm": {"llamadas": len(llms), "tokens_entrada": sum(m["tokens_entrada"] for m in llms),
                    "tokens_salida": sum(m["tokens_salida"] for m in llms),
                    "ttft_ms": llms[0]["ttft_ms"] if llms else None,
                    "tokens_por_segundo": round(sum(con_tps) / len(con_tps), 2) if con_tps else None,
                    "carga_modelo_ms": round(sum(m["carga_modelo_ms"] or 0 for m in llms), 2) if llms else None},
            "seguridad": v.get("seguridad"),
            "calidad": dict(self._calidad),
            "ticket": {"guardado": bool(et.get("tickets_guardados")) and not et.get("error_ticket"),
                       "id": (et.get("ultimo_ticket") or {}).get("id"),
                       "estado": (et.get("ultimo_ticket") or {}).get("estado"), "error": et.get("error_ticket")},
            "latencias_ms": {"anonimizacion": self.traza.duracion_nombre("Anonimizador"),
                             "guardrails": self.traza.duracion_tipo("GUARDRAIL"),
                             "cache": self.traza.duracion_nombre("Cache.consulta"),
                             "recuperacion": self.traza.duracion_tipo("RETRIEVER"),
                             "llm": self.traza.duracion_tipo("LLM"),
                             "herramientas": self.traza.duracion_tipo("TOOL"),
                             "total": cierre["total_ms"]},
            "recursos": observer.recursos_actuales(),
            "error": {"tipo": tipo_error, "detalle": v.get("error")},
            "decisiones": [f"[{e}] {t[:200]}" for e, t in self.traza_decisiones],
            "respuesta": respuesta_limpia[:2500],
            "evaluacion": None,
            "spans": cierre["spans"],
        }
        self.ultimo_evento = evento
        if v.get("registrar", True):
            observer.registrar(evento, v.get("ruta_log") or config.LOG_INTERACTIVO)
        return respuesta

    # ------------------------------------------------------------------ cola priorizada
    def procesar_cola(self, incidencias, **kwargs):
        """Ordena varias incidencias por prioridad (ALTA > MEDIA > BAJA, empate = orden de
        llegada) y las atiende en ese orden (planificación de la materia 2.3)."""
        clasificadas = []
        for i, texto in enumerate(incidencias):
            limpia, _ = anonimizar(texto)
            prioridad, motivo = tools.clasificar(limpia)
            clasificadas.append({"orden_llegada": i + 1, "texto": texto, "prioridad": prioridad, "motivo": motivo})
        plan = sorted(clasificadas, key=lambda c: (ORDEN_PRIORIDAD[c["prioridad"]], c["orden_llegada"]))
        if self.verbose:
            print("\n[Plan] Orden de atención según prioridad:")
            for paso, c in enumerate(plan, 1):
                print(f"  {paso}. [{c['prioridad']}] (llegó #{c['orden_llegada']}) {anonimizar(c['texto'])[0][:80]}")
        resultados = []
        for paso, c in enumerate(plan, 1):
            if self.verbose:
                print(f"\n{'-' * 60}\n[Cola] Atendiendo {paso}/{len(plan)} - prioridad {c['prioridad']}\n{'-' * 60}")
            respuesta = self.atender(c["texto"], usar_historial=False, categoria="cola", **kwargs)
            resultados.append({**c, "estado": self.ultimo_evento["estado"], "respuesta": respuesta})
        return resultados
