"""Bounded collection execution, immutable raw files and automatic metadata registration."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from collections.abc import Mapping

from ashare_data.metadata import (
    MetadataCatalog, build_manifest, file_record, load_source_registry,
    read_manifest, write_manifest,
)
from .protocol import CollectionRequest, CollectorRegistry

logger = logging.getLogger(__name__)


class CollectionError(RuntimeError):
    """Collection failed after the configured retry budget."""

    def __init__(self, message: str, *, retry_count: int = 0) -> None:
        super().__init__(message)
        self.retry_count = retry_count


@dataclass(frozen=True)
class CollectionResult:
    request: CollectionRequest
    manifest_id: str
    manifest_path: Path
    raw_file: Path
    row_count: int
    reused: bool = False
    retry_count: int = 0


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"raw record contains unsupported JSON value: {type(value).__name__}")


def _date_value(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


class CollectionEngine:
    """Execute bounded collectors and publish raw JSONL plus a content-addressed manifest."""

    def __init__(
        self,
        *,
        registry_path: str | Path,
        raw_root: str | Path,
        manifest_root: str | Path,
        catalog: MetadataCatalog,
        collectors: CollectorRegistry,
        code_version: str,
        schema_registry_version: str = "1.0.0",
        max_retries: int = 2,
    ) -> None:
        if max_retries < 0 or max_retries > 5:
            raise ValueError("max_retries must be between 0 and 5")
        if not code_version.strip():
            raise ValueError("code_version must be non-empty")
        self.sources = load_source_registry(registry_path)
        self.raw_root = Path(raw_root)
        self.manifest_root = Path(manifest_root)
        self.catalog = catalog
        self.collectors = collectors
        self.code_version = code_version
        self.schema_registry_version = schema_registry_version
        self.max_retries = max_retries
        self.catalog.register_source_registry(self.sources)

    def run(self, request: CollectionRequest) -> CollectionResult:
        started_at = datetime.now(timezone.utc)
        try:
            result = self._run(request)
        except Exception as exc:
            finished_at = datetime.now(timezone.utc)
            try:
                self.catalog.record_collection_attempt(
                    source_id=request.source_id, dataset_name=request.dataset_name,
                    run_id=request.run_id, started_at=started_at, finished_at=finished_at,
                    status="failed", retry_count=getattr(exc, "retry_count", 0),
                    error_type=type(exc).__name__, error_message=str(exc),
                )
            except Exception:
                logger.exception("collection_attempt_record_failed")
            raise
        finished_at = datetime.now(timezone.utc)
        try:
            self.catalog.record_collection_attempt(
                source_id=request.source_id, dataset_name=request.dataset_name,
                run_id=request.run_id, started_at=started_at, finished_at=finished_at,
                status="reused" if result.reused else "success",
                row_count=result.row_count, manifest_id=result.manifest_id,
                retry_count=result.retry_count,
            )
        except Exception:
            logger.exception("collection_attempt_record_failed")
        return result

    def _run(self, request: CollectionRequest) -> CollectionResult:
        logger.info(
            "collection_started",
            extra={"source_id": request.source_id, "dataset_name": request.dataset_name, "run_id": request.run_id},
        )
        source = next((item for item in self.sources["sources"] if item["source_id"] == request.source_id), None)
        if source is None:
            raise ValueError(f"Unknown source_id: {request.source_id}")
        if source["status"] == "disabled":
            raise ValueError(f"Source is disabled: {request.source_id}")
        collector = self.collectors.resolve(request.source_id, request.dataset_name)
        raw_dataset = f"raw_{request.dataset_name}"

        # A run_id is the idempotency key. A completed run is returned without re-fetching.
        request_payload = json.loads(json.dumps(
            self._request_payload(request), ensure_ascii=False, sort_keys=True, default=_json_default
        ))
        request_fingerprint = hashlib.sha256(
            json.dumps(request_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        for existing in self.catalog.list_manifests(raw_dataset):
            if existing["run_id"] == request.run_id:
                manifest_path = Path(existing["manifest_path"])
                manifest = read_manifest(manifest_path)
                if manifest.parameters.get("request_fingerprint") != request_fingerprint:
                    raise ValueError("run_id was already used for a different collection request")
                raw_file = self.raw_root / request.source_id / request.dataset_name / request.run_id / "records.jsonl"
                logger.info(
                    "collection_reused",
                    extra={"source_id": request.source_id, "dataset_name": request.dataset_name,
                           "run_id": request.run_id, "row_count": manifest.row_count},
                )
                return CollectionResult(request, manifest.manifest_id, manifest_path, raw_file, manifest.row_count, True, 0)

        run_dir = self.raw_root / request.source_id / request.dataset_name / request.run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        descriptor_path = run_dir / "request.json"
        raw_file = run_dir / "records.jsonl"
        if raw_file.exists() and not descriptor_path.exists():
            raise ValueError("orphan raw file has no request descriptor; refusing to reuse it")
        self._write_request_descriptor(descriptor_path, request_payload)
        if raw_file.exists():
            row_count = sum(1 for line in raw_file.open("r", encoding="utf-8") if line.strip())
            min_date, max_date, retry_count = request.start_date, request.end_date, 0
        else:
            row_count, min_date, max_date, retry_count = self._collect_to_file(collector, request, raw_file)

        file_info = file_record(raw_file, root=self.raw_root)
        manifest = build_manifest(
            dataset_name=raw_dataset,
            dataset_version=request.dataset_version,
            layer="RAW",
            source_id=request.source_id,
            collected_at=datetime.now(timezone.utc),
            run_id=request.run_id,
            schema_registry_version=self.schema_registry_version,
            code_version=self.code_version,
            files=[file_info],
            row_count=row_count,
            min_date=min_date,
            max_date=max_date,
            parameters={
                "requested_dataset": request.dataset_name,
                "start_date": request.start_date.isoformat() if request.start_date else None,
                "end_date": request.end_date.isoformat() if request.end_date else None,
                "security_codes": list(request.security_codes),
                "user_parameters": request_payload["parameters"],
                "request_fingerprint": request_fingerprint,
            },
        )
        manifest_path = write_manifest(manifest, self.manifest_root)
        self.catalog.register_manifest(manifest, manifest_path=manifest_path)
        logger.info(
            "collection_completed",
            extra={"source_id": request.source_id, "dataset_name": request.dataset_name,
                   "run_id": request.run_id, "row_count": row_count, "manifest_id": manifest.manifest_id},
        )
        return CollectionResult(request, manifest.manifest_id, manifest_path, raw_file, row_count, False, retry_count)

    @staticmethod
    def _request_payload(request: CollectionRequest) -> dict[str, Any]:
        payload = {
            "source_id": request.source_id,
            "dataset_name": request.dataset_name,
            "run_id": request.run_id,
            "start_date": request.start_date.isoformat() if request.start_date else None,
            "end_date": request.end_date.isoformat() if request.end_date else None,
            "security_codes": list(request.security_codes),
            "parameters": dict(request.parameters),
            "dataset_version": request.dataset_version,
        }
        # Fail before starting network work if request metadata cannot be serialized.
        json.dumps(payload, ensure_ascii=False, sort_keys=True, default=_json_default)
        return payload

    @staticmethod
    def _write_request_descriptor(path: Path, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=_json_default)
        if path.exists():
            if path.read_text(encoding="utf-8") != encoded:
                raise ValueError("run_id was already reserved for a different collection request")
            return
        fd, temp_name = tempfile.mkstemp(prefix=".request.", suffix=".tmp", dir=path.parent)
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temp_path, path)
            except FileExistsError:
                if path.read_text(encoding="utf-8") != encoded:
                    raise ValueError("run_id was concurrently reserved for a different request")
        finally:
            temp_path.unlink(missing_ok=True)

    def _collect_to_file(self, collector, request: CollectionRequest, target: Path):
        min_date, max_date = request.start_date, request.end_date
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            fd, temp_name = tempfile.mkstemp(prefix=".records.", suffix=".tmp", dir=target.parent)
            temp_path = Path(temp_name)
            count = 0
            observed_dates: list[date] = []
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                    for record in collector.collect(request):
                        if not isinstance(record, Mapping):
                            raise TypeError("collector records must be mappings")
                        encoded = json.dumps(dict(record), ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=_json_default)
                        stream.write(encoded + "\n")
                        count += 1
                        scope_code = record.get("index_code") if request.dataset_name == "index_constituent_snapshots" else record.get("security_code")
                        if request.security_codes and scope_code is not None and scope_code not in request.security_codes:
                            raise ValueError(f"collector returned out-of-scope code: {scope_code}")
                        value = _date_value(record.get("trade_date") or record.get("effective_date") or record.get("snapshot_date"))
                        if value is not None:
                            if request.start_date and value < request.start_date:
                                raise ValueError(f"collector returned date before requested range: {value}")
                            if request.end_date and value > request.end_date:
                                raise ValueError(f"collector returned date after requested range: {value}")
                            observed_dates.append(value)
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    os.link(temp_path, target)
                except FileExistsError:
                    existing_hash = hashlib.sha256(target.read_bytes()).hexdigest()
                    new_hash = hashlib.sha256(temp_path.read_bytes()).hexdigest()
                    if existing_hash != new_hash:
                        raise FileExistsError(f"run_id already has different raw content: {request.run_id}")
                temp_path.unlink(missing_ok=True)
                if observed_dates:
                    min_date, max_date = min(observed_dates), max(observed_dates)
                return count, min_date, max_date, attempt
            except (TypeError, ValueError, FileExistsError):
                raise
            except (ConnectionError, TimeoutError, OSError) as exc:
                last_error = exc
                logger.warning(
                    "collection_retry",
                    extra={"source_id": request.source_id, "dataset_name": request.dataset_name,
                           "run_id": request.run_id, "attempt": attempt + 1,
                           "max_attempts": self.max_retries + 1, "error": str(exc)},
                )
                if attempt >= self.max_retries:
                    break
            finally:
                temp_path.unlink(missing_ok=True)
        logger.error(
            "collection_failed",
            extra={"source_id": request.source_id, "dataset_name": request.dataset_name,
                   "run_id": request.run_id, "error": str(last_error)},
        )
        raise CollectionError(f"collection failed after {self.max_retries + 1} attempts: {last_error}",
                               retry_count=self.max_retries) from last_error
