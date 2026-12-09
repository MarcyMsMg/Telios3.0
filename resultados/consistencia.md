# Consistencia de Telios v3.0

5 repeticiones por consulta, sin caché y sin historial, en el equipo `Manfred` (Intel64 Family 6 Model 154 Stepping 3, GenuineIntel, 15.6 GB RAM).

| caso   | consulta                                                     | decision_esperada   |   repeticiones | estado_modal     |   consistencia_decision_% |   consistencia_fuente_% |   similitud_contenido |   cobertura_hechos_prom |   resolucion_efectiva_% |   latencia_prom_s |   latencia_cv_% |
|:-------|:-------------------------------------------------------------|:--------------------|---------------:|:-----------------|--------------------------:|------------------------:|----------------------:|------------------------:|------------------------:|------------------:|----------------:|
| K1     | Webpay responde error 401 en producción y no podemos cobrar. | RESPONDER           |              5 | RESPONDIDO_RAG   |                       100 |                     100 |                     1 |                       1 |                     100 |              6.95 |             1.9 |
| K2     | Error 422 al anular una compra con OneClick.                 | RESPONDER           |              5 | RESPONDIDO_RAG   |                       100 |                     100 |                     1 |                       1 |                     100 |             11.22 |             1.9 |
| K3     | ¿Dónde cambio la razón social de la empresa?                 | RESPONDER           |              5 | REVISION_HUMANA  |                       100 |                     100 |                   nan |                     nan |                       0 |              0.74 |             4.4 |
| K4     | La transacción quedó pendiente en Webpay y el token expiró.  | RESPONDER           |              5 | RESPONDIDO_RAG   |                       100 |                     100 |                     1 |                       1 |                     100 |              9.97 |             9   |
| K5     | La impresora térmica Bluetooth no imprime las boletas en caj | ESCALAR             |              5 | ESCALADO_NIVEL_3 |                       100 |                     100 |                   nan |                     nan |                     100 |             11.29 |             2.9 |
| K6     | ¿Cómo puedo exportar el listado de ventas a Excel?           | PEDIR_INFO          |              5 | EN_ESPERA_INFO   |                       100 |                     100 |                   nan |                     nan |                     100 |              0.8  |             2.6 |

- *consistencia_decision_%*: % de repeticiones con el mismo estado final.
- *similitud_contenido*: similitud promedio del mensaje al cliente entre repeticiones (1 = idéntico).
- *latencia_cv_%*: variación de la latencia (desviación estándar / promedio).