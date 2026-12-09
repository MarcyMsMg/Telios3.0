"""Prueba prolongada de recursos (retroalimentación EP3: "las muestras de memoria y CPU no
permiten afirmar que no existen fugas ni determinar el uso de la GPU").

  python evaluacion/prueba_prolongada.py --n 60

Ejecuta N solicitudes seguidas (sin caché) y registra, en cada una, la RAM del proceso
Python, la RAM de Ollama y la VRAM que Ollama reporta para el modelo cargado (ollama ps).
Al final calcula la pendiente de la RAM (MB por solicitud): una pendiente cercana a 0
indica que no hay crecimiento sostenido de memoria en ese periodo.
"""
import argparse
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import config  # noqa: E402
from agent import memory, observer  # noqa: E402
from agent.core import AgenteTelios  # noqa: E402

CONSULTAS = ["Webpay responde error 401 en producción.", "Error 422 al anular con OneClick.",
             "¿Dónde cambio la razón social?", "La impresora no imprime boletas."]


def pendiente(y):
    x = list(range(len(y)))
    mx, my = statistics.mean(x), statistics.mean(y)
    den = sum((a - mx) ** 2 for a in x)
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / den if den else 0.0


def main(n=60, llm=None):
    memory.sincronizar_base_conocimiento()
    agente = AgenteTelios(sesion_id="prolongada", llm=llm, verbose=False)
    if config.LOG_PROLONGADA.exists():
        config.LOG_PROLONGADA.unlink()
    ram_py, ram_ol, vram, lat = [], [], [], []
    for i in range(n):
        agente.atender(CONSULTAS[i % len(CONSULTAS)], usar_historial=False, usar_cache=False,
                       categoria="prolongada", ruta_log=config.LOG_PROLONGADA)
        r = agente.ultimo_evento["recursos"]
        ram_py.append(r["ram_proceso_mb"]); ram_ol.append(r["ram_ollama_mb"]); vram.append(r["vram_modelos_mb"])
        lat.append(agente.ultimo_evento["latencias_ms"]["total"])
        if (i + 1) % 10 == 0:
            print(f"{i + 1}/{n} | RAM Python {ram_py[-1]:.0f} MB | RAM Ollama {ram_ol[-1]:.0f} MB | VRAM {vram[-1]:.0f} MB")
    mitad = n // 2
    eq = observer.info_equipo()
    lineas = [f"# Prueba prolongada de recursos ({n} solicitudes)", "",
              f"Equipo `{eq['equipo']}` ({eq['procesador']}, {eq['ram_total_gb']} GB RAM)", "",
              "| Métrica | Primera mitad (prom.) | Segunda mitad (prom.) | Pendiente (MB/solicitud) |", "|---|---|---|---|",
              f"| RAM proceso Python | {statistics.mean(ram_py[:mitad]):.1f} | {statistics.mean(ram_py[mitad:]):.1f} | {pendiente(ram_py):+.3f} |",
              f"| RAM procesos Ollama | {statistics.mean(ram_ol[:mitad]):.1f} | {statistics.mean(ram_ol[mitad:]):.1f} | {pendiente(ram_ol):+.3f} |",
              f"| VRAM del modelo (ollama ps) | {statistics.mean(vram[:mitad]):.1f} | {statistics.mean(vram[mitad:]):.1f} | {pendiente(vram):+.3f} |",
              f"| Latencia (ms) | {statistics.mean(lat[:mitad]):.0f} | {statistics.mean(lat[mitad:]):.0f} | {pendiente(lat):+.1f} |", "",
              f"- Uso de GPU: {'SÍ, el modelo tiene memoria asignada en GPU' if max(vram) > 0 else 'NO se detectó VRAM: el modelo corre en CPU (o Ollama no reporta VRAM)'}.",
              "- Interpretación: una pendiente de RAM cercana a 0 indica que no hubo crecimiento sostenido de memoria "
              "durante esta prueba. No demuestra la ausencia total de fugas en periodos más largos."]
    config.RESULTADOS_DIR.mkdir(exist_ok=True)
    (config.RESULTADOS_DIR / "prueba_prolongada.md").write_text("\n".join(lineas), encoding="utf-8")
    print("\n".join(lineas))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=60)
    main(ap.parse_args().n)
