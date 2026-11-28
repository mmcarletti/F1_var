# Arquitectura

Parte técnica de la documentación (ver el [índice](README.md)). Este documento separa tres cosas que es fácil mezclar: **lo que existe hoy**, **lo que falta
para cerrar la fase 1** (auditoría retroactiva) y **la visión a futuro**. Al final está la
pregunta central del proyecto: quién decide si hay penalidad.

## 1. Quién decide si hay penalidad

**Ningún servicio de AWS decide. Decide siempre un comisario humano.**

El software solo hace tres cosas:

1. **Detecta candidatos.** Los detectores (`src/f1var/detectors/`) son reglas en Python con
   umbrales configurables, no un modelo que "juzga". Un candidato dice, por ejemplo: "el auto 44
   pasó por el sector 7 con doble amarilla un 1,2 % más lento que en sus vueltas limpias, y el
   umbral es 5 %". Los umbrales no son los oficiales de la FIA (no son públicos) y quedan
   registrados en la evidencia de cada candidato.
2. **Arma la evidencia.** Telemetría, ventana de bandera, vueltas de referencia y, en el futuro,
   el clip de video y casos similares anteriores.
3. **Registra todo.** Qué se propuso, qué se descartó, quién decidió, qué y por qué.

Aunque en el futuro se sume IA (Bedrock para resumir un clip o SageMaker para detectar límites
de pista), su salida es **más evidencia o un borrador**, nunca la decisión. La decisión tiene un
autor humano identificado y una justificación escrita.

### Cómo se garantiza (no solo por convención)

Hoy la regla "el sistema propone, el humano decide" vale porque la salida es un CSV y la
decisión no existe en el sistema. Cuando haya un flujo de revisión, la regla se hace cumplir con
IAM:

- El rol de los detectores puede **crear** casos en DynamoDB, pero una condición
  `dynamodb:Attributes` le impide escribir los campos de decisión (`decision`, `decided_by`,
  `justification`, `decided_at`).
- Solo un comisario autenticado (Cognito) puede escribir esos campos, a través de una API que
  completa `decided_by` con su identidad, no con un valor que mande el cliente.
- Cada cambio de la tabla pasa por el stream a un registro inmutable (S3 Object Lock): si
  alguien edita una decisión, la versión anterior queda.

```mermaid
sequenceDiagram
    autonumber
    participant D as Detectores (código)
    participant C as DynamoDB: casos
    participant R as Comisario (humano)
    participant A as Auditoría WORM (S3 Object Lock)

    D->>C: crea candidato (estado PENDIENTE, evidencia, umbrales)
    C-->>A: stream: candidato creado
    R->>C: lee el caso en modo ciego ("Auto A / Auto B")
    R->>C: registra decisión + justificación (sanciona / descarta)
    C-->>A: stream: decisión, autor y hora
    Note over R,C: recién ahora se revela la identidad del piloto
    C-->>A: stream: cualquier cambio posterior también queda
```

## 2. Lo que existe hoy

```mermaid
flowchart LR
    subgraph EXT["Fuentes externas"]
        OF["OpenF1 API<br/>(datos históricos 2023+)"]
        MV["MultiViewer API<br/>(sectores de comisarios)"]
    end

    subgraph LOCAL["Tu máquina"]
        CLI["f1var CLI<br/>ingest · detect · circuit"]
        PQ[("data/raw/*.parquet")]
        CSV["candidates.csv<br/>(+ mapeo ciego aparte)"]
        YAML["config/circuits/*.yaml"]
    end

    subgraph GH["GitHub (repo público)"]
        CI["ci.yml<br/>ruff + pytest"]
        TFW["terraform.yml<br/>validate · plan en PR · apply en main"]
    end

    subgraph AWS["AWS · cuenta personal · us-east-1"]
        subgraph BOOT["infra/bootstrap · APLICADO"]
            OIDC["OIDC GitHub"]
            RP["rol f1var-github-plan<br/>(solo lectura)"]
            RA["rol f1var-github-apply<br/>(PowerUser + IAM con boundary)"]
            BND["f1var-workload-boundary"]
            ST[("S3 f1var-tfstate")]
            BUD["Budget USD 50/mes<br/>(sin créditos)"]
        end
        subgraph DEV["infra/envs/dev · EN EL PR, SIN APLICAR"]
            LAKE[("S3 lake")]
            GLUE["Glue Data Catalog"]
            ATH["Athena workgroup<br/>(corte 10 GB/query)"]
            DDB[("DynamoDB casos<br/>on-demand + stream")]
            AUD[("S3 auditoría<br/>Object Lock")]
        end
    end

    OF --> CLI
    MV --> CLI
    CLI --> PQ --> CLI
    CLI --> CSV
    CLI --> YAML
    CLI -. "ingest --s3 (opcional)" .-> LAKE

    TFW -- "OIDC (sin claves)" --> OIDC
    OIDC --> RP
    OIDC --> RA
    RP --> ST
    RA --> ST
    RA -. "crea roles solo con" .-> BND
    RA -. "apply al mergear" .-> DEV
    GLUE --- LAKE
    ATH --> LAKE
    DDB -. "stream: sin consumidor todavía" .-> AUD
```

**Qué corre y dónde:**

- **Todo el cómputo es local.** `f1var ingest` baja una carrera de OpenF1 a Parquet;
  `f1var detect` genera los candidatos en un CSV; `f1var circuit` genera el mapeo de sectores
  de comisarios. Nada de esto corre en AWS.
- **AWS hoy es solo infraestructura de base:** el state de Terraform, los roles que usa GitHub
  Actions por OIDC y el presupuesto. Ninguno de esos recursos cobra por hora.
- **`infra/envs/dev`** (data lake, catálogo, Athena, tabla de casos y bucket de auditoría) se
  aplica recién cuando el PR entra a `main`, con aprobación manual en el environment `dev`.
  Tampoco tiene nada prendido: se paga por almacenamiento, por GB escaneado en Athena y por
  request en DynamoDB.
- **No hay Lambdas, contenedores ni endpoints.**

### Seguridad de la infraestructura

- **GitHub Actions no tiene claves de AWS.** Se autentica por OIDC y cada rol acepta solo
  tokens de este repo: `plan` para PRs y `main`; `apply` solo para el environment `dev`, que
  exige aprobación.
- **El rol de apply no puede escalar a admin.** Solo crea roles `f1var-*` que lleven el
  permissions boundary `f1var-workload-boundary` (servicios de datos y cómputo, sin IAM ni
  Organizations). Además tiene denies explícitos: no puede modificar el boundary ni los roles de
  GitHub, quitar boundaries ni usar IAM Identity Center (aplicado; verificado con
  `iam simulate-principal-policy`). Tampoco puede saltear la retención del registro de auditoría
  (`s3:BypassGovernanceRetention`; solo código, sin aplicar).
- **`allowed_account_ids`:** Terraform se niega a correr en cualquier cuenta que no sea la
  configurada (por variable, nunca en el código).
- **El presupuesto mide el costo bruto**, sin créditos, para ver el consumo real aunque la
  factura dé cero.

## 3. Lo que falta para cerrar la fase 1 (auditoría retroactiva)

La fase 1 responde, con datos históricos: ¿qué candidatos claros nunca se investigaron? ¿Casos
parecidos recibieron sanciones distintas?

```mermaid
flowchart LR
    OF["OpenF1<br/>temporada completa"] --> ING["f1var ingest<br/>(local o tarea batch)"]
    ING --> LAKE[("S3 lake<br/>Parquet particionado<br/>por año / sesión")]
    LAKE --> ATH["Athena<br/>consultas entre carreras"]
    LAKE --> DET["f1var detect"]
    DET --> DDB[("DynamoDB casos")]
    FIA["Documentos de decisiones<br/>de la FIA (PDF)"] --> PARSE["extracción de<br/>decisiones"]
    PARSE --> LAKE
    ATH --> CRUCE["cruce candidatos ↔ decisiones FIA<br/>· candidatos sin investigar<br/>· sanciones distintas para casos similares"]
    DDB --> CRUCE
    DDB -- stream --> LAM["Lambda auditora<br/>(en código, sin aplicar)"]
    LAM --> AUD[("S3 auditoría<br/>Object Lock, encadenado por hash")]
    CRUCE --> BLOG["métricas normalizadas<br/>→ primer post del blog"]
```

**Piezas pendientes:**

1. **Ingesta de una temporada a S3**, particionada por año y sesión, con tablas en el catálogo
   de Glue.
2. **Lambda auditora** (`src/f1var/audit.py`, `infra/envs/dev/audit.tf`; en código, sin
   aplicar): consume el stream de DynamoDB y escribe cada cambio en el bucket con Object Lock,
   encadenado por hash. Hasta que se aplique, el stream guarda los cambios 24 h y después se
   pierden. Ver la sección 5.
3. **Extracción de las decisiones de la FIA** (los PDF de cada GP) a una tabla consultable.
4. **El cruce**, con las métricas de `docs/transparency.md`: tasa de investigación dado un
   candidato, severidad dado un caso similar, con intervalos de confianza.

## 4. Visión a futuro (fases 2 a 4)

Nada de esto existe todavía. Queda como dirección, no como compromiso.

```mermaid
flowchart TB
    SRC["OpenF1 en vivo / replay histórico<br/>+ clips de video"] --> KIN["Kinesis Data Streams"]
    KIN --> FL["Managed Service for Apache Flink<br/>(reglas por sector en tiempo real)"]
    FL -- "evento: candidato" --> EB["EventBridge"]
    EB --> SF["Step Functions<br/>(arma el expediente)"]
    SF --> CLIP["recorte de clip ±5 s"]
    SF --> SM["SageMaker endpoint asíncrono<br/>(visión: límites de pista, toques)<br/>escala a cero"]
    SF --> BR["Bedrock<br/>(resumen del clip, casos similares<br/>desde una Knowledge Base)"]
    CLIP & SM & BR --> DDB[("DynamoDB casos")]
    DDB --> UI["panel de comisarios<br/>(modo ciego)"]
    UI -- "decisión humana" --> DDB
    DDB -- stream --> AUD[("auditoría WORM")]
    AUD --> PUB["portal público de decisiones"]
```

- **Fase 2, replay en vivo:** reemitir sesiones históricas a Kinesis a velocidad real y correr
  las reglas en Flink. Es la forma de probar el tiempo real sin pagar los datos en vivo.
- **Fase 3, video:** límites de pista y toques con visión por computadora. Antes de confiar en
  un detector hay que medir su precisión por librea y por cobertura de TV (ver
  `docs/transparency.md`, punto 8).
- **Fase 4, jurisprudencia:** reglamento y decisiones previas en una Knowledge Base, para
  sugerir sanciones por precedente y medir la consistencia.

Bedrock y SageMaker producen **evidencia y borradores**. La decisión sigue siendo del flujo de la
sección 1.

## 5. Registro de auditoría encadenado

```mermaid
flowchart LR
    T[("DynamoDB casos")] -- "stream<br/>(imagen vieja y nueva)" --> L["Lambda audit-writer"]
    L -- "1. lee HEAD" --> H["chain/HEAD<br/>(hash + seq del último)"]
    L -- "2. escribe cada evento<br/>(If-None-Match)" --> E[("chain/entries/HASH.json<br/>Object Lock")]
    L -- "3. mueve HEAD<br/>(If-Match)" --> H
    V["f1var audit-verify"] -- "recorre desde HEAD<br/>y recalcula hashes" --> E
```

- **Cada evento es un objeto inmutable** con la imagen vieja y nueva del caso, el `event_id` del
  stream y el hash del registro anterior. El nombre del objeto es su propio hash (SHA-256 del
  JSON canónico).
- **`chain/HEAD` apunta al último registro.** Se mueve con escritura condicional de S3: si dos
  invocaciones escriben a la vez (dos shards del stream), una pierde, relee HEAD y reintenta.
  La cadena nunca se bifurca; lo que escribió el intento perdido queda como huérfano.
- **`f1var audit-verify --bucket <audit_bucket>`** recorre la cadena hasta el primer registro y
  avisa si falta un eslabón, si un registro fue alterado o si se corta la secuencia. Informa
  aparte los huérfanos y los duplicados.
- **Garantía de al menos una vez:** un lote fallido se reintenta hasta que vence en el stream
  (24 h). Es preferible frenar a saltearse eventos. Si la Lambda falla después de mover HEAD,
  un evento puede quedar dos veces; el verificador lo marca por `event_id`.
- **Permisos mínimos:** el rol solo lee el stream de la tabla, escribe y lee bajo `chain/` y
  escribe sus logs. No tiene `DeleteObject` ni `BypassGovernanceRetention`, y lleva el
  boundary.
- **Límite conocido:** en dev el bucket usa Object Lock en modo GOVERNANCE. El rol de apply
  tiene un deny explícito de `s3:BypassGovernanceRetention`, pero un admin de la cuenta todavía
  puede saltear la retención. En prod hay que usar modo COMPLIANCE, que no lo libera nadie, ni
  el dueño de la cuenta.

## Costos

- **Hoy:** prácticamente cero (state de Terraform y presupuesto).
- **Fase 1:** S3, Athena por GB escaneado, DynamoDB on-demand y una Lambda por eventos. Con el
  corte de 10 GB por query y el lifecycle de los resultados de Athena, el riesgo de una factura
  sorpresa es bajo.
- **Fases 2 a 4:** acá está lo caro (Kinesis y Flink se cobran por hora; los endpoints GPU y
  Bedrock, por uso). Regla del proyecto: nada prendido 24/7, endpoints asíncronos con escala a
  cero, y prender Kinesis/Flink solo durante un replay.
