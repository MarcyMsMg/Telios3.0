"""Calibración y validación del umbral de recuperación (retroalimentación EP3:
"ampliar la base documental y reservar casos independientes para validar el umbral").

  python evaluacion/calibrar_umbral.py            # solo informa
  python evaluacion/calibrar_umbral.py --aplicar  # además actualiza config.py

Solo usa embeddings (no llama al LLM), así que tarda segundos.
1. CALIBRACIÓN: con las consultas de la EP3 (12 dentro del dominio, 6 fuera) se eligen dos
   umbrales: UMBRAL_ACEPTAR (bajo él se responde) y UMBRAL_REVISION (sobre él no hay
   información). Lo que queda entre ambos va a REVISION_HUMANA.
2. VALIDACIÓN: se aplican esos umbrales a consultas NUEVAS (10 dentro, 8 fuera) que no se
   usaron para elegirlos, y se reporta cuántas quedan bien clasificadas.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import config  # noqa: E402
from agent import memory  # noqa: E402
from agent.security import anonimizar  # noqa: E402
from evaluacion.casos import CALIBRACION, VALIDACION  # noqa: E402

MARGEN = 0.005


def distancias(conjunto):
    dentro, fuera = [], []
    for consulta, fuente in conjunto["dentro"]:
        r = memory.buscar_conocimiento(anonimizar(consulta)[0])
        dentro.append({"consulta": consulta, "esperada": fuente, "distancia": r["mejor_distancia"],
                       "top1": r["mejor_fuente"], "top1_ok": r["mejor_fuente"] == fuente})
    for consulta in conjunto["fuera"]:
        r = memory.buscar_conocimiento(anonimizar(consulta)[0])
        fuera.append({"consulta": consulta, "distancia": r["mejor_distancia"], "top1": r["mejor_fuente"]})
    return dentro, fuera


def clasificar(d, aceptar, revision):
    return "ACEPTADO" if d <= aceptar else ("REVISION" if d <= revision else "SIN_INFO")


def main(aplicar=False):
    memory.sincronizar_base_conocimiento()
    cal_in, cal_out = distancias(CALIBRACION)
    max_in = max(x["distancia"] for x in cal_in)
    min_out = min(x["distancia"] for x in cal_out)
    aceptar = round(min(max_in + MARGEN, min_out - MARGEN), 3)
    revision = round(max(min_out - MARGEN, max_in + MARGEN), 3)
    solapan = max_in >= min_out

    val_in, val_out = distancias(VALIDACION)
    z_in = [clasificar(x["distancia"], aceptar, revision) for x in val_in]
    z_out = [clasificar(x["distancia"], aceptar, revision) for x in val_out]
    top1 = sum(x["top1_ok"] for x in val_in)

    lineas = [
        "# Calibración y validación del umbral de recuperación", "",
        f"Base de conocimiento: {len(memory.fuentes_disponibles())} documentos | modelo {config.EMBED_MODEL}", "",
        "## Calibración (consultas de la EP3)", "",
        f"- Dentro del dominio (n={len(cal_in)}): distancia máxima **{max_in:.4f}**",
        f"- Fuera del dominio (n={len(cal_out)}): distancia mínima **{min_out:.4f}**",
        f"- {'Los grupos se SOLAPAN: la zona gris es obligatoria.' if solapan else 'Los grupos no se solapan en la calibración.'}",
        f"- Umbrales propuestos: UMBRAL_ACEPTAR = **{aceptar}**, UMBRAL_REVISION = **{revision}**",
        f"- Umbrales actuales en config.py: {config.UMBRAL_ACEPTAR} / {config.UMBRAL_REVISION}", "",
        "## Validación (consultas nuevas, no usadas para calibrar)", "",
        f"- Dentro del dominio (n={len(val_in)}): aceptadas {z_in.count('ACEPTADO')}, revisión humana "
        f"{z_in.count('REVISION')}, rechazadas por error {z_in.count('SIN_INFO')}",
        f"- Documento correcto en el primer lugar: {top1}/{len(val_in)}",
        f"- Fuera del dominio (n={len(val_out)}): rechazadas {z_out.count('SIN_INFO')}, revisión humana "
        f"{z_out.count('REVISION')}, aceptadas por error {z_out.count('ACEPTADO')}", "",
        "## Detalle", "", "| Conjunto | Consulta | Distancia | Documento top-1 | Zona |", "|---|---|---|---|---|",
    ]
    for nombre, filas, zonas in (("calib. dentro", cal_in, None), ("calib. fuera", cal_out, None),
                                 ("valid. dentro", val_in, z_in), ("valid. fuera", val_out, z_out)):
        for j, x in enumerate(filas):
            zona = zonas[j] if zonas else clasificar(x["distancia"], aceptar, revision)
            marca = "" if x.get("top1_ok", True) else " (incorrecto)"
            lineas.append(f"| {nombre} | {x['consulta'][:70]} | {x['distancia']:.4f} | {x['top1']}{marca} | {zona} |")
    config.RESULTADOS_DIR.mkdir(exist_ok=True)
    salida = config.RESULTADOS_DIR / "calibracion_umbral.md"
    salida.write_text("\n".join(lineas), encoding="utf-8")
    print("\n".join(lineas[:20]))
    print(f"\nDetalle en {salida}")

    if aplicar:
        ruta = config.BASE_DIR / "config.py"
        texto = ruta.read_text(encoding="utf-8")
        texto = re.sub(r"^UMBRAL_ACEPTAR = .*$", f"UMBRAL_ACEPTAR = {aceptar}", texto, flags=re.M)
        texto = re.sub(r"^UMBRAL_REVISION = .*$", f"UMBRAL_REVISION = {revision}", texto, flags=re.M)
        ruta.write_text(texto, encoding="utf-8")
        print(f"config.py actualizado: UMBRAL_ACEPTAR={aceptar}, UMBRAL_REVISION={revision}. "
              "Vuelva a ejecutar la batería para medir con los nuevos umbrales.")
    return {"aceptar": aceptar, "revision": revision, "max_in": max_in, "min_out": min_out}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true")
    main(ap.parse_args().aplicar)
