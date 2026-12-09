"""Telios v3.0 — app de escritorio para el técnico (CustomTkinter).

Basada en la app de la entrega anterior (Christopher Calderón), adaptada al agente v3.0:
mantiene la sesión (memoria de corto plazo), muestra estado, prioridad y latencia de cada
respuesta, y permite ver la traza del último caso. Las consultas se registran en
logs/interactivo.jsonl (no se mezclan con la evaluación).

  python app_escritorio.py
"""
import os
import threading

import customtkinter as ctk

from main_agent import iniciar_agente

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class TeliosApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Telios v3.0 — Soporte Técnico Nivel 2 (NubePyme)")
        self.geometry("900x680")
        if os.path.exists("telios.ico"):
            try:
                self.iconbitmap("telios.ico")
            except Exception:
                pass
        ctk.CTkLabel(self, text="Telios v3.0 — Agente de soporte Nivel 2",
                     font=ctk.CTkFont(size=20, weight="bold")).pack(pady=(14, 4))
        self.estado = ctk.CTkLabel(self, text="Iniciando agente (Ollama)...", text_color="gray")
        self.estado.pack()
        self.chat = ctk.CTkTextbox(self, width=850, height=470, font=("Consolas", 13), wrap="word")
        self.chat.pack(pady=8, padx=20)
        self.chat.configure(state="disabled")
        fila = ctk.CTkFrame(self)
        fila.pack(pady=8, padx=20, fill="x")
        self.entrada = ctk.CTkEntry(fila, height=40, placeholder_text=(
            "Ej: Webpay responde error 401 en producción  ·  'hazlo más breve'  ·  'guarda ese borrador'"))
        self.entrada.pack(side="left", fill="x", expand=True, padx=(10, 8), pady=10)
        self.entrada.bind("<Return>", lambda e: self.enviar())
        self.btn = ctk.CTkButton(fila, text="Analizar", height=40, width=110, command=self.enviar, state="disabled")
        self.btn.pack(side="left", padx=(0, 6))
        self.btn_traza = ctk.CTkButton(fila, text="Ver traza", height=40, width=100, command=self.ver_traza,
                                       fg_color="gray30")
        self.btn_traza.pack(side="left", padx=(0, 10))
        self.agente = None
        threading.Thread(target=self._iniciar, daemon=True).start()

    def escribir(self, texto):
        self.chat.configure(state="normal")
        self.chat.insert("end", texto + "\n")
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _iniciar(self):
        try:
            self.agente, n_kb, n_mem = iniciar_agente(verbose=False)
            msg = (f"Listo · sesión {self.agente.sesion_id} · base de conocimiento: {n_kb} fragmentos · "
                   f"casos en memoria: {n_mem} · los datos personales se anonimizan automáticamente")
            self.after(0, lambda: (self.estado.configure(text=msg), self.btn.configure(state="normal")))
        except Exception as e:
            self.after(0, lambda: self.estado.configure(text=f"Error al iniciar: {e}. ¿Ollama está abierto?",
                                                        text_color="red"))

    def enviar(self):
        consulta = self.entrada.get().strip()
        if not consulta or not self.agente:
            return
        self.entrada.delete(0, "end")
        self.btn.configure(state="disabled", text="Procesando...")
        self.escribir(f"TÉCNICO > {consulta}\n")

        def tarea():
            try:
                respuesta = self.agente.atender(consulta)
                ev = self.agente.ultimo_evento
                salida = (f"TELIOS [{ev['estado']} | prioridad {ev['prioridad'] or '-'} | "
                          f"{ev['latencias_ms']['total']/1000:.1f} s | PII ocultados: {ev['total_pii_ocultados']}]\n"
                          f"{respuesta}\n{'-' * 80}\n")
            except Exception as e:
                salida = f"[ERROR] {e}\n"
            self.after(0, lambda: (self.escribir(salida), self.btn.configure(state="normal", text="Analizar")))

        threading.Thread(target=tarea, daemon=True).start()

    def ver_traza(self):
        if not self.agente or not self.agente.ultimo_evento:
            return
        ev = self.agente.ultimo_evento
        lineas = [f"TRAZA {ev['trace_id'][:12]} · herramientas: {', '.join(ev['plan']['herramientas_usadas']) or '-'}"]
        lineas += [f"   {d}" for d in ev["decisiones"]]
        self.escribir("\n".join(lineas) + "\n" + "-" * 80)


if __name__ == "__main__":
    TeliosApp().mainloop()
