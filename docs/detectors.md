# Datos y detectores

## Datos

### OpenF1

API pública con datos de 2023 en adelante. `f1var ingest --session-key N` baja una sesión a
`data/raw/N/*.parquet`:

- `sessions`, `drivers`, `laps`, `race_control`, `position` y `pit`, de una vez.
- `car_data` y `location`, piloto por piloto, porque son pesados.

Detalles:

- Todas las fechas se normalizan a UTC (`pd.to_datetime(..., utc=True)`).
- El cliente (`openf1.RateLimiter`) limita a 3 pedidos por segundo y 30 por minuto y respeta
  `Retry-After` ante un 429. Los límites están pendientes de confirmar con los headers reales.
- **Durante una sesión en vivo, OpenF1 cierra toda la API, también los datos históricos,** a
  quien no tiene key, y responde 401. El cliente lo informa con `OpenF1Unavailable`.

### Sectores de comisarios

Las banderas amarillas se muestran por sector de comisarios (Melbourne tiene 20), pero OpenF1 no
dice dónde está cada uno. `f1var circuit --circuit-key K --year Y --name <circuit_short_name>`
los toma de la API de circuitos de MultiViewer, la misma que usa FastF1 en
`get_circuit_info()`.

- Cada sector trae `length`: la distancia desde la línea de control, en decímetros, medida sobre
  la polilínea del trazado. Se validó con Melbourne 2024 proyectando cada marcador sobre la
  polilínea.
- Se guarda como fracción de vuelta (0 a 1) en `config/circuits/<circuito>.yaml`. Cada sector
  va desde su marcador hasta el siguiente.
- Sin ese archivo, la vuelta se reparte en partes iguales y la evidencia queda marcada con
  `zone_is_approximate: true`.
- Los `circuit_key` son los del livetiming de F1, los mismos que devuelve OpenF1.

## Detectores

Los umbrales no son los oficiales de la FIA, que no son públicos. Son configurables y cada
candidato guarda los que se usaron.

### Desaceleración insuficiente con amarilla (v0)

`src/f1var/flags.py`, `src/f1var/track.py`, `src/f1var/detectors/yellow_flags.py`.

1. **Ventanas de bandera** desde `race_control`. `YELLOW` o `DOUBLE YELLOW` abren un sector (un
   paso de amarilla a doble amarilla cierra la ventana anterior y abre otra); `CLEAR` o `GREEN`
   del sector lo cierran; una bandera de pista (`CLEAR`, `GREEN`, `RED`, `CHEQUERED`) cierra
   todos.
2. **Posición en la vuelta.** Cada muestra de `location` se asigna a su vuelta y se calcula
   `lap_frac`: distancia recorrida en la vuelta sobre el total de esa vuelta. Se cruza con
   velocidad, acelerador y freno de `car_data` por cercanía temporal (tolerancia 500 ms).
3. **Comparación.** Para cada pasada por el sector con bandera, se compara la velocidad media con
   la mediana de las pasadas limpias del mismo piloto por el mismo sector (mínimo 3).
4. **Candidato** si la reducción es menor a 2 % con amarilla o a 5 % con doble amarilla.
   Severidad **alta** si además no levantó (acelerador mínimo ≥ 90) ni frenó; **media** si
   levantó o frenó.

### Sobrepaso con amarilla (v0)

`src/f1var/detectors/overtakes.py`.

1. Busca ganancias de posición en `position` mientras hay alguna amarilla activa.
2. Identifica al auto superado (el que perdió esa posición en ±5 s) y descarta el caso si ese auto
   entró a boxes dentro de los 60 s.
3. Queda con severidad **baja**: los datos de posición no dicen dónde fue el sobrepaso, así que
   falta confirmar con ubicación o video que ocurrió dentro del sector con bandera
   (`location_confirmed: false`).

### Qué guarda un candidato

Ejemplo ilustrativo, no es un caso real:

```text
type          yellow_flag_slowing
severity      alta
car           Auto C            # modo ciego
lap · sector  23 · 7 · DOUBLE YELLOW
evidence
  mean_speed_kmh         271.4
  reference_speed_kmh    274.7   # mediana de 31 pasadas limpias
  reduction_pct          1.2     # requerido: 5.0
  lifted                 false   # acelerador mínimo 99, sin freno
  zone_lap_frac          [0.412, 0.455]
  zone_is_approximate    false
  thresholds             {single_pct: 2.0, double_pct: 5.0, lift_throttle: 90.0, ...}
rule_note     Umbral configurable, no oficial: requiere revisión humana.
```

## Candidatos en el lake

`f1var detect --session-dir data/raw/N --lake <destino>` escribe además los candidatos como
Parquet en `<destino>/candidates/year=<año>/<session_key>.parquet`. El destino puede ser una
carpeta local o `s3://bucket/prefijo`. En Athena se consultan con la tabla `candidates` de Glue.

- **Un archivo por sesión.** Volver a correr `detect` sobre la misma sesión lo reemplaza, así el
  lake no acumula duplicados.
- **Números de piloto reales**, aunque se use `--blind-salt`: el cruce con las decisiones de la
  FIA y la auditoría necesitan la identidad. El modo ciego aplica solo al CSV para quien revisa.
- **`case_id` determinístico:** hash de sesión, tipo, piloto, vuelta, sector y momento. El mismo
  candidato tiene el mismo id en cada corrida. No va en el CSV ciego, porque con 20 pilotos el
  hash se revierte probando todos.
- **`evidence` como JSON en texto:** en Athena, `json_extract_scalar(evidence, '$.reduction_pct')`.
- Guarda también `detector_version` y `generated_at`, para saber con qué versión y umbrales salió
  cada candidato.

## Revisión ciega

`f1var detect --blind-salt <salt>` reemplaza los números de piloto por "Auto A", "Auto B", etc.,
también en la evidencia (el auto superado en un sobrepaso). El orden depende de un hash con el
salt, no del número ni del equipo. El mapeo real se guarda aparte, en `<salida>.mapping.json`, y
no se comparte con quien revisa.

## Límites conocidos

- **Lluvia.** Las vueltas de referencia cambian demasiado; una carrera con agua necesita otro
  criterio de comparación.
- **Vuelta 1.** Si OpenF1 no informa `date_start` de la primera vuelta, esas muestras quedan
  afuera de la comparación. Falta confirmarlo con datos reales.
- **Ingesta real.** Todavía no se probó contra la API real; los tests usan una sesión sintética.
