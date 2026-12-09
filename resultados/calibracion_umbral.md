# Calibración y validación del umbral de recuperación

Base de conocimiento: 7 documentos | modelo nomic-embed-text

## Calibración (consultas de la EP3)

- Dentro del dominio (n=12): distancia máxima **0.2355**
- Fuera del dominio (n=6): distancia mínima **0.2739**
- Los grupos no se solapan en la calibración.
- Umbrales propuestos: UMBRAL_ACEPTAR = **0.24**, UMBRAL_REVISION = **0.269**
- Umbrales actuales en config.py: 0.26 / 0.32

## Validación (consultas nuevas, no usadas para calibrar)

- Dentro del dominio (n=10): aceptadas 7, revisión humana 1, rechazadas por error 2
- Documento correcto en el primer lugar: 9/10
- Fuera del dominio (n=8): rechazadas 8, revisión humana 0, aceptadas por error 0

## Detalle

| Conjunto | Consulta | Distancia | Documento top-1 | Zona |
|---|---|---|---|---|
| calib. dentro | Cliente Juan Pérez RUT 11.111.111-1 correo juan@ejemplo.cl reporta Err | 0.1486 | manual_webpay.txt | ACEPTADO |
| calib. dentro | Hola, mi teléfono es +56 9 1111 1111 y en OneClick nos sale Error 422  | 0.1692 | transbank_errores_webpay.txt | ACEPTADO |
| calib. dentro | Necesitamos cambiar la razón social y el RUT de empresa 22.222.222-2 e | 0.1987 | configuracion_plataforma.txt | ACEPTADO |
| calib. dentro | Comercio contacto@ejemplo.cl indica que Webpay devuelve error 401, rev | 0.0949 | manual_webpay.txt | ACEPTADO |
| calib. dentro | Anulación en OneClick rechazada con código 422, cliente 33.333.333-3 i | 0.1505 | transbank_errores_webpay.txt | ACEPTADO |
| calib. dentro | Actualizar datos tributarios de la cuenta NubePyme para el representan | 0.2347 | configuracion_plataforma.txt | ACEPTADO |
| calib. dentro | oye me tira error cuatro cero uno en web pay cuando cobro | 0.1769 | manual_webpay.txt | ACEPTADO |
| calib. dentro | no puedo anular en one click me sale 422 ayuda urgente | 0.1848 | transbank_errores_webpay.txt | ACEPTADO |
| calib. dentro | donde cambio la razon social en la plataforma?? | 0.1828 | configuracion_plataforma.txt | ACEPTADO |
| calib. dentro | ERROR 401 CREDENCIALES INTEGRACION EN PROD WEBPAY | 0.1308 | manual_webpay.txt | ACEPTADO |
| calib. dentro | falla anulacion parcial oneclick monto mayor al original | 0.2355 | transbank_errores_webpay.txt | ACEPTADO |
| calib. dentro | ajuste datos tributarios tras modificar sociedad en panel | 0.1993 | configuracion_plataforma.txt | ACEPTADO |
| calib. fuera | La impresora térmica Bluetooth no imprime las boletas en caja. | 0.3946 | nubepyme_folios_factura.txt | SIN_INFO |
| calib. fuera | Cómo configuro el certificado digital del SII en Windows 11? | 0.3597 | nubepyme_folios_factura.txt | SIN_INFO |
| calib. fuera | El cliente olvidó la clave del WiFi de su sucursal en Puente Alto. | 0.3814 | configuracion_plataforma.txt | SIN_INFO |
| calib. fuera | Necesito integrar pagos con criptomonedas y Binance Pay en NubePyme. | 0.2739 | configuracion_plataforma.txt | SIN_INFO |
| calib. fuera | Se cayó el servidor de correo corporativo Outlook de la empresa. | 0.3589 | configuracion_plataforma.txt | SIN_INFO |
| calib. fuera | Cliente reporta error 508 de servidor al cargar el catálogo de product | 0.3314 | manual_webpay.txt | SIN_INFO |
| valid. dentro | Pasamos Webpay a producción y ahora todo da 401 no autorizado. | 0.2455 | manual_webpay.txt | REVISION |
| valid. dentro | La llave de API de Webpay tiene un espacio al final y falla la autenti | 0.1979 | manual_webpay.txt | ACEPTADO |
| valid. dentro | No me deja anular por un monto mayor al cobrado en OneClick, error 422 | 0.0641 | transbank_errores_webpay.txt | ACEPTADO |
| valid. dentro | Cambió la sociedad y hay que modificar el RUT de empresa en la cuenta. | 0.2861 | configuracion_plataforma.txt | SIN_INFO |
| valid. dentro | El comprador cerró la ventana de pago y la transacción quedó sin confi | 0.2362 | webpay_transaccion_pendiente.txt | ACEPTADO |
| valid. dentro | La URL de retorno de la inscripción OneClick no es pública y falla. | 0.1681 | oneclick_inscripcion.txt | ACEPTADO |
| valid. dentro | Se agotaron los folios del CAF para facturar. | 0.1569 | nubepyme_folios_factura.txt | ACEPTADO |
| valid. dentro | Hay que asignar un rol a un usuario nuevo para que vea Ventas. | 0.2933 | nubepyme_usuarios_permisos.txt | SIN_INFO |
| valid. dentro | Revisamos la anulación OneClick y el código 422 aparece al devolver de | 0.1759 | transbank_errores_webpay.txt | ACEPTADO |
| valid. dentro | Credenciales de integración usadas en producción en Webpay Plus. | 0.2153 | webpay_transaccion_pendiente.txt (incorrecto) | ACEPTADO |
| valid. fuera | El lector de código de barras no reconoce los productos. | 0.3773 | manual_webpay.txt | SIN_INFO |
| valid. fuera | Necesito un reporte de remuneraciones para el contador. | 0.3310 | nubepyme_usuarios_permisos.txt | SIN_INFO |
| valid. fuera | ¿Cómo conecto la balanza electrónica al computador de la caja? | 0.3424 | configuracion_plataforma.txt | SIN_INFO |
| valid. fuera | La página web de la tienda carga lento en celulares. | 0.3617 | nubepyme_folios_factura.txt | SIN_INFO |
| valid. fuera | Quiero aceptar pagos con PayPal desde el extranjero. | 0.2829 | webpay_transaccion_pendiente.txt | SIN_INFO |
| valid. fuera | El antivirus bloquea el instalador de un programa contable. | 0.3721 | configuracion_plataforma.txt | SIN_INFO |
| valid. fuera | ¿Cómo exporto el listado de ventas a Excel? | 0.4003 | nubepyme_folios_factura.txt | SIN_INFO |
| valid. fuera | Error 508 al subir imágenes del catálogo. | 0.3505 | transbank_errores_webpay.txt | SIN_INFO |