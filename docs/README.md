# F1_var documentation

The documentation has two layers. The first explains the project to anyone; the second is for
those who want to see how it's built.

## Layer 1 · For everyone

- [Overview](overview.md): what it is, who decides on a penalty and how it works.
- [Transparency and fairness principles](transparency.md): blind review, precedents, logging
  dismissals, an immutable record and normalized metrics.

## Layer 2 · Technical

- [Data and detectors](detectors.md): OpenF1, marshal sectors, how each detector works, what a
  candidate stores, and the validation with real races.
- [Architecture](architecture.md): current state of the infrastructure, security, the
  hash-chained audit log, costs and roadmap.

## Status of each piece

In the technical documents, each component states where it stands:

- **Applied:** it exists in AWS.
- **In main, not applied yet:** the code is in the repo's `main` branch but hasn't been deployed.
- **Future:** it doesn't exist yet.

## Diagrams

The architecture diagrams are in `docs/img/*.svg`, in AWS style with a light and a dark palette.
They are generated with `python docs/img/build_diagrams.py`: to change one, edit the script and
run it again instead of editing the SVG by hand.
