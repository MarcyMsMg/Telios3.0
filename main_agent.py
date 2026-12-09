"""Telios v3.0 — interfaz de línea de comandos para el técnico de soporte.

Uso:
  python main_agent.py                       # nueva sesión
  python main_agent.py --sesion ID           # retoma una sesión (memoria de corto plazo)
  python main_agent.py --cola archivo.json   # atiende varias incidencias ordenadas por prioridad
  python main_agent.py --cliente pyme_A      # contexto del cliente (afecta la caché)

Comandos dentro de la sesión: memoria | traza | cola | salir
Las ejecuciones interactivas se registran en logs/interactivo.jsonl (no se mezclan con la evaluación).
"""
import argparse
import json
import sys

import config
from agent import memory
from agent.core import AgenteTelios

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def iniciar_agente(sesion=None, cliente="general", verbose=True):
    n_kb = memory.sincronizar_base_conocimiento()
    n_mem = memory.sincronizar_tickets_previos()
    agente = AgenteTelios(sesion_id=sesion, verbose=verbose, cliente_id=cliente)
    return agente, n_kb, n_mem


def mostrar_traza(evento):
    print(f"\nsession_id={evento['session_id']}  trace_id={evento['trace_id']}  estado={evento['estado']}")
    for s in evento["spans"]:
        nivel = 0 if s["parent_span_id"] is None else 1 + (0 if s["nombre"].startswith("ReAct") else 0)
        print(f"  {'  ' * nivel}{s['tipo']:<9} {s['nombre']:<32} {s['duracion_ms']:>9.1f} ms  {s['estado']}")


def main():
    p = argparse.ArgumentParser(description="Telios v3.0 - agente de soporte NubePyme")
    p.add_argument("--sesion")
    p.add_argument("--cola")
    p.add_argument("--cliente", default="general")
    args = p.parse_args()

    print("=" * 64 + f"\n   TELIOS v{config.VERSION_AGENTE} - AGENTE DE SOPORTE NUBEPYME (NIVEL 2)\n" + "=" * 64)
    try:
        agente, n_kb, n_mem = iniciar_agente(args.sesion, args.cliente)
    except Exception as e:
        print(f"[ERROR] No se pudo iniciar (¿Ollama está corriendo con {config.MODELO_LLM} y {config.EMBED_MODEL}?): {e}")
        sys.exit(1)
    print(f"[OK] Modelo {config.MODELO_LLM} | base de conocimiento: {n_kb} fragmentos | "
          f"casos en memoria de largo plazo: {n_mem}\n[SESIÓN] {agente.sesion_id} "
          f"({len(agente.memoria.turnos)} turnos recordados) | cliente: {args.cliente}")

    if args.cola:
        agente.procesar_cola(json.loads(open(args.cola, encoding="utf-8").read()))
        return
    print("Comandos: memoria | traza | cola | salir\n")
    while True:
        try:
            consulta = input("\nTécnico de Soporte > ").strip()
        except (EOFError, KeyboardInterrupt):
            consulta = "salir"
        if not consulta:
            continue
        if consulta.lower() in ("salir", "exit"):
            print(f"\nSesión guardada. Para retomarla: python main_agent.py --sesion {agente.sesion_id}")
            break
        if consulta.lower() == "memoria":
            for i, t in enumerate(agente.memoria.turnos[-config.VENTANA_K:], 1):
                print(f"  {i}. Técnico: {t['tecnico'][:80]}\n     Agente: {t['agente'][:80]}")
            continue
        if consulta.lower() == "traza":
            if agente.ultimo_evento:
                mostrar_traza(agente.ultimo_evento)
            continue
        if consulta.lower() == "cola":
            agente.procesar_cola(json.loads((config.BASE_DIR / "evaluacion" / "cola_incidencias.json")
                                            .read_text(encoding="utf-8")))
            continue
        print("\n> Telios razonando...")
        respuesta = agente.atender(consulta)
        ev = agente.ultimo_evento
        print(f"\n[{ev['estado']} | prioridad {ev['prioridad']} | {ev['latencias_ms']['total']/1000:.1f} s]\n{respuesta}")


if __name__ == "__main__":
    main()
