# Arquitectura

## Flujo completo (objetivo)

```
OpenF1 / clips de video
   │
   ├─ Fargate (poller OpenF1) ──► Kinesis Data Streams
   └─ S3 (clips) / Kinesis Video Streams
                │
   Managed Service for Apache Flink (ventanas por sector, reglas)
                │  evento "candidato a infracción"
          EventBridge ──► Step Functions (expediente del incidente)
                           ├─ recorte del clip ±5 s
                           ├─ SageMaker (endpoint asíncrono GPU: detección/segmentación)
                           ├─ Bedrock (resumen del clip + borrador de veredicto)
                           ├─ Bedrock Knowledge Base (reglamento + decisiones previas)
                           └─ cola de revisión humana (modo ciego)
                                   │
              DynamoDB (casos) ──stream──► S3 Object Lock (auditoría WORM)
                                   │
              Amazon Managed Grafana (panel de comisarios) · portal público
```

## Fases

1. **Auditoría retroactiva (actual).** Datos históricos de OpenF1 (2023+) → Parquet en S3 →
   detectores en batch → cruce con los documentos de decisiones de la FIA. Responde:
   ¿qué candidatos claros nunca se investigaron? ¿casos similares tuvieron sanciones distintas?
2. **Replay "en vivo".** Re-emitir sesiones históricas a Kinesis a velocidad real y correr las
   reglas en Flink. Panel en Grafana con alertas.
3. **Video.** Límites de pista y toques con visión por computadora (SageMaker), usando
   material propio o de simuladores para entrenar.
4. **Jurisprudencia.** Knowledge Base con el reglamento y decisiones previas para sugerir
   sanciones por precedente y medir consistencia.

## Costos

- Fase 1 es casi todo S3 + Athena + cómputo local: costo muy bajo.
- Lo caro son los endpoints GPU y Bedrock: endpoints asíncronos con escala a cero, Fargate
  Spot y el presupuesto del bootstrap con alertas.
