# Principios de transparencia y equidad

El objetivo no es asumir que hay sesgo, sino **poder medirlo**. Si existe, el sistema lo
muestra con datos; si no existe, también, y eso refuerza la confianza en las decisiones.

## 1. El sistema propone, el humano decide
Cada candidato llega con evidencia y una sugerencia. La decisión y su justificación son
siempre de un comisario y quedan registradas.

## 2. Revisión ciega
Durante la revisión se muestra "Auto A vs Auto B": número oculto, telemetría anónima y video
con la librea atenuada. La identidad se revela recién al registrar la decisión. Si la decisión
cambia después de ver quién es, ese cambio queda en el registro.

## 3. Consistencia contra precedentes
Cada caso se describe con variables comparables (tipo, ventaja obtenida, consecuencia, sesión,
reincidencia). Si la sanción se aparta mucho de casos similares, se exige justificación escrita.

## 4. Registrar también lo que no se investigó
Todo candidato descartado queda en el log con quién lo descartó y por qué. Las omisiones son
donde más fácil se esconde un sesgo.

## 5. Registro inmutable
Candidatos, vistas, decisiones y justificaciones se escriben en S3 con Object Lock (WORM) y
encadenados por hash. Nadie puede reescribir la historia.

## 6. Portal público
Cada decisión se publica con resumen de evidencia, lo que sugirió el sistema y, si el
comisario se apartó, la diferencia y su justificación.

## 7. Métricas de equidad bien normalizadas
- Tasa de investigación **dado un candidato**, por equipo y piloto (no sanciones absolutas).
- Severidad **dado un caso similar**.
- Tiempo hasta la decisión.
- Corte por panel de comisarios (rotan por GP).
- Siempre con intervalos de confianza: con pocos casos es fácil ver sesgos que son ruido.

## 8. Auditar el propio modelo
La visión por computadora puede tener sesgos propios (contraste de cada librea contra la línea
blanca, más cobertura de TV para algunos equipos). Se mide la precisión por librea y por
cobertura antes de confiar en un detector.
