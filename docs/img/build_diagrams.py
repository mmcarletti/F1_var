"""Genera los diagramas de arquitectura (estilo AWS) como SVG.

Uso:
    python docs/img/build_diagrams.py              # escribe docs/img/*.svg (autocontenidos)
    python docs/img/build_diagrams.py --page FILE  # reemplaza los <svg class="dg"> de una página

Los archivos llevan su propio <style> con paleta clara y oscura (prefers-color-scheme) y fondo,
porque GitHub los muestra como imagen y no les aplica el CSS de la página.
"""

import argparse
import re
from html import escape
from pathlib import Path

# Colores de categoría de AWS (fondo del ícono, glifo blanco).
STORAGE, DATABASE, COMPUTE = "#7AA116", "#C925D1", "#ED7100"
ANALYTICS, SECURITY, INTEGRATION, ML = "#8C4FFF", "#DD344C", "#E7157B", "#01A88D"
COST, GENERIC = "#7AA116", "#5A6B7D"


def t(x, y, text, cls="", anchor="middle"):
    c = f' class="{cls}"' if cls else ""
    return f'<text x="{x}" y="{y}" text-anchor="{anchor}"{c}>{escape(text)}</text>'


def tile(cx, y, color, glyph, label, sub=None, sub_cls="sub", pending=False, gsize=13):
    out = [f'<rect x="{cx - 22}" y="{y}" width="44" height="44" rx="7" fill="{color}"/>']
    if pending:
        out.append(
            f'<rect x="{cx - 27}" y="{y - 5}" width="54" height="54" rx="10" class="pending"/>'
        )
    out.append(
        f'<text x="{cx}" y="{y + 22 + gsize * 0.36:.0f}" text-anchor="middle" class="glyph" '
        f'font-size="{gsize}">{escape(glyph)}</text>'
    )
    out.append(t(cx, y + 62, label, "name"))
    if sub:
        out.append(t(cx, y + 77, sub, sub_cls))
    return "\n".join(out)


def group(
    x, y, w, h, label, status=None, status_cls=None, cls="grp", label_cls="glabel", lx=None, ly=None
):
    lx = x + 12 if lx is None else lx
    ly = y + 19 if ly is None else ly
    st = f'<tspan class="{status_cls}"> · {escape(status)}</tspan>' if status else ""
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" class="{cls}"/>'
        f'<text x="{lx}" y="{ly}" class="{label_cls}">{escape(label)}{st}</text>'
    )


def edge(points, label=None, lx=None, ly=None, dashed=False, both=False, anchor="middle"):
    pts = " ".join(f"{x},{y}" for x, y in points)
    cls = "edge opt" if dashed else "edge"
    start = ' marker-start="url(#{m}s)"' if both else ""
    out = f'<polyline points="{pts}" class="{cls}" marker-end="url(#{{m}})"{start}/>'
    if label:
        out += t(lx, ly, label, "elabel halo", anchor)
    return out


def curve(d, label=None, lx=None, ly=None):
    out = f'<path d="{d}" class="edge" marker-end="url(#{{m}})"/>'
    if label:
        out += t(lx, ly, label, "elabel halo")
    return out


STANDALONE_CSS = """
svg{color:#16202b;--ink-soft:#4a5868;--surface:#ffffff;--ground:#f3f5f7;--region:#2a6db0;
--signal:#0f7a55;--flag:#f2c200;--flag-ink:#6b5200;--warn:#b4540b;--future:#5b5fa8;
font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}
@media (prefers-color-scheme:dark){svg{color:#e6ebf0;--ink-soft:#a3afbc;--surface:#0d1117;
--ground:#161b22;--region:#6aa8e8;--signal:#4cc79a;--flag-ink:#f2c200;--warn:#f0a05a;
--future:#a3a7f0}}
.bg{fill:var(--surface)}
text{fill:currentColor;font-size:12px}
.name{font-weight:600}
.sub{fill:var(--ink-soft);font-size:11px}
.glyph{fill:#fff;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-weight:600}
.elabel{font-size:11px;fill:var(--ink-soft)}
.halo{paint-order:stroke;stroke:var(--surface);stroke-width:5px;stroke-linejoin:round}
.edge{fill:none;stroke:currentColor;stroke-width:1.4}
.edge.opt{stroke-dasharray:5 4}
.grp{fill:none;stroke:currentColor;stroke-opacity:.4}
.glabel{font-size:11px;font-weight:600;fill:var(--ink-soft);letter-spacing:.02em}
.cloud{fill:none;stroke:currentColor;stroke-width:1.6}
.cloud-label{font-size:13px;font-weight:700}
.region{fill:none;stroke:var(--region);stroke-width:1.4;stroke-dasharray:6 4}
.region-label{font-size:12px;font-weight:600;fill:var(--region)}
.pending{fill:none;stroke:var(--warn);stroke-width:2;stroke-dasharray:4 3}
.st-ok{fill:var(--signal)}.st-pr{fill:var(--flag-ink)}.st-code{fill:var(--warn)}
.st-fut{fill:var(--future)}
.lane{fill:var(--ground);stroke:currentColor;stroke-opacity:.4}
.lane.human{stroke:var(--flag);stroke-width:3;stroke-opacity:1}
.lifeline{stroke:currentColor;stroke-opacity:.3;stroke-dasharray:3 4}
.note{fill:var(--ground);stroke:var(--flag);stroke-width:1.5}
"""


def svg(name, w, h, aria, body, standalone=False):
    m = f"arr-{name}"
    defs = (
        f'<defs><marker id="{m}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
        f'markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="currentColor"/>'
        f'</marker><marker id="{m}s" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7" '
        f'markerHeight="7" orient="auto"><path d="M10,0 L0,5 L10,10 z" fill="currentColor"/>'
        f"</marker></defs>"
    )
    inner = body.replace("{m}", m)
    if standalone:
        head = (
            f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
            f'aria-label="{escape(aria)}" xmlns="http://www.w3.org/2000/svg">'
            f"<title>{escape(aria)}</title><style>{STANDALONE_CSS}</style>"
            f'<rect class="bg" width="{w}" height="{h}" rx="8"/>'
        )
        return head + defs + inner + "</svg>\n"
    return (
        f'<svg class="dg" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(aria)}" '
        f'xmlns="http://www.w3.org/2000/svg">{defs}{inner}</svg>'
    )


# ---------- 1. Quién decide (carriles) ----------
def who_decides(standalone=False):
    lanes = [
        (120, "Detectores", "código", "lane"),
        (350, "Tabla de casos", "DynamoDB", "lane"),
        (580, "Comisario", "humano", "lane human"),
        (810, "Registro inmutable", "S3 Object Lock", "lane"),
    ]
    b = []
    for x, name, sub, cls in lanes:
        b.append(f'<rect x="{x - 95}" y="14" width="190" height="50" rx="6" class="{cls}"/>')
        b.append(t(x, 36, name, "name"))
        b.append(t(x, 53, sub, "sub"))
        b.append(f'<line x1="{x}" y1="64" x2="{x}" y2="408" class="lifeline"/>')
    D, C, R, A = 120, 350, 580, 810
    b.append(edge([(D, 104), (C - 4, 104)], "1 · propone candidato con evidencia", (D + C) / 2, 96))
    b.append(edge([(C, 150), (A - 4, 150)], "2 · queda registrado", 465, 142, dashed=True))
    b.append(
        edge([(R, 196), (C + 4, 196)], "3 · revisa a ciegas (Auto A / Auto B)", (C + R) / 2, 188)
    )
    b.append(edge([(R, 242), (C + 4, 242)], "4 · decide y justifica", (C + R) / 2, 234))
    b.append(edge([(C, 288), (A - 4, 288)], "5 · autor, decisión y hora", 465, 280, dashed=True))
    b.append(f'<rect x="{C - 40}" y="308" width="{R - C + 80}" height="34" rx="4" class="note"/>')
    b.append(t((C + R) / 2, 330, "recién ahora se revela la identidad del piloto", "name"))
    b.append(
        edge(
            [(C, 380), (A - 4, 380)],
            "6 · cualquier cambio posterior también",
            465,
            372,
            dashed=True,
        )
    )
    return svg(
        "who",
        930,
        420,
        "Los detectores proponen un candidato; el comisario lo revisa a ciegas, decide y "
        "justifica; cada paso queda en el registro inmutable.",
        "\n".join(b),
        standalone,
    )


# ---------- 2. Estado actual ----------
def current_state(standalone=False):
    b = [
        group(20, 92, 160, 240, "Fuentes externas"),
        tile(100, 140, GENERIC, "API", "OpenF1 API", "históricos 2023+", gsize=12),
        tile(100, 245, GENERIC, "API", "MultiViewer API", "sectores", gsize=12),
        group(250, 92, 180, 240, "Máquina local"),
        tile(340, 140, GENERIC, ">_", "f1var CLI", "ingest · detect · circuit"),
        tile(340, 254, GENERIC, "PQ", "Parquet", "por sesión"),
        edge([(340, 222), (340, 249)], "escribe / lee", 348, 240, anchor="start"),
        edge([(122, 162), (313, 162)], "descarga", 215, 154),
        edge([(122, 262), (313, 178)], "sectores", 200, 214),
        group(20, 440, 410, 150, "GitHub"),
        tile(225, 470, GENERIC, "GH", "GitHub Actions", "ci · terraform", gsize=12),
        # AWS
        group(460, 20, 620, 592, "AWS Cloud", cls="cloud", label_cls="cloud-label", ly=42),
        group(480, 54, 580, 546, "Region us-east-1", cls="region", label_cls="region-label", ly=73),
        group(500, 86, 540, 276, "infra/envs/dev", "en PR #1, sin aplicar", "st-pr"),
        tile(570, 140, STORAGE, "S3", "S3", "data lake"),
        tile(720, 140, ANALYTICS, "SQL", "Athena", "corte 10 GB/query", gsize=12),
        tile(870, 140, ANALYTICS, "Glue", "Glue", "Data Catalog", gsize=11),
        edge([(698, 162), (597, 162)], "consulta", 647, 154),
        edge([(742, 162), (843, 162)], "esquema", 793, 154),
        tile(570, 264, DATABASE, "DDB", "DynamoDB", "casos · on-demand", gsize=12),
        tile(
            770,
            264,
            COMPUTE,
            "λ",
            "Lambda auditora",
            "solo código",
            "sub st-code",
            pending=True,
            gsize=20,
        ),
        tile(970, 264, STORAGE, "S3", "S3 auditoría", "Object Lock"),
        edge([(592, 286), (741, 286)], "stream", 667, 278),
        edge([(799, 286), (943, 286)], "escribe registros", 871, 278),
        group(500, 402, 540, 180, "infra/bootstrap", "aplicado", "st-ok"),
        tile(570, 470, SECURITY, "OIDC", "IAM OIDC", "GitHub", gsize=11),
        tile(670, 470, SECURITY, "IAM", "rol plan", "solo lectura", gsize=12),
        tile(770, 470, SECURITY, "IAM", "rol apply", "con boundary", gsize=12),
        tile(870, 470, STORAGE, "S3", "tfstate", "versionado"),
        tile(970, 470, COST, "$", "Budgets", "USD 50/mes", gsize=18),
        edge([(592, 492), (643, 492)], "asume", 618, 484),
        curve("M570,468 C570,440 760,440 760,466", "asume", 665, 444),
        edge([(792, 492), (843, 492)], "state", 818, 484),
        edge([(782, 466), (782, 365)], "terraform apply al mergear", 790, 386, anchor="start"),
        # entre grupos
        edge([(362, 162), (543, 162)], "sube Parquet (opcional)", 452, 154, dashed=True),
        edge([(247, 492), (543, 492)], "token OIDC, sin claves", 388, 484),
    ]
    return svg(
        "now",
        1100,
        620,
        "Estado actual: el cómputo corre en la máquina local; en AWS solo está aplicado el "
        "bootstrap; el entorno dev está en el PR sin aplicar y la Lambda auditora es solo código.",
        "\n".join(b),
        standalone,
    )


# ---------- 3. Cadena de auditoría ----------
def audit_chain(standalone=False):
    b = [
        group(20, 20, 760, 262, "AWS Cloud", cls="cloud", label_cls="cloud-label", ly=42),
        group(40, 52, 720, 222, "Region us-east-1", cls="region", label_cls="region-label", ly=71),
        tile(120, 130, DATABASE, "DDB", "DynamoDB", "tabla de casos", gsize=12),
        tile(330, 130, COMPUTE, "λ", "Lambda", "audit-writer", gsize=20),
        group(470, 84, 270, 178, "S3 auditoría · Object Lock", ly=252),
        tile(540, 130, STORAGE, "HEAD", "chain/HEAD", "último hash", gsize=10),
        tile(670, 130, STORAGE, "{ }", "chain/entries/", "HASH.json"),
        edge([(142, 152), (303, 152)], "stream · vieja y nueva", 222, 144),
        edge([(518, 140), (357, 140)], "1 · lee HEAD", 437, 132),
        edge([(352, 162), (513, 162)], "3 · mueve HEAD (If-Match)", 437, 182),
        edge(
            [(330, 128), (330, 106), (670, 106), (670, 125)],
            "2 · escribe cada evento (If-None-Match)",
            500,
            100,
        ),
        tile(880, 130, GENERIC, ">_", "audit-verify", "f1var · local"),
        edge([(858, 152), (697, 152)], "verifica", 818, 172),
    ]
    return svg(
        "audit",
        960,
        300,
        "La Lambda lee el último hash, escribe cada evento como objeto inmutable y mueve el "
        "puntero con escritura condicional; audit-verify recorre la cadena.",
        "\n".join(b),
        standalone,
    )


# ---------- 4. Fase 1: auditoría retroactiva ----------
def phase_one(standalone=False):
    b = [
        tile(70, 70, GENERIC, "PDF", "Decisiones FIA", "documentos por GP", gsize=12),
        tile(70, 190, GENERIC, "API", "OpenF1 API", "temporada completa", gsize=12),
        group(140, 40, 200, 380, "Máquina local o tarea batch"),
        tile(240, 70, GENERIC, ">_", "extracción", "por hacer", "sub st-fut"),
        tile(240, 190, GENERIC, ">_", "f1var ingest", "en PR #1", "sub st-pr"),
        tile(240, 320, GENERIC, ">_", "f1var detect", "en PR #1", "sub st-pr"),
        group(380, 20, 580, 410, "AWS Cloud", cls="cloud", label_cls="cloud-label", ly=42),
        group(400, 52, 540, 366, "Region us-east-1", cls="region", label_cls="region-label", ly=71),
        tile(480, 190, STORAGE, "S3", "S3 data lake", "en PR #1", "sub st-pr"),
        tile(640, 190, ANALYTICS, "SQL", "Athena", "en PR #1", "sub st-pr", gsize=12),
        tile(640, 320, DATABASE, "DDB", "DynamoDB casos", "en PR #1", "sub st-pr", gsize=12),
        tile(
            790,
            320,
            COMPUTE,
            "λ",
            "Lambda auditora",
            "solo código",
            "sub st-code",
            pending=True,
            gsize=20,
        ),
        tile(890, 320, STORAGE, "S3", "S3 auditoría", "en PR #1", "sub st-pr"),
        tile(1030, 190, GENERIC, "%", "métricas", "primer post", gsize=16),
        edge([(92, 92), (213, 92)], "PDF por GP", 152, 84),
        edge([(262, 92), (480, 92), (480, 185)], "decisiones FIA", 372, 84),
        edge([(92, 212), (213, 212)], "temporada", 152, 204),
        edge([(262, 212), (453, 212)], "Parquet por año y sesión", 357, 204),
        edge([(458, 226), (267, 334)], "lee Parquet", 352, 292),
        edge([(262, 342), (613, 342)], "candidatos", 440, 334),
        edge([(618, 328), (504, 238)], "export a S3", 590, 272, anchor="start"),
        edge([(618, 212), (507, 212)], "lee", 562, 204),
        edge([(662, 212), (1003, 212)], "cruce candidatos ↔ FIA", 830, 204),
        edge([(662, 342), (763, 342)], "stream", 712, 334),
        edge([(817, 342), (863, 342)], "registra", 840, 312),
    ]
    return svg(
        "phase1",
        1100,
        440,
        "Fase 1: las decisiones de la FIA y la temporada de OpenF1 entran al data lake; los "
        "candidatos van a DynamoDB y a la auditoría, y Athena cruza candidatos con decisiones.",
        "\n".join(b),
        standalone,
    )


# ---------- 5. Visión fases 2 a 4 ----------
def future(standalone=False):
    b = [
        tile(70, 150, GENERIC, "API", "OpenF1 en vivo", "o replay + video", gsize=12),
        group(
            140,
            20,
            940,
            370,
            "AWS Cloud",
            "fases 2 a 4, futuro",
            "st-fut",
            cls="cloud",
            label_cls="cloud-label",
            ly=42,
        ),
        group(160, 52, 900, 330, "Region us-east-1", cls="region", label_cls="region-label", ly=71),
        tile(240, 150, ANALYTICS, "KDS", "Kinesis", "Data Streams", gsize=12),
        tile(370, 150, ANALYTICS, "Flink", "Managed Flink", "reglas por sector", gsize=11),
        tile(500, 150, INTEGRATION, "EB", "EventBridge", "candidato"),
        tile(630, 150, INTEGRATION, "SF", "Step Functions", "expediente"),
        tile(770, 84, ML, "SM", "SageMaker", "asíncrono · visión"),
        tile(770, 222, ML, "BR", "Bedrock", "resumen · precedentes"),
        tile(900, 150, DATABASE, "DDB", "DynamoDB", "casos", gsize=12),
        tile(1010, 150, COMPUTE, "λ", "Lambda", "auditora", gsize=20),
        tile(900, 296, SECURITY, "ID", "Panel de comisarios", "Cognito · modo ciego", gsize=12),
        tile(1010, 296, STORAGE, "S3", "S3 auditoría", "Object Lock"),
        edge([(92, 172), (213, 172)], "telemetría", 155, 164),
        edge([(262, 172), (343, 172)], "eventos", 303, 164),
        edge([(392, 172), (473, 172)], "candidato", 433, 164),
        edge([(522, 172), (603, 172)], "dispara", 563, 164),
        edge([(652, 162), (745, 112)], "clip", 690, 126),
        edge([(652, 184), (745, 238)], "contexto", 690, 228),
        edge([(792, 110), (875, 160)], "evidencia", 842, 120),
        edge([(792, 240), (875, 186)], "borrador", 842, 236),
        edge([(922, 172), (985, 172)], "stream", 954, 164),
        edge([(900, 232), (900, 291)], "decisión humana", 892, 266, both=True, anchor="end"),
        edge([(1010, 232), (1010, 291)], "registros", 1018, 266, anchor="start"),
    ]
    return svg(
        "future",
        1100,
        400,
        "Visión: la telemetría entra por Kinesis, Flink detecta candidatos, Step Functions arma "
        "el expediente con SageMaker y Bedrock, y el comisario decide desde un panel con Cognito.",
        "\n".join(b),
        standalone,
    )


DIAGRAMS = {
    "who-decides": who_decides,
    "current-state": current_state,
    "audit-chain": audit_chain,
    "phase-1": phase_one,
    "future": future,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--page", type=Path, help='página HTML con <svg class="dg"> a reemplazar')
    args = parser.parse_args()

    if args.page:
        html = args.page.read_text()
        pattern = r'<svg class="dg".*?</svg>|<pre class="mermaid">.*?</pre>'
        blocks = list(re.finditer(pattern, html, re.S))
        assert len(blocks) == len(DIAGRAMS), len(blocks)
        new = [fn() for fn in DIAGRAMS.values()]
        for m, svg_text in zip(reversed(blocks), reversed(new), strict=True):
            html = html[: m.start()] + svg_text + html[m.end() :]
        args.page.write_text(html)
        print(f"{len(new)} diagramas -> {args.page}")
        return

    out_dir = Path(__file__).resolve().parent
    for name, fn in DIAGRAMS.items():
        (out_dir / f"{name}.svg").write_text(fn(standalone=True))
        print(out_dir / f"{name}.svg")


if __name__ == "__main__":
    main()
