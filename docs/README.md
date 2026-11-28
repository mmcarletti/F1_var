# Documentación de F1_var

La documentación está en dos capas. La primera explica el proyecto a cualquiera; la segunda es
para quien quiera ver cómo está hecho.

## Capa 1 · Para cualquiera

- [Visión general](overview.md): qué es, quién decide si hay penalidad y cómo funciona.
- [Principios de transparencia y equidad](transparency.md): revisión ciega, precedentes,
  registro de descartes, registro inmutable y métricas normalizadas.

## Capa 2 · Técnica

- [Datos y detectores](detectors.md): OpenF1, sectores de comisarios, cómo funciona cada
  detector y qué guarda un candidato.
- [Arquitectura](architecture.md): estado actual de la infraestructura, seguridad, registro de
  auditoría encadenado, costos y hoja de ruta.

## Estado de cada pieza

En los documentos técnicos, cada componente indica en qué estado está:

- **Aplicado:** existe en AWS.
- **En PR #1:** en el repo (`feat/scaffold-mvp`), sin aplicar.
- **Solo código:** en la rama `feat/audit-lambda`, sin aplicar.
- **Futuro:** no existe todavía.

## Diagramas

Los diagramas de arquitectura están en `docs/img/*.svg`, en estilo AWS y con paleta clara y
oscura. Se generan con `python docs/img/build_diagrams.py`: para cambiar uno, se edita el script
y se vuelve a correr, en vez de tocar el SVG a mano. El flujo de la fase 1 sigue en Mermaid dentro
de `architecture.md`.
