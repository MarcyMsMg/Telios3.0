"""Simulador de Ollama para pruebas sin modelo (no se usa en producción).

- embed_simulado: embeddings deterministas por bolsa de palabras (hashing), suficientes
  para probar la lógica de zonas, caché y memoria.
- LLMSimulado: imita a un modelo con tool calling que sigue el ciclo ReAct. Se puede
  configurar para que rechace redactar (prueba de REVISION_HUMANA).
"""
import hashlib
import math
import re

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

_STOP = {"de", "la", "el", "en", "y", "a", "al", "los", "las", "un", "una", "que", "se", "con", "por", "para",
         "del", "es", "me", "mi", "su", "o", "no", "lo", "le", "como", "cómo"}


def _tokens(t):
    return [w for w in re.findall(r"[a-záéíóúñ0-9]+", t.lower()) if w not in _STOP and len(w) > 2]


def embed_simulado(textos, dim=256):
    vecs = []
    for t in textos:
        v = [0.0] * dim
        for w in _tokens(t):
            v[int(hashlib.md5(w[:6].encode()).hexdigest(), 16) % dim] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        vecs.append([x / n for x in v])
    return vecs


class LLMSimulado:
    def __init__(self, rechazar_mensaje=False, metadata=True):
        self.rechazar_mensaje = rechazar_mensaje
        self.metadata = metadata
        self.llamadas = 0
        self._con_tools = False

    def bind_tools(self, _tools):
        clon = LLMSimulado(self.rechazar_mensaje, self.metadata)
        clon._con_tools = True
        return clon

    def _md(self, salida=40):
        if not self.metadata:
            return {}
        return {"prompt_eval_count": 300, "eval_count": salida, "load_duration": 5_000_000,
                "prompt_eval_duration": 40_000_000, "eval_duration": 400_000_000}

    def _ai(self, content="", tool_calls=None, salida=40):
        return AIMessage(content=content, tool_calls=tool_calls or [], response_metadata=self._md(salida))

    def invoke(self, mensajes):
        self.llamadas += 1
        if not self._con_tools:  # redacción del mensaje al cliente
            prompt = mensajes[-1].content
            if self.rechazar_mensaje:
                return self._ai("Lo siento, no puedo ayudar con eso.", salida=8)
            if "[INPUT]" not in prompt:
                return self._ai("ok", salida=1)
            bloque = prompt.split("[INPUT]")[-1]
            causa = re.search(r"Causa: (.*)", bloque).group(1).strip()
            sol = re.search(r"Solución: (.*)", bloque).group(1).strip()
            return self._ai(f"El problema ocurre porque {causa[0].lower() + causa[1:]} Para resolverlo, {sol[0].lower() + sol[1:]}")
        humano = next(m.content for m in reversed(mensajes) if isinstance(m, HumanMessage))
        obs = [m.content for m in mensajes if isinstance(m, ToolMessage)]
        usadas = [tc["name"] for m in mensajes if isinstance(m, AIMessage) for tc in (m.tool_calls or [])]
        t = humano.lower()
        if any(p in t for p in ("guarda", "registra")) and "TicketWriterTool" not in usadas:
            return self._ai(tool_calls=[{"name": "TicketWriterTool", "args": {"borrador": "el último borrador"},
                                         "id": f"c{self.llamadas}"}])
        if "ClasificarPrioridadTool" not in usadas and not any(p in t for p in ("guarda", "registra")):
            return self._ai(tool_calls=[{"name": "ClasificarPrioridadTool", "args": {"incidencia": humano},
                                         "id": f"c{self.llamadas}"}])
        if obs and obs[-1].startswith("NO_ES_INCIDENCIA_NUEVA"):
            return self._ai("Su anulación en OneClick falló porque el monto superó lo cobrado; anule por un monto igual o menor al original, por favor.")
        if obs and obs[-1].startswith("ÉXITO"):
            return self._ai("Ticket guardado.")
        if "RAGQueryTool" not in usadas:
            return self._ai(tool_calls=[{"name": "RAGQueryTool", "args": {"query": humano}, "id": f"c{self.llamadas}"}])
        return self._ai("Prioridad: MEDIA\n1. Tipo de Problema: x\n4. Fuentes Consultadas: [FUENTE: manual_webpay.txt]")
