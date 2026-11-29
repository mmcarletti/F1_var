"""CLI: `f1var ingest` baja una sesión de OpenF1; `f1var detect` genera los candidatos."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from f1var import flags, track
from f1var.blind import blind_candidates
from f1var.detectors import overtakes, yellow_flags


def _read(session_dir: Path, name: str) -> pd.DataFrame:
    path = session_dir / f"{name}.parquet"
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def cmd_ingest(args: argparse.Namespace) -> None:
    from f1var.ingest import ingest_session, upload_to_s3

    dest = ingest_session(args.session_key, Path(args.out))
    print(f"Sesión {args.session_key} guardada en {dest}")
    if args.s3:
        upload_to_s3(dest, args.s3)
        print(f"Subida a {args.s3}")


def run_detectors(session_dir: Path) -> pd.DataFrame:
    laps, rc = _read(session_dir, "laps"), _read(session_dir, "race_control")
    sessions = _read(session_dir, "sessions")
    circuit = sessions["circuit_short_name"].iloc[0] if "circuit_short_name" in sessions else None
    session_end = sessions["date_end"].iloc[0] if "date_end" in sessions else None

    windows = flags.yellow_windows(rc, session_end)
    n_sectors = int(rc["sector"].max()) if "sector" in rc and rc["sector"].notna().any() else 20
    ranges, approx = track.sector_ranges(circuit, n_sectors)
    year = sessions["year"].iloc[0] if "year" in sessions else None
    map_year = track.sector_map_year(circuit)
    map_is_current = not approx and (map_year is None or year is None or map_year == int(year))

    tel = track.build_telemetry(
        _read(session_dir, "car_data"), _read(session_dir, "location"), laps
    )
    found = [
        yellow_flags.detect(tel, windows, ranges, approx_zones=approx),
        overtakes.detect(
            _read(session_dir, "position"),
            windows,
            _read(session_dir, "pit"),
            tel,
            ranges,
            trust_sector_map=map_is_current,
        ),
    ]
    found = [f for f in found if not f.empty]
    if not found:
        return pd.DataFrame()
    return pd.concat(found, ignore_index=True).sort_values("date")


def cmd_detect(args: argparse.Namespace) -> None:
    session_dir = Path(args.session_dir)
    cands = run_detectors(session_dir)
    if args.lake:
        # Antes del modo ciego: el lake guarda los números reales.
        from f1var.lake import session_info, to_lake_frame, write_candidates

        session_key, year, circuit = session_info(_read(session_dir, "sessions"))
        frame = to_lake_frame(cands, session_key, circuit)
        print(f"{len(frame)} candidatos -> {write_candidates(frame, args.lake, year, session_key)}")
    if args.blind_salt and not cands.empty:
        cands, mapping = blind_candidates(cands, args.blind_salt)
        sealed = Path(args.out).with_suffix(".mapping.json")
        sealed.write_text(json.dumps({str(k): v for k, v in mapping.items()}, indent=2))
        print(f"Mapeo ciego guardado aparte en {sealed} (no compartir con el panel)")
    out = cands.copy()
    if "evidence" in out:
        out["evidence"] = out["evidence"].map(lambda e: json.dumps(e, default=str))
    out.to_csv(args.out, index=False)
    print(f"{len(cands)} candidatos -> {args.out}")


def cmd_circuit(args: argparse.Namespace) -> None:
    from f1var.circuits import fetch_circuit, write_circuit_yaml

    info = fetch_circuit(args.circuit_key, args.year)
    if int(info.get("year", args.year)) != args.year:
        print(
            f"Aviso: MultiViewer no tiene {args.year} para este circuito y devolvió "
            f"{info['year']}. Revisar que los sectores no hayan cambiado."
        )
    path = write_circuit_yaml(info, args.name or info["circuitName"], Path(args.config_dir))
    print(f"{len(info['marshalSectors'])} sectores de comisarios -> {path}")


def cmd_audit_verify(args: argparse.Namespace) -> None:
    import boto3

    from f1var.audit import verify

    report = verify(boto3.client("s3"), args.bucket)
    print(json.dumps(report, indent=2))
    if not report["ok"]:
        raise SystemExit(1)


def main(argv: list[str] | None = None) -> None:
    from f1var.openf1 import OpenF1Unavailable

    parser = argparse.ArgumentParser(prog="f1var")
    sub = parser.add_subparsers(required=True)

    p_ing = sub.add_parser("ingest", help="Descarga una sesión de OpenF1 a Parquet")
    p_ing.add_argument("--session-key", type=int, required=True)
    p_ing.add_argument("--out", default="data/raw")
    p_ing.add_argument("--s3", help="s3://bucket/prefijo opcional para subir los Parquet")
    p_ing.set_defaults(func=cmd_ingest)

    p_det = sub.add_parser("detect", help="Corre los detectores sobre una sesión descargada")
    p_det.add_argument("--session-dir", required=True)
    p_det.add_argument("--out", default="candidates.csv")
    p_det.add_argument("--blind-salt", help="Activa la revisión ciega con este salt")
    p_det.add_argument(
        "--lake", help="carpeta local o s3://bucket/prefijo: escribe los candidatos en Parquet"
    )
    p_det.set_defaults(func=cmd_detect)

    p_cir = sub.add_parser("circuit", help="Genera el YAML de sectores de comisarios")
    p_cir.add_argument("--circuit-key", type=int, required=True, help="sessions.circuit_key")
    p_cir.add_argument("--year", type=int, required=True)
    p_cir.add_argument("--name", help="sessions.circuit_short_name (nombre del archivo)")
    p_cir.add_argument("--config-dir", default=str(track.CONFIG_DIR))
    p_cir.set_defaults(func=cmd_circuit)

    p_aud = sub.add_parser("audit-verify", help="Verifica la cadena del registro de auditoría")
    p_aud.add_argument("--bucket", required=True, help="bucket de auditoría (output audit_bucket)")
    p_aud.set_defaults(func=cmd_audit_verify)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except OpenF1Unavailable as exc:
        raise SystemExit(f"error: {exc}") from exc


if __name__ == "__main__":
    main()
