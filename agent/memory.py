"""Memoria y recuperación de contexto de Telios (materia 2.2.1 y 1.3.1).

- Memoria de corto plazo: ventana de los últimos K turnos con el técnico (equivalente a
  ConversationBufferWindowMemory, k=5), guardada en sesiones/<id>.json para retomar
  una sesión en otra ejecución.
- Memoria semántica (base de conocimiento): ChromaDB con los documentos de data/,
  fragmentados en bloques de 150 palabras con 30 de solapamiento. Cada fragmento guarda
  su ORIGEN: fuente interna (procedimientos NubePyme) o externa (documentación Transbank).
- Memoria de largo plazo (episódica): ChromaDB con los casos ya atendidos (tickets),
  para recordar incidencias anteriores entre sesiones.
"""
import hashlib
import json
import re
from datetime import datetime

import chromadb
import ollama
from langchain_core.messages import AIMessage, HumanMessage

import config
from agent.security import sanear_para_guardar


# ----------------------------------------------------------------------------- embeddings
def embed(textos):
    """Convierte textos en vectores con nomic-embed-text (local, sin costo por API)."""
    return ollama.embed(model=config.EMBED_MODEL, input=textos, keep_alive=config.KEEP_ALIVE).embeddings


_cliente = None


def cliente():
    global _cliente
    if _cliente is None:
        _cliente = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
    return _cliente


def coleccion(nombre):
    return cliente().get_or_create_collection(nombre, metadata={"hnsw:space": "cosine"})


def normalizar_consulta(texto: str) -> str:
    """Normalización léxica previa al embedding (minúsculas, espacios y 6 sinónimos frecuentes).
    Se mantiene igual que en la v2.1 para que las distancias sean comparables con la EP3."""
    q = re.sub(r"\s+", " ", (texto or "").lower().strip())
    for k, v in {"one click": "oneclick", "web pay": "webpay", "cuatro cero uno": "401",
                 "cuatro dos dos": "422", "razon social": "datos tributarios razón social",
                 "rut empresa": "datos tributarios rut de empresa"}.items():
        q = q.replace(k, v)
    return q


# ----------------------------------------------------------------------------- base de conocimiento
def _metadatos_fuentes() -> dict:
    ruta = config.DATA_DIR / "fuentes.json"
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}


def version_base_conocimiento() -> str:
    """Huella de los documentos: si un documento cambia, la caché anterior deja de ser válida."""
    h = hashlib.sha256()
    for ruta in sorted(config.DATA_DIR.glob("*.txt")):
        h.update(ruta.name.encode())
        h.update(ruta.read_bytes())
    return h.hexdigest()[:12]


def fuentes_disponibles() -> set:
    return {p.name for p in config.DATA_DIR.glob("*.txt")}


def fragmentar(texto, tam=config.CHUNK_PALABRAS, solape=config.CHUNK_SOLAPE):
    palabras = texto.split()
    if len(palabras) <= tam:
        return [" ".join(palabras)] if palabras else []
    paso = tam - solape
    return [" ".join(palabras[i:i + tam]) for i in range(0, len(palabras) - solape, paso)]


def sincronizar_base_conocimiento() -> int:
    """Indexa los fragmentos nuevos o modificados de data/*.txt (el id incluye la huella del texto)."""
    col = coleccion(config.COLECCION_KB)
    existentes = set(col.get()["ids"]) if col.count() else set()
    meta_fuentes = _metadatos_fuentes()
    ids, docs, metas, vigentes = [], [], [], set()
    for ruta in sorted(config.DATA_DIR.glob("*.txt")):
        texto = ruta.read_text(encoding="utf-8-sig").strip()
        for i, frag in enumerate(fragmentar(texto)):
            frag_id = f"{ruta.name}#{i}#{hashlib.md5(frag.encode()).hexdigest()[:8]}"
            vigentes.add(frag_id)
            if frag_id not in existentes:
                ids.append(frag_id)
                docs.append(frag)
                metas.append({"fuente": ruta.name, "fragmento": i,
                              "origen": meta_fuentes.get(ruta.name, {}).get("origen", "interna")})
    obsoletos = list(existentes - vigentes)
    if obsoletos:
        col.delete(ids=obsoletos)  # documentos editados o eliminados
    if ids:
        col.add(ids=ids, documents=docs, metadatas=metas, embeddings=embed(docs))
    return col.count()


def buscar_conocimiento(consulta: str) -> dict:
    """Busca en la base de conocimiento y clasifica el resultado en tres zonas.

    Devuelve {"zona": ACEPTADO | REVISION | SIN_INFO, "fragmentos": [...], "mejor_distancia",
              "segunda_distancia", "mejor_fuente"}.
    """
    col = coleccion(config.COLECCION_KB)
    vacio = {"zona": "SIN_INFO", "fragmentos": [], "mejor_distancia": None,
             "segunda_distancia": None, "mejor_fuente": None}
    if col.count() == 0:
        return vacio
    res = col.query(query_embeddings=embed([normalizar_consulta(consulta)]),
                    n_results=min(config.N_RESULTADOS, col.count()))
    distancias = [round(float(d), 4) for d in res["distances"][0]]
    mejor = distancias[0]
    salida = {**vacio, "mejor_distancia": mejor,
              "segunda_distancia": distancias[1] if len(distancias) > 1 else None,
              "mejor_fuente": res["metadatas"][0][0]["fuente"]}
    if mejor > config.UMBRAL_REVISION:
        return salida
    fragmentos = [{"fuente": m["fuente"], "origen": m.get("origen", "interna"), "texto": d, "distancia": dist}
                  for d, m, dist in zip(res["documents"][0], res["metadatas"][0], distancias)
                  if dist <= mejor + config.MARGEN and dist <= config.UMBRAL_REVISION]
    salida["fragmentos"] = fragmentos
    salida["zona"] = "ACEPTADO" if mejor <= config.UMBRAL_ACEPTAR else "REVISION"
    return salida


# ----------------------------------------------------------------------------- memoria de largo plazo
def recordar_caso(ticket_id, consulta, resumen, prioridad, estado):
    col = coleccion(config.COLECCION_MEMORIA)
    documento, _ = sanear_para_guardar(f"Consulta: {consulta}\nResolución: {resumen}")
    col.upsert(ids=[ticket_id], documents=[documento],
               metadatas=[{"prioridad": prioridad, "estado": estado,
                           "fecha": datetime.now().isoformat(timespec="seconds")}],
               embeddings=embed([documento]))


def sincronizar_tickets_previos() -> int:
    col = coleccion(config.COLECCION_MEMORIA)
    existentes = set(col.get()["ids"]) if col.count() else set()
    for ruta in sorted(config.TICKETS_DIR.glob("*.json")):
        if ruta.stem in existentes:
            continue
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        recordar_caso(ruta.stem, datos.get("consulta", ""), (datos.get("borrador") or "")[:1500],
                      datos.get("prioridad", "SIN_CLASIFICAR"), datos.get("estado", "DESCONOCIDO"))
    return col.count()


def buscar_casos(consulta: str) -> list[dict]:
    col = coleccion(config.COLECCION_MEMORIA)
    if col.count() == 0:
        return []
    res = col.query(query_embeddings=embed([consulta]), n_results=min(2, col.count()))
    return [{"ticket_id": cid, "texto": doc, "distancia": round(float(dist), 4), **meta}
            for cid, doc, meta, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0])
            if dist <= config.UMBRAL_DISTANCIA_MEMORIA]


# ----------------------------------------------------------------------------- memoria de corto plazo
class MemoriaCortoPlazo:
    """Ventana deslizante de los últimos K turnos, persistida en sesiones/<id>.json."""

    def __init__(self, sesion_id, k=config.VENTANA_K):
        self.sesion_id = sesion_id
        self.k = k
        self.ruta = config.SESIONES_DIR / f"{sesion_id}.json"
        self.turnos = []
        if self.ruta.exists():
            try:
                self.turnos = json.loads(self.ruta.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self.turnos = []

    def agregar(self, mensaje_tecnico, respuesta_agente):
        tecnico, _ = sanear_para_guardar(mensaje_tecnico)
        agente, _ = sanear_para_guardar(respuesta_agente)
        self.turnos.append({"tecnico": tecnico, "agente": agente})
        config.SESIONES_DIR.mkdir(exist_ok=True)
        self.ruta.write_text(json.dumps(self.turnos, ensure_ascii=False, indent=2), encoding="utf-8")

    def mensajes(self):
        salida = []
        for t in self.turnos[-self.k:]:
            salida += [HumanMessage(t["tecnico"]), AIMessage(t["agente"])]
        return salida

    def ultima_respuesta(self):
        return self.turnos[-1]["agente"] if self.turnos else ""
