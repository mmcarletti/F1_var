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
  `Retry-After` ante un 429. OpenF1 no informa sus límites en los headers, así que es un
  límite conservador. Una carrera completa (46 pedidos) baja en unos 3 minutos.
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
  va desde su marcador hasta el siguiente. Si el primer marcador no está en la línea, el último
  sector la cruza y su fin queda mayor a 1: en Bakú, el sector 1 es `[0.9915, 1.031]`, o sea
  `[0.9915, 1] + [0, 0.031]`.
- **MultiViewer no tiene todos los años.** Si no tiene el pedido, devuelve el último que tenga
  sin avisar; `f1var circuit` lo advierte y el YAML guarda el año real (Bakú: 2022 para 2024).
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
   todos. Lo que pasa después de la bandera a cuadros (vuelta de enfriamiento) se descarta.
2. **Posición en la vuelta.** Cada muestra de `location` se asigna a su vuelta y se calcula
   `lap_frac`: distancia recorrida en la vuelta sobre el total de esa vuelta. Se cruza con
   velocidad, acelerador y freno de `car_data` por cercanía temporal (tolerancia 500 ms).
3. **Comparación.** Para cada pasada por el sector con bandera, se compara la velocidad media con
   la mediana de las pasadas limpias del mismo piloto por el mismo sector (mínimo 3).
4. **Tiempo de aviso y tramo reaccionable.** `warning_s` son los segundos que llevaba la bandera
   encendida cuando el auto entró al sector (negativo si se encendió con el auto ya adentro). La
   velocidad se mide solo en el tramo en que el piloto podía reaccionar: desde que la bandera lleva
   1 s encendida (`reaction_s`) hasta el final del sector, contra ese mismo tramo en sus vueltas
   limpias. `own_laps_faster_pct` dice qué parte de esas vueltas fue más rápida (50 % = su ritmo
   normal). La reducción del sector entero queda en `full_sector_reduction_pct`.
5. **Candidato** si la reducción en el tramo reaccionable es menor a 2 % con amarilla o a 5 % con
   doble amarilla. Severidad **alta** si además no levantó (acelerador mínimo ≥ 90) ni frenó;
   **media** si levantó o frenó. Si le quedó menos de la mitad del sector para reaccionar
   (`reactable_share < 0.5`), es una **bandera sorpresiva**: severidad **baja** y
   `surprise_flag: true`, porque no se lo puede comparar con la misma vara. Si salió del sector
   antes de poder reaccionar, no hay candidato.

### Sobrepaso con amarilla (v2)

`src/f1var/detectors/overtakes.py`.

1. Busca ganancias de posición en `position` mientras hay alguna amarilla activa.
2. Identifica a cada auto superado: los que estaban entre la posición nueva y la anterior y
   perdieron posición en ±5 s (una ganancia de dos posiciones supera a dos autos). Descarta el
   par si:
   - ese auto entró a boxes dentro de los 60 s, o
   - ese auto se movió 3 posiciones o más en ±60 s: se accidentó o se detuvo y los demás lo
     pasaron. En Bakú 2024 esto eliminó 14 falsos positivos del choque de Sainz y Pérez.
3. **Confirma con la ubicación.** Compara el avance de los dos autos (vuelta + `lap_frac`) entre
   30 s antes y 10 s después del cambio de posición:
   - si el que ganó la posición nunca quedó adelante, es un reacomodo del feed de posiciones y se
     descarta;
   - si lo pasó, toma el punto del cruce. Dentro de un sector con amarilla queda con severidad
     **media**, `location_confirmed: true`, `pass_sector` y `pass_lap_frac`. Fuera, es un
     sobrepaso legal y se descarta, **salvo que el mapa de sectores sea de otro año**: en ese caso
     el límite de la zona es dudoso y queda con severidad **baja** y
     `pass_outside_yellow_per_map: true`.
4. Sin telemetría, queda con severidad **baja** y `location_confirmed: false`.
5. Si el mismo piloto tiene una ganancia sin auto superado identificado y otra identificada a
   menos de 10 s, se queda solo con la identificada.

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
- **Vuelta 1.** OpenF1 a veces no informa `date_start` de la primera vuelta (en Bakú 2024, a 2
  de 20 pilotos); esas muestras quedan afuera de la comparación.
- **El umbral fijo es frágil.** En Bakú 2024, bajo la amarilla del sector 3, Bearman redujo
  1,8 %, Hamilton 2,2 %, Colapinto 2,3 % y Gasly 2,4 %: solo Bearman queda como candidato con el
  umbral de 2 %, aunque los cuatro hicieron casi lo mismo. Mejora pendiente: comparar cada
  pasada con la de los otros autos bajo la misma bandera.
- **"Levantó o frenó" no distingue una curva.** En un sector de frenada fuerte, frenar es lo
  normal; habría que compararlo con las vueltas limpias del mismo piloto.
- **La distancia entre dos autos tiene un error de 10 a 20 m.** La posición en la vuelta de
  cada auto sale de sumar las distancias entre sus propias muestras de ubicación y normalizar por
  el largo de su vuelta; el ruido se acumula distinto en cada auto. Alcanza para saber si hubo
  sobrepaso, pero no para ubicar el cruce al metro: un cruce a menos de ~20 m del límite de un
  sector puede caer del otro lado. Mejora pendiente: proyectar todas las posiciones sobre el
  mismo trazado de referencia (el de MultiViewer, que ya define los sectores).
- **VSC y safety car.** Las vueltas bajo VSC cuentan como pasadas limpias si no coinciden con
  una amarilla de sector, y bajan la velocidad de referencia (el detector queda más permisivo).

## Validación con datos reales

### Barcelona 2026: misma bandera, una sola sanción

Sesión 11307, vuelta 40, amarilla en el sector 10 (curva 9) a las 13:58:31 UTC. Nueve autos
pasaron por el sector con la bandera antes del virtual safety car (13:59:03). Los comisarios
sancionaron a Colapinto con 10 s después de la carrera (cayó del 8° al 10°) y revisaron a
Hamilton sin sancionarlo. Con la regla de F1_var (`analysis/barcelona_2026.py`):

- **Colapinto:** 18,6 s de aviso; en el tramo reaccionable fue 2,4 % más rápido que su ritmo
  normal (solo el 12 % de sus vueltas limpias fue más rápido). A revisión: coincide con la FIA.
- **Hamilton:** estaba 1,5 s adentro del sector cuando se encendió la bandera (18 % del sector
  para reaccionar): bandera sorpresiva, a criterio humano. Coincide con la FIA.
- **Lawson:** 21 s de aviso, 2 s detrás de Colapinto, 0,5 % más rápido que su ritmo normal (36 %).
  A revisión; la FIA no lo anotó. Fue el que heredó el 8° puesto.
- **Los otros seis** (Gasly, Russell, Antonelli, Norris, Verstappen, Bearman): más lentos que su
  ritmo normal (72 a 98 %).

Con la misma sanción para Colapinto y Lawson, el orden del 8° al 10° habría sido Lindblad,
Colapinto, Lawson. Un umbral fijo de 2 % sobre el sector entero marca a 5 de los 9; compararlos
contra sus propias vueltas, en el tramo reaccionable, separa a los dos casos.

### Zandvoort 2026: 4 de 4 sancionados encontrados

Sesión 11353, 72 vueltas, 73 amarillas de sector. Los comisarios sancionaron cuatro infracciones
con bandera amarilla y revisaron una quinta sin sanción. El detector marca 9 candidatos:

- **Vuelta 1, curva 14.** Verstappen se detuvo y cayó del 7° al 22° en 10 segundos.
  - **Lindblad** (drive-through): detectado, supera a Gasly.
  - **Colapinto** (drive-through): detectado, supera a Tsunoda.
  - **Ocon** (sin sanción): detectado, supera a Albon.

  Los tres como sobrepasos de severidad baja: la ubicación confirma el cruce con doble amarilla
  en pista, pero según el mapa de sectores (de 2021) un poco después de la zona con bandera.
- **Vuelta 54, sector 5** (la FIA lo comunicó en la vuelta 66; las vueltas son las del líder).
  - **Lawson** (10 s): entró 0,7 s antes de la bandera; en el tramo en que podía reaccionar
    (52 % del sector) pasó 1,3 % más rápido que en sus vueltas limpias.
  - **Colapinto** (10 s): entró 0,1 s después; en el tramo reaccionable (70 %) pasó 1,5 % más
    rápido.

  Los dos con severidad media. Lawson queda justo arriba del límite de bandera sorpresiva.
- **Sin investigar por la FIA:** Sainz (vuelta 3, redujo 1,6 % con 0,8 s de aviso, media) y tres
  sobrepasos de severidad baja fuera de la zona según el mapa (Bortoleto, Pérez y Antonelli).
- **Albon** ya no es candidato: entró 3,3 s antes de la bandera y salió del sector antes de poder
  reaccionar.

Qué enseñó esta carrera:

- **La bandera se muestra antes del mensaje.** La FIA fecha las infracciones de la vuelta 1 a las
  13:04:49 UTC; el primer mensaje de doble amarilla en `race_control` es de las 13:04:56. Las
  horas entre paréntesis de los mensajes de los comisarios están en hora local.
- **Una infracción con amarilla no siempre es no frenar.** En la vuelta 1 todos iban un 25 % más
  lentos que en vuelta limpia; la infracción fue adelantar.
- **El mapa de sectores importa.** Con un mapa de otro año, descartar como legal un sobrepaso a
  pocos cientos de metros de la bandera es demasiado confiado.

### Bakú 2024: de 17 candidatos a 4

Sesión 9598, en seco, 51 vueltas. De 20 ventanas de amarilla, 7 fueron antes de la largada y 8
después de la bandera a cuadros; quedan 4 en carrera.

- **v0: 17 candidatos.** 15 eran "sobrepasos" a Sainz y Pérez tras su choque en la vuelta 50:
  los demás pasaron autos accidentados.
- **v3: 4 candidatos.**
  - **Bearman y Hamilton, vuelta 50, sector 3, amarilla simple,** con 34 s de aviso: en el tramo
    reaccionable redujeron 1,7 % y 1,6 % (umbral 2 %), severidad media.
  - **Hamilton y Bearman pasando a Hülkenberg:** severidad baja. La ubicación ubica el cruce a
    las 12:34:19, en la fracción 0,253 de la vuelta, unos 180 m después de la zona con doble
    amarilla, con un mapa de sectores de 2022.

  Ninguno aparece en los mensajes de los comisarios durante la carrera. Sí figuran, para
  investigar después de la carrera, infracciones al virtual safety car (desplegado a las
  12:34:38) de Hülkenberg, Verstappen, Ocon y Gasly. Lo que se decidió después está en los
  documentos de la FIA, que todavía no cruzamos.
