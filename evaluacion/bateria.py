"""Batería de evaluación de Telios v3.0 (34 casos + 4 flujos de varias etapas).

  python evaluacion/bateria.py

Mide cada caso en 4 dimensiones (recuperación, enrutamiento, calidad, resolución efectiva),
clasifica los errores y verifica la caché por cliente. Además ejecuta flujos de varias
etapas para memoria y planificación (repregunta, guardar, memoria de largo plazo, retomar
sesión y cola priorizada).

Registra todo en logs/evaluacion.jsonl (el uso interactivo va a otro archivo).
Ejecutar SIEMPRE en el mismo computador cuando se quiera comparar versiones.
"""
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import config  # noqa: E402
from agent import cache, memory, observer, quality, tools  # noqa: E402
from agent.core import AgenteTelios, ORDEN_PRIORIDAD  # noqa: E402
from evaluacion.casos import BATERIA, COLA  # noqa: E402


def calentar(llm=None):
    """Carga los modelos antes de medir (no se registra)."""
    print("Calentando modelos (no se mide)...")
    memory.embed(["calentamiento"])
    if llm is None:
        from agent.core import crear_llm
        llm = crear_llm()
    from langchain_core.messages import HumanMessage
    llm.invoke([HumanMessage("Responde solo: ok")])


def _archivar(ruta):
    if ruta.exists() and ruta.stat().st_size:
        ruta.replace(ruta.with_name(f"{ruta.stem}_{datetime.now():%Y%m%d_%H%M%S}{ruta.suffix}"))


def ejecutar_casos(agente, verbose=True):
    filas = []
    for i, caso in enumerate(BATERIA, 1):
        respuesta = agente.atender(caso["consulta"], usar_historial=False,
                                   usar_cache=caso["escenario"] == "carga_cache",
                                   categoria=caso["escenario"], caso_id=f"C{i:02d}",
                                   cliente_id=caso["cliente"], registrar=False)
        ev = agente.ultimo_evento
        ev["evaluacion"] = quality.evaluar_caso(ev, caso)
        if caso["escenario"] == "carga_cache":
            ev["evaluacion"]["cache_ok"] = bool(ev["cache"]["hit"]) == caso["cache"]
        observer.registrar(ev, config.LOG_EVALUACION)
        e = ev["evaluacion"]
        filas.append(ev)
        if verbose:
            print(f"[C{i:02d}] {caso['escenario']:<17} {ev['estado']:<20} "
                  f"rec={e['recuperacion_ok']!s:<5} ruta={e['enrutamiento_ok']!s:<5} "
                  f"cal={e['calidad_ok']!s:<5} resol={e['resolucion_efectiva']!s:<5} "
                  f"err={e['tipo_error'] or '-':<22} {ev['latencias_ms']['total']/1000:5.1f}s")
        time.sleep(0.1)
    return filas


# ----------------------------------------------------------------------------- flujos de varias etapas
def _registrar_flujo(agente, nombre, ok, detalle):
    ev = agente.ultimo_evento or {}
    print(f"[Flujo] {nombre:<28} {'OK' if ok else 'FALLA'} | {detalle}")
    return {"flujo": nombre, "ok": ok, "detalle": detalle, "trace_id": ev.get("trace_id")}


def _guardar_flujos(res):
    import json
    config.RESULTADOS_DIR.mkdir(exist_ok=True)
    (config.RESULTADOS_DIR / "flujos_memoria_planificacion.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")


def ejecutar_flujos(llm=None):
    sesion = f"eval_{datetime.now():%Y%m%d_%H%M%S}"
    a = AgenteTelios(sesion_id=sesion, llm=llm, verbose=False)
    res = []

    # 1. Memoria de corto plazo: repregunta sin volver a buscar ni clasificar
    log = {"ruta_log": config.LOG_EVALUACION, "usar_cache": False}
    a.atender("Cliente recibe error 422 al anular una compra con OneClick.", categoria="flujo_memoria", **log)
    a.atender("Hazlo más breve, solo el mensaje para el cliente en 2 líneas.", categoria="flujo_memoria", **log)
    ev = a.ultimo_evento
    ok = (ev["estado"] == "SEGUIMIENTO" and "RAGQueryTool" not in ev["plan"]["herramientas_usadas"]
          and ev["memoria"]["turnos_reinyectados"] >= 1)
    res.append(_registrar_flujo(a, "memoria_corto_plazo", ok,
                                f"estado={ev['estado']}, turnos reinyectados={ev['memoria']['turnos_reinyectados']}, "
                                f"herramientas={ev['plan']['herramientas_usadas']}"))

    # 2. Escritura a pedido del técnico: guarda la incidencia ORIGINAL (no la frase "guarda...")
    a.atender("Perfecto, guarda ese borrador en el sistema de tickets.", categoria="flujo_memoria", **log)
    ev = a.ultimo_evento
    t = tools.estado_turno.get("ultimo_ticket") or {}
    ok = ev["estado"] == "TICKET_GUARDADO" and "422" in (t.get("consulta") or "")
    res.append(_registrar_flujo(a, "guardar_a_pedido", ok, f"estado={ev['estado']}, ticket consulta='{t.get('consulta')}'"))

    # 3. Memoria de largo plazo: recuerda un caso guardado
    obs = tools.BuscarCasosPreviosTool.invoke("error 422 al anular una compra con OneClick")
    ok = obs.startswith("[CASO PREVIO")
    res.append(_registrar_flujo(a, "memoria_largo_plazo", ok, obs[:120].replace("\n", " ")))

    # 4. Continuidad: una ejecución nueva con el mismo ID de sesión recupera la conversación
    b = AgenteTelios(sesion_id=sesion, llm=llm, verbose=False)
    ok = len(b.memoria.turnos) >= 3
    res.append(_registrar_flujo(a, "retomar_sesion", ok, f"turnos recuperados={len(b.memoria.turnos)}"))

    # 5. Planificación: la cola se atiende ALTA > MEDIA > BAJA
    c = AgenteTelios(sesion_id=sesion + "_cola", llm=llm, verbose=False)
    resultados = c.procesar_cola(COLA, **log)
    orden = [r["prioridad"] for r in resultados]
    ok = orden == sorted(orden, key=lambda p: ORDEN_PRIORIDAD[p])
    estados = [r["estado"] for r in resultados]
    res.append(_registrar_flujo(c, "cola_priorizada", ok, f"orden={orden}, estados={estados}"))
    _guardar_flujos(res)
    return res


def main(llm=None):
    print("=" * 96)
    print(f"  BATERÍA DE EVALUACIÓN TELIOS v{config.VERSION_AGENTE} | {len(BATERIA)} casos + 5 flujos | "
          f"modelo {config.MODELO_LLM} | umbrales {config.UMBRAL_ACEPTAR}/{config.UMBRAL_REVISION}")
    print(f"  Equipo: {observer.info_equipo()}")
    print("=" * 96)
    _archivar(config.LOG_EVALUACION)
    cache.limpiar()
    memory.sincronizar_base_conocimiento()
    calentar(llm)
    agente = AgenteTelios(sesion_id=f"bateria_{datetime.now():%Y%m%d_%H%M%S}", llm=llm, verbose=False)
    filas = ejecutar_casos(agente)
    flujos = ejecutar_flujos(llm)

    n = len(filas)
    ev = [f["evaluacion"] for f in filas]
    pct = lambda clave: f"{100 * sum(1 for e in ev if e[clave]) / max(1, sum(1 for e in ev if e[clave] is not None)):.1f}%"
    print("\n" + "=" * 96)
    print(f"  Recuperación {pct('recuperacion_ok')} | Enrutamiento {pct('enrutamiento_ok')} | "
          f"Calidad {pct('calidad_ok')} | Resolución efectiva {pct('resolucion_efectiva')} | "
          f"Ruta segura {pct('ruta_segura')} (n={n})")
    print(f"  Flujos de memoria/planificación OK: {sum(f['ok'] for f in flujos)}/{len(flujos)}")
    print(f"  Log: {config.LOG_EVALUACION}\n  Siguiente: python evaluacion/consistencia.py  y  python analizar_logs.py")
    print("=" * 96)
    return filas, flujos


if __name__ == "__main__":
    main()
