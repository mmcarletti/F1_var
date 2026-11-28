# F1_var

"VAR" para sanciones de F1: detecta posibles infracciones con datos de OpenF1 (y video) y se
las muestra a los comisarios con evidencia. El sistema propone y el humano decide. Los ejes son
la transparencia y la equidad: revisión ciega ("Auto A / Auto B"), consistencia contra
precedentes, registro de lo que NO se investigó, auditoría inmutable (S3 Object Lock) y métricas
de equidad normalizadas.

## Reglas (no negociables)

1. **Sin atribución a Claude.** Nada de `Co-Authored-By`, "Generated with Claude Code" ni links
   de sesión en commits, PRs ni archivos. Los commits van a nombre del autor del repo.
2. **El repo es público.** Nada de secretos, account IDs, ARNs ni tfvars reales en el código.
   La cuenta de AWS se pasa por variable: `terraform.tfvars` local (en `.gitignore`) o la
   variable `AWS_ACCOUNT_ID` de GitHub. Los ejemplos usan placeholders (`<TU_ACCOUNT_ID>`).
3. **Antes de cualquier `terraform apply`:** correr `aws sts get-caller-identity`, mostrar el
   plan y esperar el OK explícito. Nunca aplicar sin ese OK.
4. **Cuidar los créditos** (USD 500 de AWS Community Builders): nada prendido 24/7, endpoints
   asíncronos y escala a cero. El presupuesto mide costo bruto (sin créditos).
5. Responder en español rioplatense.

## Desarrollo

```bash
python3.13 -m venv .venv && .venv/bin/pip install -e ".[dev,aws]"
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest -q
terraform fmt -check -recursive infra
terraform -chdir=infra/envs/dev init -backend=false && terraform -chdir=infra/envs/dev validate
```

CI usa Python 3.12 y Terraform 1.10.5. Los tests usan una sesión sintética, sin red.

## IAM

El rol de apply de GitHub solo puede crear roles `f1var-*` que lleven el permissions boundary
`f1var-workload-boundary` (output `workload_boundary_arn` del bootstrap). Todo `aws_iam_role` en
`infra/envs/*` tiene que declarar
`permissions_boundary = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/f1var-workload-boundary"`
o el apply falla con AccessDenied. Si un workload necesita un servicio nuevo, se agrega a
`workload_services` en `infra/bootstrap/main.tf` y se aplica el bootstrap a mano (regla 3).

## Datos

- `f1var ingest --session-key N` baja una sesión de OpenF1 a `data/raw/N/*.parquet`.
  `f1var detect --session-dir data/raw/N` genera los candidatos.
- OpenF1 gratis: el cliente limita a 3 req/s y 30 req/min (`openf1.RateLimiter`); OpenF1 no
  informa sus límites en headers, así que es conservador. Una carrera baja en unos 3 minutos. **Durante una sesión en
  vivo, OpenF1 cierra toda la API (también las sesiones pasadas) a quien no tenga key** y
  responde 401. Si falla un fin de semana de carrera, esperar a que termine la sesión.
- Todas las fechas son UTC (`pd.to_datetime(..., utc=True)`).
- Sectores de comisarios: `f1var circuit --circuit-key K --year Y --name <circuit_short_name>`
  genera `config/circuits/<nombre>.yaml` desde la API de MultiViewer. Sin ese archivo, los
  detectores reparten la vuelta en partes iguales y marcan `zone_is_approximate: true`.
- Los umbrales de los detectores no son los oficiales de la FIA (no son públicos): son
  configurables y quedan registrados en la evidencia de cada candidato.
