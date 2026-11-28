"""Registro de auditoría inmutable: del stream de DynamoDB a S3 con Object Lock.

Cada cambio de la tabla de casos (candidato creado, decisión registrada, edición, borrado) se
guarda como un objeto en `chain/entries/<hash>.json`. Cada registro incluye el hash del
anterior, así que la secuencia forma una cadena: si alguien borra o altera un registro, o
"reescribe" la tabla, la cadena se rompe y `verify` lo detecta.

`chain/HEAD` apunta al último registro. Se actualiza con escritura condicional de S3 (If-Match
/ If-None-Match): si dos invocaciones escriben a la vez, una pierde, relee HEAD y reintenta, de
modo que la cadena nunca se bifurca. Los registros que quedaron escritos por un intento
perdido no forman parte de la cadena; `verify` los informa como huérfanos.

Garantía: al menos una vez. Si la Lambda falla después de mover HEAD, el stream reintenta el
lote y un mismo evento puede quedar dos veces; `verify` lo informa por `event_id`.

Solo depende de la biblioteca estándar y de boto3 (incluido en el runtime de Lambda).
"""

from __future__ import annotations

import hashlib
import json
import os

GENESIS = "0" * 64
HEAD_KEY = "chain/HEAD"
ENTRY_PREFIX = "chain/entries/"
CONFLICT_CODES = {"PreconditionFailed", "ConditionalRequestConflict"}


class AuditChainError(RuntimeError):
    pass


def _canonical(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def entry_hash(entry: dict) -> str:
    """SHA-256 del registro en forma canónica, sin el campo `hash`."""
    return hashlib.sha256(_canonical({k: v for k, v in entry.items() if k != "hash"})).hexdigest()


def entry_key(digest: str) -> str:
    return f"{ENTRY_PREFIX}{digest}.json"


def _error_code(exc: Exception) -> str | None:
    response = getattr(exc, "response", None) or {}
    return response.get("Error", {}).get("Code")


def _read_head(s3, bucket: str) -> tuple[dict | None, str | None]:
    try:
        obj = s3.get_object(Bucket=bucket, Key=HEAD_KEY)
    except Exception as exc:
        if _error_code(exc) in ("NoSuchKey", "404"):
            return None, None
        raise
    return json.loads(obj["Body"].read()), obj["ETag"]


def build_entries(records: list[dict], prev_hash: str, start_seq: int) -> list[dict]:
    """Encadena los registros del stream a partir de `prev_hash`."""
    entries = []
    for i, rec in enumerate(records):
        ddb = rec.get("dynamodb", {})
        entry = {
            "version": 1,
            "seq": start_seq + i,
            "prev_hash": prev_hash,
            "event_id": rec.get("eventID"),
            "event_name": rec.get("eventName"),
            "event_source_arn": rec.get("eventSourceARN"),
            "approximate_creation_time": ddb.get("ApproximateCreationDateTime"),
            "sequence_number": ddb.get("SequenceNumber"),
            "keys": ddb.get("Keys"),
            "old_image": ddb.get("OldImage"),
            "new_image": ddb.get("NewImage"),
            # Solo viene informado en borrados por TTL; el autor de una decisión va en el ítem.
            "user_identity": rec.get("userIdentity"),
        }
        entry["hash"] = entry_hash(entry)
        entries.append(entry)
        prev_hash = entry["hash"]
    return entries


def _put(s3, **kwargs) -> None:
    # Object Lock exige un checksum en cada PUT.
    s3.put_object(ContentType="application/json", ChecksumAlgorithm="SHA256", **kwargs)


def append(s3, bucket: str, records: list[dict], max_attempts: int = 8) -> list[dict]:
    """Agrega los registros al final de la cadena. Devuelve los registros escritos."""
    if not records:
        return []
    for _ in range(max_attempts):
        head, etag = _read_head(s3, bucket)
        prev_hash = head["hash"] if head else GENESIS
        start_seq = head["seq"] + 1 if head else 0
        entries = build_entries(records, prev_hash, start_seq)

        for entry in entries:
            try:
                _put(
                    s3,
                    Bucket=bucket,
                    Key=entry_key(entry["hash"]),
                    Body=_canonical(entry),
                    IfNoneMatch="*",
                )
            except Exception as exc:
                # Mismo hash = mismo contenido, ya escrito por un intento anterior.
                if _error_code(exc) not in CONFLICT_CODES:
                    raise

        last = entries[-1]
        new_head = _canonical({"hash": last["hash"], "seq": last["seq"]})
        condition = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
        try:
            _put(s3, Bucket=bucket, Key=HEAD_KEY, Body=new_head, **condition)
        except Exception as exc:
            if _error_code(exc) in CONFLICT_CODES:
                continue  # otra invocación movió HEAD: releer y volver a encadenar
            raise
        return entries
    raise AuditChainError(f"No se pudo mover HEAD tras {max_attempts} intentos")


def verify(s3, bucket: str) -> dict:
    """Recorre la cadena desde HEAD hasta el primer registro y recalcula cada hash."""
    head, _ = _read_head(s3, bucket)
    report = {"ok": True, "entries": 0, "problems": [], "duplicates": [], "orphans": []}
    if head is None:
        return report

    seen, event_ids = set(), {}
    digest, expected_seq = head["hash"], head["seq"]
    while digest != GENESIS:
        try:
            obj = s3.get_object(Bucket=bucket, Key=entry_key(digest))
        except Exception as exc:
            report["problems"].append(f"falta el registro {digest} ({_error_code(exc)})")
            break
        entry = json.loads(obj["Body"].read())
        if entry_hash(entry) != digest or entry.get("hash") != digest:
            report["problems"].append(f"registro alterado: {digest}")
        if entry.get("seq") != expected_seq:
            report["problems"].append(
                f"secuencia rota en {digest}: {entry.get('seq')} != {expected_seq}"
            )
        if entry.get("event_id") in event_ids:
            report["duplicates"].append(entry["event_id"])
        event_ids[entry.get("event_id")] = digest
        seen.add(digest)
        report["entries"] += 1
        digest, expected_seq = entry.get("prev_hash", GENESIS), expected_seq - 1

    if digest == GENESIS and expected_seq != -1:
        report["problems"].append(f"la cadena termina en seq {expected_seq + 1}, no en 0")

    token = None
    while True:
        page = s3.list_objects_v2(
            Bucket=bucket, Prefix=ENTRY_PREFIX, **({"ContinuationToken": token} if token else {})
        )
        for item in page.get("Contents", []):
            name = item["Key"][len(ENTRY_PREFIX) : -len(".json")]
            if name not in seen:
                report["orphans"].append(name)
        if not page.get("IsTruncated"):
            break
        token = page["NextContinuationToken"]

    report["ok"] = not report["problems"]
    return report


def handler(event, context, s3=None):
    """Punto de entrada de Lambda (event source: stream de la tabla de casos)."""
    if s3 is None:
        import boto3

        s3 = boto3.client("s3")
    entries = append(s3, os.environ["AUDIT_BUCKET"], event.get("Records", []))
    print(json.dumps({"appended": len(entries), "head": entries[-1]["hash"] if entries else None}))
    return {"appended": len(entries)}
