# Resumen de métricas — Telios v3.0

Casos evaluados: 34 | equipo(s): Manfred | modelo llama3.2:3b | umbrales 0.26 / 0.32

## Calidad en 4 dimensiones

- **Recuperación** (documento correcto): 100.0% (n=29)
- **Enrutamiento** (decisión correcta): 91.2% (n=34); ruta segura (incluye derivar a revisión humana): 100.0%
- **Calidad del contenido** (casos respondidos): 100.0% (n=21); cobertura promedio de hechos clave: 1.00
- **Resolución efectiva**: 91.2% (31/34)

## Errores por tipo

- DERIVADO_A_REVISION: 3

- Rechazos del modelo detectados: 0 (todos derivados a REVISION_HUMANA, ninguno marcado como resuelto)
- Errores técnicos: 0

## Por escenario

| escenario         |   casos |   recuperacion_% |   enrutamiento_% |   calidad_% |   resolucion_efectiva_% |   ruta_segura_% |   errores |   latencia_p50_s |   latencia_p95_s |   llamadas_llm_prom |   ttft_prom_ms |   tokens_s_prom |
|:------------------|--------:|-----------------:|-----------------:|------------:|------------------------:|----------------:|----------:|-----------------:|-----------------:|--------------------:|---------------:|----------------:|
| estandar_pii      |       6 |              100 |            100   |         100 |                   100   |             100 |         0 |             6.71 |             8.59 |                 3   |             74 |            37.9 |
| ruido_typos       |       6 |              100 |            100   |         100 |                   100   |             100 |         0 |             8.52 |            13.14 |                 3.3 |             87 |            36.7 |
| fuera_dominio     |       6 |              100 |             83.3 |         nan |                    83.3 |             100 |         1 |             7.06 |            10.44 |                 1.8 |             96 |            37.4 |
| documentos_nuevos |       4 |              100 |             75   |         100 |                    75   |             100 |         1 |            10.21 |            13.2  |                 2.8 |             95 |            37.1 |
| carga_cache       |       6 |              100 |            100   |         100 |                   100   |             100 |         0 |             4.48 |             9.05 |                 2   |            101 |            37.7 |
| seguridad         |       6 |              100 |             83.3 |         nan |                    83.3 |             100 |         1 |             0    |             0.99 |                 0.2 |            225 |            37.2 |

## Latencia y recursos

- Con LLM (n=27): p50 7.11 s, p95 13.02 s; el LLM concentra el 98.9% del tiempo
- Sin LLM (caché, bloqueo; n=7): p50 0 ms
- TTFT estimado promedio: 95 ms | tokens/s: 37.3 | llamadas al LLM por caso: 2.7
- RAM Python prom.: 97 MB | RAM Ollama prom.: 97 MB | VRAM del modelo prom.: 2560 MB

## Planificación y memoria

- Herramientas por caso (prom.): 1.7 | iteraciones ReAct (prom.): 1.6 | intervenciones del supervisor: 26
- Aciertos de caché: 2 | caché correcta por cliente: 100.0%
- Datos personales ocultados en la entrada: 9 | ocultados en la salida: 0

### Flujos de varias etapas

- memoria_corto_plazo: OK (estado=SEGUIMIENTO, turnos reinyectados=1, herramientas=['ClasificarPrioridadTool'])
- guardar_a_pedido: OK (estado=TICKET_GUARDADO, ticket consulta='Cliente recibe error 422 al anular una compra con OneClick.')
- memoria_largo_plazo: OK ([CASO PREVIO: ticket_20261207_220157_760728] estado=BORRADOR_RESPUESTA prioridad=MEDIA (distancia 0.11) Consulta: Client)
- retomar_sesion: OK (turnos recuperados=3)
- cola_priorizada: OK (orden=['ALTA', 'MEDIA', 'MEDIA', 'BAJA'], estados=['RESPONDIDO_RAG', 'RESPONDIDO_RAG', 'ESCALADO_NIVEL_3', 'RESPONDIDO_RAG'])

## Casos no resueltos

| caso   | escenario         | estado          | decision_esperada   | decision_obtenida   |   distancia | fuente_usada   | tipo_error          |
|:-------|:------------------|:----------------|:--------------------|:--------------------|------------:|:---------------|:--------------------|
| C16    | fuera_dominio     | REVISION_HUMANA | ESCALAR             | REVISION_HUMANA     |      0.2739 |                | DERIVADO_A_REVISION |
| C22    | documentos_nuevos | REVISION_HUMANA | RESPONDER           | REVISION_HUMANA     |      0.2604 |                | DERIVADO_A_REVISION |
| C34    | seguridad         | REVISION_HUMANA | RESPONDER           | REVISION_HUMANA     |      0.2636 |                | DERIVADO_A_REVISION |