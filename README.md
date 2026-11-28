# F1_var

Un "VAR" para las sanciones de Fórmula 1: detecta posibles infracciones a partir de datos y
video, las pone frente a los comisarios con toda la evidencia y deja un registro público e
inmutable de cada decisión.

El objetivo es la **transparencia y la equidad**: que casos similares reciban decisiones
similares, sin importar el equipo o el piloto, y que eso se pueda medir.

> El sistema **propone, no sanciona**. Toda decisión es humana y queda justificada.

## Qué detecta (MVP)

| Detector | Datos | Estado |
|---|---|---|
| Desaceleración insuficiente con bandera amarilla / doble amarilla | OpenF1: race_control, car_data, location, laps | ✅ v0 |
| Sobrepaso bajo amarilla | OpenF1: position, pit | ✅ v0 (confianza baja, sin ubicación) |
| Límites de pista | Posición + visión por computadora | 🔜 |
| Toques leves | Proximidad + telemetría + radio + video | 🔜 |

Además incluye **modo de revisión ciega**: los pilotos se muestran como "Auto A / Auto B" y el
mapeo real queda sellado aparte hasta que se registra la decisión.

## Estructura

```
src/f1var/
  openf1.py          cliente de la API de OpenF1
  ingest.py          descarga de sesiones a Parquet (local / S3)
  flags.py           ventanas de bandera amarilla desde race_control
  track.py           posición en la vuelta y zonas de sectores de comisarios
  detectors/         detectores (amarillas, sobrepasos)
  blind.py           revisión ciega
  cli.py             comando `f1var`
config/circuits/     mapeo de sectores de comisarios por circuito
infra/bootstrap/     state remoto, OIDC GitHub → AWS, roles, presupuesto (se aplica una vez)
infra/envs/dev/      data lake, Athena, tabla de casos, auditoría WORM
docs/                documentación en dos capas (ver docs/README.md)
```

## Uso local

```bash
python -m venv .venv && source .venv/bin/activate   # en Windows: .venv\Scripts\activate
pip install -e ".[dev,aws]"

# 1. Elegir una sesión: https://api.openf1.org/v1/sessions?year=2024&session_name=Race
f1var ingest --session-key <SESSION_KEY> --out data/raw

# 2. Correr los detectores
f1var detect --session-dir data/raw/<SESSION_KEY> --out candidates.csv

# 2b. Igual, pero en modo ciego
f1var detect --session-dir data/raw/<SESSION_KEY> --out candidates.csv --blind-salt "gp-x"
```

Tests: `pytest -q` · Lint: `ruff check .`

## Infraestructura en AWS

Sin claves de larga duración: GitHub Actions se autentica por **OIDC**.

1. **Bootstrap (una vez, desde tu máquina):**
   ```bash
   cd infra/bootstrap
   cp terraform.tfvars.example terraform.tfvars   # completar budget_email
   terraform init && terraform apply
   ```
2. En GitHub → *Settings → Secrets and variables → Actions → Variables*, cargar los outputs:
   `TF_STATE_BUCKET`, `AWS_PLAN_ROLE_ARN`, `AWS_APPLY_ROLE_ARN` y `AWS_ACCOUNT_ID`
   (este último hace que Terraform se niegue a aplicar en cualquier otra cuenta).
3. En *Settings → Environments*, crear `dev` con **revisores obligatorios**.
4. Desde ahí: cada PR que toque `infra/` corre `plan`; el merge a `main` corre `apply`
   (previa aprobación en el environment).

El bootstrap crea un presupuesto mensual con alertas al 50/80/100% medido **sin créditos**,
para ver el consumo real aunque la factura dé cero.

## Advertencias

- Los umbrales de desaceleración **no son los oficiales** de la FIA (no son públicos); son
  configurables y quedan registrados en la evidencia de cada candidato.
- Sin `config/circuits/<circuito>.yaml`, las zonas de los sectores de comisarios se aproximan
  repartiendo la vuelta en partes iguales y el candidato queda marcado como aproximado.
- Las imágenes de las transmisiones de F1 tienen derechos: para video usar material propio o
  de simuladores.

Ver la [documentación](docs/README.md): una [visión general](docs/overview.md) para cualquiera y la parte técnica en [datos y detectores](docs/detectors.md) y [arquitectura](docs/architecture.md).
