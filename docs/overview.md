# Visión general

> **El sistema propone, el humano decide.**

## Qué es

En cada Gran Premio, los comisarios deciden si un piloto merece una sanción: si no frenó lo
suficiente con bandera amarilla, si adelantó cuando no se podía, si se salió de la pista para
ganar tiempo. Esas decisiones se discuten mucho, y es difícil saber si son consistentes entre
carreras, equipos y pilotos.

F1_var mira los datos públicos de cada carrera y marca los momentos que merecen una revisión. No
reemplaza a los comisarios: les ahorra buscar y les deja todo listo para decidir, en un formato
que después se puede auditar.

La primera etapa es una **auditoría retroactiva**: pasar los detectores por temporadas ya
corridas y comparar lo que encuentran con las decisiones que publicó la FIA. Así se ve qué casos
claros nunca se investigaron y qué casos parecidos tuvieron sanciones distintas.

## Quién decide si hay penalidad

**Un comisario. Ningún servicio, modelo ni regla automática decide.**

El software encuentra candidatos, arma la evidencia y registra todo. La decisión tiene siempre un
autor humano con nombre y una justificación escrita. Si en el futuro se suma inteligencia
artificial (para resumir un video o detectar una salida de pista), lo que produzca es evidencia o
un borrador, nunca el veredicto.

```mermaid
sequenceDiagram
    autonumber
    participant D as Detectores (código)
    participant C as Tabla de casos
    participant R as Comisario (humano)
    participant A as Registro inmutable
    D->>C: propone un candidato con evidencia y umbrales
    C-->>A: queda registrado
    R->>C: revisa en modo ciego (Auto A / Auto B)
    R->>C: decide y justifica (sanciona o descarta)
    C-->>A: queda registrado quién, qué y cuándo
    Note over R,C: recién ahora se revela la identidad
    C-->>A: cualquier cambio posterior también queda
```

Cuando exista el flujo de revisión, esta regla se va a hacer cumplir con permisos: el código que
detecta no puede escribir los campos de la decisión. El detalle está en
[Arquitectura](architecture.md#1-quién-decide-si-hay-penalidad).

## Cómo funciona

1. **Detectar.** Reglas sobre la telemetría y las banderas marcan momentos sospechosos, por
   ejemplo un auto que pasó una doble amarilla casi a la misma velocidad que en una vuelta
   normal.
2. **Armar la evidencia.** Velocidad, acelerador, freno, la ventana de la bandera y las vueltas
   limpias del mismo piloto para comparar. Más adelante, el clip de video y los casos similares
   anteriores.
3. **Revisar a ciegas.** El comisario ve "Auto A" y "Auto B", sin número ni equipo. La identidad
   aparece recién cuando registra la decisión.
4. **Registrar para siempre.** Candidatos, descartes, decisiones y justificaciones se guardan en
   un registro que no se puede borrar ni editar.

## Qué existe hoy

- Detectores de desaceleración con amarilla y de sobrepaso con amarilla (versión 0), probados con
  una sesión sintética. La ingesta contra datos reales todavía no se corrió.
- Modo de revisión ciega.
- La base de la infraestructura en AWS (cuenta, permisos, presupuesto). El data lake, la tabla de
  casos y el registro de auditoría están escritos pero no aplicados.

Los principios que guían todo esto están en [Transparencia y equidad](transparency.md).
