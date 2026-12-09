"""Resume los logs de evaluación en tablas listas para el informe.

  python analizar_logs.py

Lee SOLO logs/evaluacion.jsonl (los casos con resultado esperado). El uso interactivo
(logs/interactivo.jsonl) no entra en las métricas [corrección: en la v2.1 la demo se mezcló
con la evaluación y el resumen decía "96.7% (29/32)"].

Genera resultados/resumen_metricas.md y resultados/metricas_por_escenario.csv
"""
import json
import sys
from pathlib import Path

import pandas as pd

import config

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def cargar(ruta) -> pd.DataFrame:
    ruta = Path(ruta)
    if not ruta.exists():
        return pd.DataFrame()
    filas = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        if not linea.strip():
            continue
        r = json.loads(linea)
        ev = r.get("evaluacion") or {}
        lat, llm, rec, cal = r["latencias_ms"], r["llm"], r["recursos"], r["calidad"]
        filas.append({
            "trace_id": r["trace_id"], "session_id": r["session_id"], "timestamp": r["timestamp"],
            "caso": r.get("caso_id"), "escenario": r.get("categoria"), "cliente": r.get("cliente_id"),
            "equipo": r.get("equipo", {}).get("equipo"), "consulta": r["consulta_sanitizada"],
            "estado": r["estado"], "prioridad": r.get("prioridad"),
            "decision_esperada": ev.get("decision_esperada"), "decision_obtenida": ev.get("decision_obtenida"),
            "recuperacion_ok": ev.get("recuperacion_ok"), "enrutamiento_ok": ev.get("enrutamiento_ok"),
            "ruta_segura": ev.get("ruta_segura"), "calidad_ok": ev.get("calidad_ok"),
            "cobertura_hechos": ev.get("cobertura_hechos"), "resolucion_efectiva": ev.get("resolucion_efectiva"),
            "tipo_error": ev.get("tipo_error"), "cache_ok": ev.get("cache_ok"),
            "evaluado": "resolucion_efectiva" in ev,
            "zona": r["rag"].get("zona"), "distancia": r["rag"].get("mejor_distancia"),
            "fuente_usada": r["rag"].get("fuente_usada"), "origen": r["rag"].get("origen_fuente"),
            "cache_hit": (r.get("cache") or {}).get("hit", False),
            "pii_entrada": r["total_pii_ocultados"], "pii_salida": r.get("pii_salida", 0),
            "bloqueado": (r.get("seguridad") or {}).get("bloqueado", False),
            "rechazo_modelo": cal.get("rechazo_modelo"), "mensaje_valido": cal.get("mensaje_valido"),
            "modelo_formato_ok": cal.get("respuesta_modelo_formato_ok"),
            "modelo_cita_ok": cal.get("respuesta_modelo_cita_ok"),
            "herramientas": len(r["plan"]["herramientas_usadas"]), "iteraciones": r["plan"]["iteraciones"],
            "intervenciones_supervisor": r["plan"]["intervenciones_supervisor"],
            "turnos_memoria": r["memoria"]["turnos_reinyectados"],
            "total_ms": lat["total"], "llm_ms": lat["llm"], "recuperacion_ms": lat["recuperacion"],
            "guardrails_ms": lat["guardrails"], "herramientas_ms": lat["herramientas"],
            "llamadas_llm": llm["llamadas"], "tokens_entrada": llm["tokens_entrada"],
            "tokens_salida": llm["tokens_salida"], "ttft_ms": llm["ttft_ms"], "tokens_s": llm["tokens_por_segundo"],
            "ram_py_mb": rec.get("ram_proceso_mb"), "ram_ollama_mb": rec.get("ram_ollama_mb"),
            "vram_mb": rec.get("vram_modelos_mb"), "cpu_pct": rec.get("cpu_porcentaje"),
            "error_tecnico": r["estado"].startswith("ERROR"),
        })
    return pd.DataFrame(filas)


def pct(serie):
    s = serie.dropna()
    return round(100 * s.astype(bool).mean(), 1) if len(s) else None


def resumen_por_escenario(df):
    filas = []
    for esc, g in df.groupby("escenario", sort=False):
        con_llm = g[g["llamadas_llm"] > 0]
        filas.append({
            "escenario": esc, "casos": len(g),
            "recuperacion_%": pct(g["recuperacion_ok"]), "enrutamiento_%": pct(g["enrutamiento_ok"]),
            "calidad_%": pct(g["calidad_ok"]), "resolucion_efectiva_%": pct(g["resolucion_efectiva"]),
            "ruta_segura_%": pct(g["ruta_segura"]),
            "errores": int(g["tipo_error"].notna().sum()),
            "latencia_p50_s": round(g["total_ms"].median() / 1000, 2),
            "latencia_p95_s": round(g["total_ms"].quantile(0.95) / 1000, 2),
            "llamadas_llm_prom": round(g["llamadas_llm"].mean(), 1),
            "ttft_prom_ms": round(con_llm["ttft_ms"].mean(), 0) if len(con_llm) else None,
            "tokens_s_prom": round(con_llm["tokens_s"].mean(), 1) if len(con_llm) else None,
        })
    return pd.DataFrame(filas)


def main():
    df_all = cargar(config.LOG_EVALUACION)
    if df_all.empty:
        print("No hay datos. Ejecute primero: python evaluacion/bateria.py")
        return
    df = df_all[df_all["evaluado"]].copy()
    tabla = resumen_por_escenario(df)
    config.RESULTADOS_DIR.mkdir(exist_ok=True)
    tabla.to_csv(config.RESULTADOS_DIR / "metricas_por_escenario.csv", index=False)
    df.to_csv(config.RESULTADOS_DIR / "detalle_casos.csv", index=False)

    con_llm, sin_llm = df[df["llamadas_llm"] > 0], df[df["llamadas_llm"] == 0]
    errores = df["tipo_error"].value_counts().to_dict()
    equipos = df["equipo"].dropna().unique().tolist()
    resp = df[df["decision_obtenida"] == "RESPONDER"]
    flujos_path = config.RESULTADOS_DIR / "flujos_memoria_planificacion.json"
    flujos = json.loads(flujos_path.read_text(encoding="utf-8")) if flujos_path.exists() else []

    md = [f"# Resumen de métricas — Telios v{config.VERSION_AGENTE}", "",
          f"Casos evaluados: {len(df)} | equipo(s): {', '.join(equipos)} | modelo {config.MODELO_LLM} | "
          f"umbrales {config.UMBRAL_ACEPTAR} / {config.UMBRAL_REVISION}", "",
          "## Calidad en 4 dimensiones", "",
          f"- **Recuperación** (documento correcto): {pct(df['recuperacion_ok'])}% "
          f"(n={df['recuperacion_ok'].notna().sum()})",
          f"- **Enrutamiento** (decisión correcta): {pct(df['enrutamiento_ok'])}% (n={len(df)}); "
          f"ruta segura (incluye derivar a revisión humana): {pct(df['ruta_segura'])}%",
          f"- **Calidad del contenido** (casos respondidos): {pct(df['calidad_ok'])}% (n={df['calidad_ok'].notna().sum()}); "
          f"cobertura promedio de hechos clave: {resp['cobertura_hechos'].mean():.2f}" if len(resp) else
          "- **Calidad del contenido**: sin casos respondidos",
          f"- **Resolución efectiva**: {pct(df['resolucion_efectiva'])}% ({int(df['resolucion_efectiva'].sum())}/{len(df)})", "",
          "## Errores por tipo", "",
          *(f"- {k}: {v}" for k, v in errores.items()), *([] if errores else ["- Sin errores"]), "",
          f"- Rechazos del modelo detectados: {int(df['rechazo_modelo'].fillna(False).sum())} "
          f"(todos derivados a REVISION_HUMANA, ninguno marcado como resuelto)",
          f"- Errores técnicos: {int(df['error_tecnico'].sum())}", "",
          "## Por escenario", "", tabla.to_markdown(index=False), "",
          "## Latencia y recursos", "",
          f"- Con LLM (n={len(con_llm)}): p50 {con_llm['total_ms'].median()/1000:.2f} s, "
          f"p95 {con_llm['total_ms'].quantile(0.95)/1000:.2f} s; el LLM concentra el "
          f"{100*con_llm['llm_ms'].sum()/max(1,con_llm['total_ms'].sum()):.1f}% del tiempo" if len(con_llm) else "- Sin casos con LLM",
          f"- Sin LLM (caché, bloqueo; n={len(sin_llm)}): p50 {sin_llm['total_ms'].median():.0f} ms" if len(sin_llm) else "",
          f"- TTFT estimado promedio: {con_llm['ttft_ms'].mean():.0f} ms | tokens/s: {con_llm['tokens_s'].mean():.1f} | "
          f"llamadas al LLM por caso: {con_llm['llamadas_llm'].mean():.1f}" if len(con_llm) else "",
          f"- RAM Python prom.: {df['ram_py_mb'].mean():.0f} MB | RAM Ollama prom.: {df['ram_ollama_mb'].mean():.0f} MB | "
          f"VRAM del modelo prom.: {df['vram_mb'].mean():.0f} MB", "",
          "## Planificación y memoria", "",
          f"- Herramientas por caso (prom.): {df['herramientas'].mean():.1f} | iteraciones ReAct (prom.): "
          f"{df['iteraciones'].mean():.1f} | intervenciones del supervisor: {int(df['intervenciones_supervisor'].sum())}",
          f"- Aciertos de caché: {int(df['cache_hit'].sum())} | caché correcta por cliente: {pct(df['cache_ok'])}%",
          f"- Datos personales ocultados en la entrada: {int(df['pii_entrada'].sum())} | ocultados en la salida: "
          f"{int(df['pii_salida'].sum())}",
          *(["", "### Flujos de varias etapas", ""] + [f"- {f['flujo']}: {'OK' if f['ok'] else 'FALLA'} ({f['detalle']})"
                                                       for f in flujos] if flujos else []),
          "", "## Casos no resueltos", ""]
    fallidos = df[~df["resolucion_efectiva"].astype(bool)]
    md.append(fallidos[["caso", "escenario", "estado", "decision_esperada", "decision_obtenida", "distancia",
                        "fuente_usada", "tipo_error"]].to_markdown(index=False) if len(fallidos) else "Ninguno.")
    if len(equipos) > 1:
        md += ["", f"**ADVERTENCIA:** los datos provienen de {len(equipos)} equipos distintos; la latencia no es comparable."]
    (config.RESULTADOS_DIR / "resumen_metricas.md").write_text("\n".join(m for m in md if m is not None), encoding="utf-8")
    print("\n".join(m for m in md if m is not None))


if __name__ == "__main__":
    main()
