import io
import json

import pytest

from f1var import audit


class FakeClientError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeS3:
    """S3 mínimo con escrituras condicionales y objetos que no se pueden pisar (Object Lock)."""

    def __init__(self):
        self.objects: dict[str, tuple[bytes, str]] = {}
        self._etag = 0
        self.before_head_put = None  # hook para simular otra invocación concurrente

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise FakeClientError("NoSuchKey")
        body, etag = self.objects[Key]
        return {"Body": io.BytesIO(body), "ETag": etag}

    def put_object(self, Bucket, Key, Body, IfMatch=None, IfNoneMatch=None, **_):
        if Key == audit.HEAD_KEY and self.before_head_put:
            hook, self.before_head_put = self.before_head_put, None
            hook()
        current = self.objects.get(Key)
        if IfNoneMatch == "*" and current is not None:
            raise FakeClientError("PreconditionFailed")
        if IfMatch is not None and (current is None or current[1] != IfMatch):
            raise FakeClientError("PreconditionFailed")
        self._etag += 1
        self.objects[Key] = (Body, f'"{self._etag}"')

    def list_objects_v2(self, Bucket, Prefix, **_):
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        return {"Contents": [{"Key": k} for k in keys], "IsTruncated": False}

    def tamper(self, key, **changes):
        body, etag = self.objects[key]
        self.objects[key] = (json.dumps({**json.loads(body), **changes}).encode(), etag)


def _record(i, name="INSERT", decision=None):
    image = {"case_id": {"S": f"c{i}"}}
    if decision:
        image["decision"] = {"S": decision}
    return {
        "eventID": f"ev{i}",
        "eventName": name,
        "eventSourceARN": "arn:example:stream",
        "dynamodb": {
            "Keys": {"case_id": {"S": f"c{i}"}},
            "NewImage": image,
            "SequenceNumber": str(100 + i),
            "ApproximateCreationDateTime": 1732800000.0 + i,
        },
    }


def test_first_batch_starts_at_genesis_and_links_entries():
    s3 = FakeS3()
    entries = audit.append(s3, "b", [_record(0), _record(1)])
    assert entries[0]["prev_hash"] == audit.GENESIS
    assert entries[1]["prev_hash"] == entries[0]["hash"]
    assert [e["seq"] for e in entries] == [0, 1]
    report = audit.verify(s3, "b")
    assert report == {"ok": True, "entries": 2, "problems": [], "duplicates": [], "orphans": []}


def test_chain_continues_across_invocations():
    s3 = FakeS3()
    first = audit.append(s3, "b", [_record(0)])
    second = audit.append(s3, "b", [_record(1, "MODIFY", decision="descartado")])
    assert second[0]["prev_hash"] == first[0]["hash"]
    assert second[0]["seq"] == 1
    assert audit.verify(s3, "b")["entries"] == 2


def test_concurrent_writer_forces_retry_without_forking():
    s3 = FakeS3()
    audit.append(s3, "b", [_record(0)])
    # Mientras esta invocación escribe, otra mueve HEAD primero.
    s3.before_head_put = lambda: audit.append(s3, "b", [_record(9)])
    mine = audit.append(s3, "b", [_record(1)])

    report = audit.verify(s3, "b")
    assert report["ok"] and report["entries"] == 3
    assert mine[0]["seq"] == 2  # quedó después del escritor concurrente
    assert len(report["orphans"]) == 1  # el intento perdido quedó escrito pero fuera de la cadena


def test_verify_detects_altered_entry():
    s3 = FakeS3()
    entries = audit.append(s3, "b", [_record(0, decision="sancionado"), _record(1)])
    s3.tamper(audit.entry_key(entries[0]["hash"]), new_image={"decision": {"S": "descartado"}})
    report = audit.verify(s3, "b")
    assert not report["ok"]
    assert any("alterado" in p for p in report["problems"])


def test_verify_detects_missing_entry():
    s3 = FakeS3()
    entries = audit.append(s3, "b", [_record(0), _record(1), _record(2)])
    del s3.objects[audit.entry_key(entries[1]["hash"])]
    report = audit.verify(s3, "b")
    assert not report["ok"]
    assert any("falta" in p for p in report["problems"])


def test_retried_batch_is_reported_as_duplicate():
    s3 = FakeS3()
    audit.append(s3, "b", [_record(0)])
    audit.append(s3, "b", [_record(0)])  # el stream reintentó el mismo lote
    report = audit.verify(s3, "b")
    assert report["ok"]
    assert report["duplicates"] == ["ev0"]


def test_handler_reads_bucket_from_env(monkeypatch):
    monkeypatch.setenv("AUDIT_BUCKET", "b")
    s3 = FakeS3()
    assert audit.handler({"Records": [_record(0)]}, None, s3=s3) == {"appended": 1}
    assert audit.handler({"Records": []}, None, s3=s3) == {"appended": 0}


def test_gives_up_after_max_attempts():
    s3 = FakeS3()
    audit.append(s3, "b", [_record(0)])

    def always_conflict(**_):
        raise FakeClientError("PreconditionFailed")

    original = s3.put_object

    def put(**kw):
        if kw["Key"] == audit.HEAD_KEY:
            always_conflict()
        return original(**kw)

    s3.put_object = put
    with pytest.raises(audit.AuditChainError):
        audit.append(s3, "b", [_record(1)], max_attempts=3)
