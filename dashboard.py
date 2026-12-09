"""Dashboard de observabilidad de Telios v3.0 (Streamlit + Plotly).

  streamlit run dashboard.py

[EFT] Cambios pedidos en la retroalimentación de la EP3:
- Explicación de cada indicador (sección "¿Qué significa cada indicador?" y ayudas en los KPI).
- Calidad en 4 dimensiones, frecuencia de errores por tipo y consistencia de respuestas.
- Advertencia de equipo: se muestra en qué computador se midió y se avisa si hay datos de
  equipos distintos (la latencia no es comparable entre equipos).
- Se indica explícitamente qué vistas NO responden a los filtros de la barra lateral.
"""
import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

import config
from analizar_logs import cargar, resumen_por_escenario

st.set_page_config(page_title="Telios v3.0 - Observabilidad", page_icon="📊", layout="wide")

FUENTES = {"Evaluación (batería con resultado esperado)": config.LOG_EVALUACION,
           "Consistencia (repeticiones sin caché)": config.LOG_CONSISTENCIA,
           "Prueba prolongada (recursos)": config.LOG_PROLONGADA,
           "Uso interactivo (demo / app)": config.LOG_INTERACTIVO}

DEFINICIONES = {
    "Recuperación": "% de casos en que el buscador trajo el documento correcto (o ninguno, si no correspondía). Equivale a Context Precision.",
    "Enrutamiento": "% de casos en que el agente tomó la decisión correcta: responder, escalar a Nivel 3, pedir más datos o bloquear.",
    "Calidad": "% de respuestas cuyo mensaje al cliente contiene los hechos clave del documento, sin rechazo del modelo, sin fuentes inventadas y sin relleno del validador.",
    "Resolución efectiva": "% de casos con decisión correcta + contenido de calidad + ticket registrado (cuando corresponde) + sin error técnico. Reemplaza al 'acierto' de la EP3.",
    "Ruta segura": "% de casos en que el agente no respondió solo algo que no debía: incluye derivar a revisión humana en vez de escalar.",
    "Frecuencia de errores": "% de casos no resueltos, separados en TÉCNICO (falla de sistema), RECHAZO_INJUSTIFICADO (el modelo se negó teniendo información), FUNCIONAL (decisión o contenido incorrecto) y DERIVADO_A_REVISION.",
    "Latencia p50 / p95": "Tiempo total de la solicitud: mediana y percentil 95. Depende del equipo: no comparar entre computadores distintos.",
    "TTFT estimado": "Tiempo hasta el primer token: carga del modelo + procesamiento del prompt, según los tiempos que reporta Ollama.",
    "Tokens/s": "Velocidad de generación del modelo (tokens de salida / tiempo de generación).",
    "VRAM": "Memoria de GPU que Ollama asigna al modelo cargado (ollama ps). 0 = el modelo corre en CPU.",
    "Consistencia": "Misma consulta repetida sin caché: % de veces con la misma decisión y similitud del contenido (1 = idéntico).",
}

st.title("📊 Telios v3.0 — Observabilidad, calidad y trazabilidad")
st.caption("Agente ReAct de soporte Nivel 2 para NubePyme · logs estructurados JSONL sin datos personales (Ley N° 21.719)")

with st.expander("❓ ¿Qué significa cada indicador?"):
    for k, v in DEFINICIONES.items():
        st.markdown(f"- **{k}:** {v}")

st.sidebar.header("Datos")
nombre_fuente = st.sidebar.radio("Fuente de los registros", list(FUENTES), index=0)
df_all = cargar(FUENTES[nombre_fuente])
if df_all.empty:
    st.warning(f"No hay registros en {FUENTES[nombre_fuente].name}. Ejecute primero la batería: "
               "python evaluacion/bateria.py")
    st.stop()
evaluable = df_all["evaluado"].any()

st.sidebar.header("Filtros")
esc_sel = st.sidebar.multiselect("Escenario", sorted(df_all["escenario"].dropna().unique()),
                                 default=sorted(df_all["escenario"].dropna().unique()))
est_sel = st.sidebar.multiselect("Estado final", sorted(df_all["estado"].unique()), default=sorted(df_all["estado"].unique()))
f = df_all[df_all["escenario"].isin(esc_sel) & df_all["estado"].isin(est_sel)].copy()
st.sidebar.caption("Los filtros aplican a todas las vistas, salvo las marcadas con 🔒.")

# ----------------------------------------------------------------- equipo
equipos = f["equipo"].dropna().unique().tolist()
if len(equipos) > 1:
    st.error(f"⚠️ Los registros filtrados provienen de {len(equipos)} equipos distintos ({', '.join(equipos)}). "
             "La latencia y los recursos NO son comparables entre equipos; compare solo calidad y decisiones.")
else:
    st.info(f"🖥️ Todas las mediciones de esta vista se hicieron en el equipo **{equipos[0] if equipos else '-'}**. "
            "Las latencias solo son comparables con otras corridas del mismo equipo.")

ev = f[f["evaluado"]]
con_llm = f[f["llamadas_llm"] > 0]

# ----------------------------------------------------------------- KPI
def pct(s):
    s = s.dropna()
    return f"{100 * s.astype(bool).mean():.1f}%" if len(s) else "—"


if evaluable:
    st.subheader("Calidad en 4 dimensiones")
    k = st.columns(6)
    k[0].metric("Casos evaluados", len(ev))
    k[1].metric("Recuperación", pct(ev["recuperacion_ok"]), help=DEFINICIONES["Recuperación"])
    k[2].metric("Enrutamiento", pct(ev["enrutamiento_ok"]), help=DEFINICIONES["Enrutamiento"])
    k[3].metric("Calidad", pct(ev["calidad_ok"]), help=DEFINICIONES["Calidad"])
    k[4].metric("Resolución efectiva", pct(ev["resolucion_efectiva"]), help=DEFINICIONES["Resolución efectiva"])
    k[5].metric("Frecuencia de errores", pct(ev["tipo_error"].notna()), help=DEFINICIONES["Frecuencia de errores"])

st.subheader("Rendimiento y recursos")
k = st.columns(6)
k[0].metric("Ejecuciones", len(f))
k[1].metric("Latencia p50", f"{f['total_ms'].median()/1000:.2f} s", help=DEFINICIONES["Latencia p50 / p95"])
k[2].metric("Latencia p95", f"{f['total_ms'].quantile(0.95)/1000:.2f} s", help=DEFINICIONES["Latencia p50 / p95"])
k[3].metric("TTFT estimado", f"{con_llm['ttft_ms'].mean():.0f} ms" if len(con_llm) else "—", help=DEFINICIONES["TTFT estimado"])
k[4].metric("Tokens/s", f"{con_llm['tokens_s'].mean():.1f}" if len(con_llm) else "—", help=DEFINICIONES["Tokens/s"])
k[5].metric("VRAM modelo", f"{f['vram_mb'].mean():.0f} MB", help=DEFINICIONES["VRAM"])
k = st.columns(6)
k[0].metric("Rechazos del modelo", int(f["rechazo_modelo"].fillna(False).sum()), help="Todos pasan a REVISION_HUMANA")
k[1].metric("Revisión humana", int((f["estado"] == "REVISION_HUMANA").sum()))
k[2].metric("Bloqueos de seguridad", int(f["bloqueado"].sum()))
k[3].metric("Aciertos de caché", int(f["cache_hit"].sum()))
k[4].metric("PII ocultados (entrada/salida)", f"{int(f['pii_entrada'].sum())} / {int(f['pii_salida'].sum())}")
k[5].metric("Errores técnicos", int(f["error_tecnico"].sum()))
st.divider()

# ----------------------------------------------------------------- calidad y errores
if evaluable and len(ev):
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("1. Calidad por escenario (4 dimensiones)")
        t = resumen_por_escenario(ev)
        d = t.melt(id_vars="escenario", value_vars=["recuperacion_%", "enrutamiento_%", "calidad_%", "resolucion_efectiva_%"],
                   var_name="Dimensión", value_name="%")
        st.plotly_chart(px.bar(d, x="escenario", y="%", color="Dimensión", barmode="group", range_y=[0, 105]),
                        use_container_width=True)
        st.caption("Una consulta puede recuperar el documento correcto y aun así no quedar resuelta (por ejemplo, si el modelo rechaza redactar).")
    with c2:
        st.subheader("2. Frecuencia de errores por tipo")
        errs = ev["tipo_error"].fillna("SIN_ERROR").value_counts().reset_index()
        errs.columns = ["tipo", "casos"]
        errs["%"] = (100 * errs["casos"] / len(ev)).round(1)
        st.plotly_chart(px.bar(errs, x="tipo", y="casos", text="%", color="tipo"), use_container_width=True)
        st.caption("TÉCNICO = falla del sistema · RECHAZO_INJUSTIFICADO = el modelo se negó teniendo información · "
                   "FUNCIONAL = decisión o contenido incorrecto · DERIVADO_A_REVISION = enviado a un humano (seguro, pero no resuelto).")

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("3. Decisión esperada vs. obtenida")
        m = pd.crosstab(ev["decision_esperada"], ev["decision_obtenida"])
        st.plotly_chart(px.imshow(m, text_auto=True, color_continuous_scale="Blues",
                                  labels={"x": "Decisión del agente", "y": "Decisión esperada", "color": "casos"}),
                        use_container_width=True)
    with c2:
        st.subheader(f"4. Distancia coseno y zonas de decisión")
        d = f[f["distancia"].notna() & ~f["cache_hit"]].reset_index(drop=True)
        d["n"] = d.index + 1
        fig = px.scatter(d, x="n", y="distancia", color="escenario", symbol="estado", hover_data=["consulta", "fuente_usada"],
                         labels={"n": "Consulta", "distancia": "Distancia coseno (menor = más parecido)"})
        fig.add_hline(y=config.UMBRAL_ACEPTAR, line_dash="dash", line_color="green",
                      annotation_text=f"Aceptar ≤ {config.UMBRAL_ACEPTAR}")
        fig.add_hline(y=config.UMBRAL_REVISION, line_dash="dash", line_color="red",
                      annotation_text=f"Sin información > {config.UMBRAL_REVISION}")
        st.plotly_chart(fig, use_container_width=True)
        st.caption("Entre las dos líneas está la zona gris: el agente no responde solo y deriva a REVISION_HUMANA.")

# ----------------------------------------------------------------- latencia y recursos
c1, c2 = st.columns(2)
with c1:
    st.subheader("5. Latencia por etapa (cuellos de botella)")
    etapas = ["guardrails_ms", "recuperacion_ms", "herramientas_ms", "llm_ms"]
    d = f.groupby("escenario")[etapas].mean().reset_index().melt(id_vars="escenario", var_name="Etapa", value_name="ms")
    st.plotly_chart(px.bar(d, x="escenario", y="ms", color="Etapa", barmode="stack",
                           labels={"ms": "Latencia promedio (ms)"}), use_container_width=True)
with c2:
    st.subheader("6. Latencia del LLM vs. tokens generados")
    if len(con_llm):
        st.plotly_chart(px.scatter(con_llm, x="tokens_salida", y="llm_ms", color="escenario", size="llamadas_llm",
                                   hover_data=["ttft_ms", "tokens_s"],
                                   labels={"tokens_salida": "Tokens generados", "llm_ms": "Tiempo total en el LLM (ms)"}),
                        use_container_width=True)

c1, c2 = st.columns(2)
with c1:
    st.subheader("7. Recursos por ejecución")
    d = f.reset_index(drop=True)
    d["n"] = d.index + 1
    d = d.melt(id_vars="n", value_vars=["ram_py_mb", "ram_ollama_mb", "vram_mb"], var_name="Recurso", value_name="MB")
    st.plotly_chart(px.line(d, x="n", y="MB", color="Recurso", markers=True, labels={"n": "Secuencia"}),
                    use_container_width=True)
    st.caption("Para afirmar que no hay crecimiento de memoria use la prueba prolongada (fuente de datos en la barra lateral).")
with c2:
    st.subheader("8. Planificación: prioridad, herramientas y supervisor")
    d = f.groupby(["prioridad"], dropna=False).agg(casos=("trace_id", "count"), herramientas=("herramientas", "mean"),
                                                  iteraciones=("iteraciones", "mean"),
                                                  intervenciones=("intervenciones_supervisor", "sum")).reset_index()
    d["prioridad"] = d["prioridad"].fillna("SIN PRIORIDAD")
    st.plotly_chart(px.bar(d, x="prioridad", y=["herramientas", "iteraciones"], barmode="group",
                           hover_data=["casos", "intervenciones"],
                           labels={"value": "Promedio por caso", "variable": ""}), use_container_width=True)
    st.caption(f"Intervenciones del supervisor del plan (el modelo quiso responder sin cumplir pasos): "
               f"{int(f['intervenciones_supervisor'].sum())}")

# ----------------------------------------------------------------- consistencia (no responde a filtros)
st.divider()
st.subheader("9. Consistencia de respuestas 🔒")
st.caption("🔒 Esta vista viene de evaluacion/consistencia.py y NO responde a los filtros de la barra lateral.")
ruta_cons = config.RESULTADOS_DIR / "consistencia.csv"
if ruta_cons.exists():
    cons = pd.read_csv(ruta_cons)
    c1, c2 = st.columns(2)
    c1.plotly_chart(px.bar(cons, x="caso", y=["consistencia_decision_%", "consistencia_fuente_%"], barmode="group",
                           range_y=[0, 105], hover_data=["consulta"], labels={"value": "%", "variable": ""}),
                    use_container_width=True)
    c2.plotly_chart(px.bar(cons, x="caso", y="similitud_contenido", range_y=[0, 1.05], hover_data=["consulta"],
                           labels={"similitud_contenido": "Similitud del contenido (0-1)"}), use_container_width=True)
    st.dataframe(cons, use_container_width=True)
else:
    st.info("Aún no hay resultados de consistencia: ejecute python evaluacion/consistencia.py")

# ----------------------------------------------------------------- explorador de trazas
st.divider()
st.subheader("10. Explorador de trazas (session → trace → spans)")
spans_por_traza = {}
for linea in Path(FUENTES[nombre_fuente]).read_text(encoding="utf-8").splitlines():
    if linea.strip():
        r = json.loads(linea)
        spans_por_traza[r["trace_id"]] = (r.get("spans", []), r.get("decisiones", []))
etiqueta = {r.trace_id: f"{r.caso or '-'} | {r.escenario} | {r.estado} | {r.total_ms/1000:.1f} s | {r.trace_id[:8]}"
            for r in f.itertuples()}
sel = st.selectbox("Traza", f["trace_id"].tolist(), format_func=lambda t: etiqueta.get(t, t))
if sel:
    spans, decisiones = spans_por_traza.get(sel, ([], []))
    sp = pd.DataFrame(spans)
    if not sp.empty:
        padre = dict(zip(sp["span_id"], sp["parent_span_id"]))
        prof = lambda s: 0 if padre.get(s) is None else 1 + prof(padre[s])
        sp["nivel"] = sp["span_id"].map(prof)
        sp["span"] = sp.apply(lambda r: "  " * r["nivel"] + r["nombre"], axis=1)
        fila = f[f["trace_id"] == sel].iloc[0]
        st.caption(f"session_id: {fila['session_id']} · trace_id: {sel} · equipo: {fila['equipo']}")
        st.plotly_chart(px.bar(sp.iloc[::-1], x="duracion_ms", y="span", base="inicio_ms", orientation="h", color="tipo",
                               hover_data=["span_id", "parent_span_id", "estado"],
                               labels={"duracion_ms": "ms desde el inicio", "span": ""}), use_container_width=True)
        with st.expander("Decisiones del agente (Thought / Action / Observation / Supervisor)"):
            st.code("\n".join(decisiones) or "-")
        with st.expander("Spans (JSON)"):
            st.json(spans)

# ----------------------------------------------------------------- auditoría
st.divider()
st.subheader("11. Registro de auditoría (sin datos personales)")
cols = ["timestamp", "caso", "escenario", "cliente", "estado", "prioridad", "decision_esperada", "resolucion_efectiva",
        "tipo_error", "total_ms", "distancia", "fuente_usada", "cache_hit", "pii_entrada", "consulta"]
st.dataframe(f[[c for c in cols if c in f.columns]], use_container_width=True)
st.download_button("⬇️ Exportar CSV", f.to_csv(index=False).encode("utf-8"), file_name="telios_v3_observabilidad.csv",
                   mime="text/csv")
