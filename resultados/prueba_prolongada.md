# Prueba prolongada de recursos (40 solicitudes)

Equipo `Manfred` (Intel64 Family 6 Model 154 Stepping 3, GenuineIntel, 15.6 GB RAM)

| Métrica | Primera mitad (prom.) | Segunda mitad (prom.) | Pendiente (MB/solicitud) |
|---|---|---|---|
| RAM proceso Python | 141.4 | 68.4 | -3.190 |
| RAM procesos Ollama | 96.5 | 98.3 | +0.084 |
| VRAM del modelo (ollama ps) | 2559.6 | 2559.6 | +0.000 |
| Latencia (ms) | 7648 | 7791 | +4.5 |

- Uso de GPU: SÍ, el modelo tiene memoria asignada en GPU.
- Interpretación: una pendiente de RAM cercana a 0 indica que no hubo crecimiento sostenido de memoria durante esta prueba. No demuestra la ausencia total de fugas en periodos más largos.