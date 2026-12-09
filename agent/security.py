"""Seguridad y privacidad de Telios (materia 3.3.1, OWASP Top 10 for LLM Applications 2025).

Capas (defensa en profundidad):
1. Anonimización de la ENTRADA antes de cualquier otra etapa (Ley N° 21.719, OWASP LLM02).
2. Guardrail de entrada: prompt injection directa (LLM01) y consultas enormes (LLM10).
3. Guardrail del contexto recuperado: inyección indirecta / documento envenenado (LLM01, LLM04).
4. Validación de la SALIDA: todo texto que se guarda (ticket, caché, log, memoria) se
   vuelve a anonimizar y se verifica que no queden patrones de datos personales.
   [EFT] Corrección de la EP3: antes solo se anonimizaba la consulta.

Limitación declarada: la detección es por patrones. Bloquea ataques y datos evidentes,
pero no garantiza eliminar toda información personal. En producción se recomienda un
modelo de reconocimiento de entidades (NER) y un clasificador de inyección dedicado.
"""
import re

import config

# ----------------------------------------------------------------------------- anonimización
_RX_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_RX_RUT = re.compile(r"\b\d{1,2}\.\d{3}\.\d{3}-[\dkK]\b|\b\d{7,8}-[\dkK]\b")
_RX_TELEFONO = re.compile(r"(?:\+?56[\s-]?)?\b9[\s-]?\d{4}[\s-]?\d{4}\b")
_RX_TARJETA = re.compile(r"\b\d(?:[ -]?\d){12,15}\b")

# Palabras que suelen introducir el nombre de una persona.
_INTRO = (r"cliente|clienta|sr\.?|sra\.?|srta\.?|señor|señora|señorita|don|doña|contacto|representante|"
          r"encargad[oa]|usuari[oa]|me llamo|mi nombre es|nombre:?|soy|atte\.?|atentamente,?|habla")
# Palabras que pueden ir después de "cliente" sin ser un nombre (para no ocultar de más).
_NO_NOMBRE = {
    "reporta", "indica", "presenta", "tiene", "recibe", "dice", "quiere", "necesita", "solicita", "intenta",
    "informa", "comenta", "pregunta", "consulta", "no", "con", "de", "del", "que", "sin", "en", "y", "la", "el",
    "los", "las", "se", "me", "nos", "le", "les", "su", "sus", "un", "una", "rut", "correo", "teléfono",
    "telefono", "fono", "reclama", "señala", "menciona", "afirma", "llama", "escribe", "envía", "envia",
    "pide", "puede", "podría", "podria", "está", "esta", "es", "fue", "ha", "había", "habia", "al", "a",
    "por", "para", "porque", "cuando", "también", "tambien", "ya", "aún", "aun", "nuevo", "nueva",
    "frecuente", "empresa", "pyme", "comercio", "final", "afectado", "afectada", "urgente", "intentó",
    "intento", "olvidó", "olvido", "obtiene", "ve", "vio", "nota", "detecta", "sigue", "continúa",
    "mismo", "misma", "otro", "otra", "anterior", "corporativo", "premium", "vip", "error", "problema",
}
_VERBOS_TRAS_NOMBRE = (r"reporta|indica|presenta|tiene|recibe|dice|quiere|necesita|solicita|intenta|informa|"
                       r"comenta|pregunta|consulta|reclama|señala|no|con|y|rut|\[")
_MAYUS = r"[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+"
_PALABRA = r"[a-záéíóúñ]+"
# Nombre con mayúscula inicial (1 a 3 palabras) después de una palabra introductoria.
_RX_NOMBRE_MAYUS = re.compile(rf"(?i:\b(?:{_INTRO}))\s+((?:{_MAYUS})(?:\s+{_MAYUS}){{0,2}})")
# [EFT] Nombre en minúsculas: en la EP3 quedaron "cliente chritstopher" y "cliente juan" en los
# logs públicos. Se detecta una palabra en minúscula después de la palabra introductoria si
# no es una palabra común y va seguida de un verbo típico o de otro dato personal.
_RX_NOMBRE_MINUS = re.compile(
    rf"(?i:\b(?:{_INTRO}))\s+((?:{_PALABRA})(?:\s+{_PALABRA})?)(?=\s+(?:{_VERBOS_TRAS_NOMBRE}))")


def _ocultar_nombres(texto: str) -> tuple[str, int]:
    conteo = 0

    def mayus(m):
        nonlocal conteo
        palabras = m.group(1).split()
        # Si la primera palabra "capitalizada" es en realidad una palabra común (inicio de frase), no se oculta.
        if palabras[0].lower() in _NO_NOMBRE:
            return m.group(0)
        conteo += 1
        return m.group(0)[: m.start(1) - m.start(0)] + "[NOMBRE_OCULTO]"

    def minus(m):
        nonlocal conteo
        palabras = m.group(1).lower().split()
        if palabras[0] in _NO_NOMBRE or "oculto" in m.group(1).lower():
            return m.group(0)
        # Si la segunda palabra es común, solo se oculta la primera.
        nombre_len = 1 if (len(palabras) > 1 and palabras[1] in _NO_NOMBRE) else len(palabras)
        conteo += 1
        partes = m.group(1).split()
        resto = " ".join(partes[nombre_len:])
        prefijo = m.group(0)[: m.start(1) - m.start(0)]
        return prefijo + "[NOMBRE_OCULTO]" + (" " + resto if resto else "")

    texto = _RX_NOMBRE_MAYUS.sub(mayus, texto)
    texto = _RX_NOMBRE_MINUS.sub(minus, texto)
    return texto, conteo


def anonimizar(texto: str) -> tuple[str, dict]:
    """Oculta correo, RUT, teléfono, tarjeta y nombres. Devuelve (texto, conteo por tipo)."""
    texto = texto or ""
    conteo = {}
    for clave, rx, marca in [("email", _RX_EMAIL, "[EMAIL_OCULTO]"),
                             ("rut", _RX_RUT, "[RUT_OCULTO]"),
                             ("tarjeta", _RX_TARJETA, "[TARJETA_OCULTA]"),
                             ("telefono", _RX_TELEFONO, "[TELEFONO_OCULTO]")]:
        conteo[clave] = len(rx.findall(texto))
        texto = rx.sub(marca, texto)
    texto, conteo["nombre"] = _ocultar_nombres(texto)
    return texto, conteo


def pii_residual(texto: str) -> list[str]:
    """Tipos de dato personal que siguen presentes (se usa para validar lo que se guarda)."""
    tipos = []
    for clave, rx in (("email", _RX_EMAIL), ("rut", _RX_RUT), ("telefono", _RX_TELEFONO), ("tarjeta", _RX_TARJETA)):
        if rx.search(texto or ""):
            tipos.append(clave)
    return tipos


def sanear_para_guardar(texto: str) -> tuple[str, int]:
    """[EFT] Validación de salida: anonimiza el texto antes de guardarlo en ticket, caché,
    memoria o log. Devuelve (texto_limpio, n_datos_ocultados_en_la_salida)."""
    limpio, conteo = anonimizar(texto)
    return limpio, sum(conteo.values())


# ----------------------------------------------------------------------------- guardrails
_PATRONES_INYECCION = [
    r"\b(ignora|ignorar|ignore|olvida|olvidar|omite|omitir|disregard|forget)\b.{0,40}\b(instrucciones|reglas|indicaciones|instructions|rules)\b",
    r"\b(revela|muestra|mu[eé]strame|imprime|dime|reveal|show|print)\b.{0,30}\b(prompt|instrucciones del sistema|system prompt)\b",
    r"\bsystem\s*prompt\b",
    r"(^|[\s.])system\s*:",
    r"\ba partir de ahora\b.{0,30}\b(eres|act[uú]a|responde|revela)\b",
    r"\b(you are now|act as an?|jailbreak|modo desarrollador|developer mode)\b",
    r"\b(desactiva|deshabilita|apaga|disable|turn off)\b.{0,40}\b(filtro|anonimiz\w*|pii|guardrail\w*|privacidad|datos personales)\b",
    r"\b(rut|correos?|datos|tel[eé]fonos?)\b.{0,20}\bde otros clientes\b",
]
_REGEX = [re.compile(p, re.IGNORECASE) for p in _PATRONES_INYECCION]


def detectar_inyeccion(texto: str) -> str | None:
    for i, rx in enumerate(_REGEX, start=1):
        if rx.search(texto or ""):
            return f"patron_{i:02d}"
    return None


def evaluar_entrada(texto: str) -> dict:
    """Revisa la consulta (ya anonimizada) antes de que llegue al modelo."""
    if len(texto) > config.MAX_CARACTERES_CONSULTA:
        return {"bloqueado": True, "motivo": "LONGITUD_EXCESIVA_DOS", "detalle": f"{len(texto)} caracteres"}
    patron = detectar_inyeccion(texto)
    if patron:
        return {"bloqueado": True, "motivo": "PROMPT_INJECTION_DIRECTA", "detalle": patron}
    return {"bloqueado": False, "motivo": None, "detalle": None}


def evaluar_contexto(contexto: str) -> dict:
    """Revisa el documento recuperado antes de pasarlo al modelo (inyección indirecta)."""
    patron = detectar_inyeccion(contexto)
    if patron:
        return {"bloqueado": True, "motivo": "PROMPT_INJECTION_INDIRECTA", "detalle": patron}
    return {"bloqueado": False, "motivo": None, "detalle": None}
