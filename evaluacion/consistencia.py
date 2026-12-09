"""Prueba de CONSISTENCIA de Telios (retroalimentación EP3: "la consistencia del formato no
es equivalente a la consistencia de las respuestas").

  python evaluacion/consistencia.py --repeticiones 5

Repite cada consulta N veces SIN caché y SIN historial, en el mismo equipo, y compara:
  - la DECISIÓN (estado final) y el DOCUMENTO usado en cada repetición;
  - el CONTENIDO del mensaje al cliente: similitud entre repeticiones (difflib, 0 a 1)
    y cobertura de hechos clave;
  - la variación de la latencia (coeficiente de variación).
Diseño inspirado en el Laboratorio 3 del curso: rondas separadas, orden rotado y sin
convertir errores en éxitos.
"""
import argparse
import itertools
import statistics
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import pandas as pd  # noqa: E402

import config  # noqa: E402
from agent import memory, observer, quality  # noqa: E402
from agent.core import AgenteTelios  # noqa: E402
from evaluacion.casos import CONSISTENCIA  # noqa: E402


def similitud_media(textos):
    textos = [t for t in textos if t]
    if len(textos) < 2:
        return None
    pares = list(itertools.combinations(textos, 2))
    return round(sum(SequenceMatcher(None, a, b).ratio() for a, b in pares) / len(pares), 3)


def main(repeticiones=5, llm=None):
    memory.sincronizar_base_conocimiento()
    agente = AgenteTelios(sesion_id="consistencia", llm=llm, verbose=False)
    if config.LOG_CONSISTENCIA.exists():
        config.LOG_CONSISTENCIA.unlink()
    registros = {i: [] for i in range(len(CONSISTENCIA))}
    for ronda in range(repeticiones):
        orden = list(range(len(CONSISTENCIA)))
        orden = orden[ronda % len(orden):] + orden[:ronda % len(orden)]  # rota el orden entre rondas
        print(f"Ronda {ronda + 1}/{repeticiones}")
        for i in orden:
            caso = CONSISTENCIA[i]
            agente.atender(caso["consulta"], usar_historial=False, usar_cache=False, categoria="consistencia",
                           caso_id=f"K{i + 1}", registrar=False)
            ev = agente.ultimo_evento
            ev["evaluacion"] = quality.evaluar_caso(ev, caso)
            ev["evaluacion"]["ronda"] = ronda + 1
            observer.registrar(ev, config.LOG_CONSISTENCIA)
            registros[i].append(ev)

    filas = []
    for i, evs in registros.items():
        caso = CONSISTENCIA[i]
        estados = Counter(e["estado"] for e in evs)
        fuentes = Counter(e["rag"]["fuente_usada"] for e in evs)
        mensajes = [e["calidad"].get("mensaje_cliente") for e in evs]
        cobert = [e["evaluacion"]["cobertura_hechos"] for e in evs if e["evaluacion"]["cobertura_hechos"] is not None]
        lat = [e["latencias_ms"]["total"] for e in evs]
        filas.append({
            "caso": f"K{i + 1}", "consulta": caso["consulta"][:60], "decision_esperada": caso["decision"],
            "repeticiones": len(evs),
            "estado_modal": estados.most_common(1)[0][0],
            "consistencia_decision_%": round(100 * estados.most_common(1)[0][1] / len(evs), 1),
            "consistencia_fuente_%": round(100 * fuentes.most_common(1)[0][1] / len(evs), 1),
            "similitud_contenido": similitud_media(mensajes),
            "cobertura_hechos_prom": round(statistics.mean(cobert), 3) if cobert else None,
            "resolucion_efectiva_%": round(100 * sum(e["evaluacion"]["resolucion_efectiva"] for e in evs) / len(evs), 1),
            "latencia_prom_s": round(statistics.mean(lat) / 1000, 2),
            "latencia_cv_%": round(100 * statistics.pstdev(lat) / statistics.mean(lat), 1) if statistics.mean(lat) else None,
        })
    df = pd.DataFrame(filas)
    config.RESULTADOS_DIR.mkdir(exist_ok=True)
    df.to_csv(config.RESULTADOS_DIR / "consistencia.csv", index=False)
    equipo = observer.info_equipo()
    md = [f"# Consistencia de Telios v{config.VERSION_AGENTE}", "",
          f"{repeticiones} repeticiones por consulta, sin caché y sin historial, en el equipo "
          f"`{equipo['equipo']}` ({equipo['procesador']}, {equipo['ram_total_gb']} GB RAM).", "",
          df.to_markdown(index=False), "",
          "- *consistencia_decision_%*: % de repeticiones con el mismo estado final.",
          "- *similitud_contenido*: similitud promedio del mensaje al cliente entre repeticiones (1 = idéntico).",
          "- *latencia_cv_%*: variación de la latencia (desviación estándar / promedio)."]
    (config.RESULTADOS_DIR / "consistencia.md").write_text("\n".join(md), encoding="utf-8")
    print("\n" + df.to_string(index=False))
    print(f"\nResultados en {config.RESULTADOS_DIR / 'consistencia.md'}")
    return df


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeticiones", type=int, default=5)
    main(ap.parse_args().repeticiones)
