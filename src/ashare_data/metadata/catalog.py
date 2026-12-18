"""DuckDB-backed catalog for source definitions, dataset versions and lineage."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from typing import Any

import duckdb

from .manifest import DatasetManifest


class MetadataCatalog:
    """Persist metadata only; dataset payloads remain in Parquet or raw files."""

    def __init__(self, database_path: str | Path = "metadata/catalog.duckdb") -> None:
        raw_path = str(database_path)
        if raw_path != ":memory:":
            Path(raw_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self.database_path = raw_path
        self._connection = duckdb.connect(raw_path)
        self._closed = False
        self._initialize()

    def _initialize(self) -> None:
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS data_sources (
                source_id VARCHAR PRIMARY KEY, name VARCHAR NOT NULL,
                source_type VARCHAR NOT NULL, status VARCHAR NOT NULL,
                priority INTEGER NOT NULL, domains_json VARCHAR NOT NULL,
                notes VARCHAR NOT NULL,
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT current_timestamp
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS datasets (
                dataset_name VARCHAR PRIMARY KEY, layer VARCHAR NOT NULL,
                latest_manifest_id VARCHAR, latest_version VARCHAR,
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT current_timestamp
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS manifests (
                manifest_id VARCHAR PRIMARY KEY, dataset_name VARCHAR NOT NULL,
                dataset_version VARCHAR NOT NULL, source_id VARCHAR,
                collected_at TIMESTAMP WITH TIME ZONE NOT NULL, run_id VARCHAR NOT NULL,
                schema_registry_version VARCHAR NOT NULL, code_version VARCHAR NOT NULL,
                row_count BIGINT NOT NULL, file_count BIGINT NOT NULL,
                min_date DATE, max_date DATE, quality_status VARCHAR NOT NULL,
                manifest_path VARCHAR, parameters_json VARCHAR NOT NULL,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT current_timestamp
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS manifest_files (
                manifest_id VARCHAR NOT NULL, file_path VARCHAR NOT NULL,
                sha256 VARCHAR NOT NULL, size_bytes BIGINT NOT NULL,
                row_count BIGINT, schema_fingerprint VARCHAR,
                PRIMARY KEY (manifest_id, file_path)
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS manifest_lineage (
                parent_manifest_id VARCHAR NOT NULL, child_manifest_id VARCHAR NOT NULL,
                relation VARCHAR NOT NULL DEFAULT 'input',
                PRIMARY KEY (parent_manifest_id, child_manifest_id, relation)
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS collection_attempts (
                attempt_id VARCHAR PRIMARY KEY, source_id VARCHAR NOT NULL,
                dataset_name VARCHAR NOT NULL, run_id VARCHAR NOT NULL,
                started_at TIMESTAMP WITH TIME ZONE NOT NULL,
                finished_at TIMESTAMP WITH TIME ZONE NOT NULL,
                duration_ms BIGINT NOT NULL, status VARCHAR NOT NULL,
                retry_count INTEGER NOT NULL DEFAULT 0,
                row_count BIGINT, manifest_id VARCHAR,
                error_type VARCHAR, error_message VARCHAR
            )
        """)
        self._connection.execute("ALTER TABLE collection_attempts ADD COLUMN IF NOT EXISTS retry_count INTEGER DEFAULT 0")
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS real_data_validation_evidence (
                evidence_id VARCHAR PRIMARY KEY, test_id VARCHAR NOT NULL,
                tested_at TIMESTAMP WITH TIME ZONE NOT NULL,
                provider VARCHAR NOT NULL, api VARCHAR NOT NULL,
                provider_version VARCHAR, branch VARCHAR NOT NULL, commit_sha VARCHAR NOT NULL,
                scope_json VARCHAR NOT NULL, levels_json VARCHAR NOT NULL,
                evidence_json VARCHAR NOT NULL, issues_json VARCHAR NOT NULL,
                notes VARCHAR NOT NULL, created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT current_timestamp
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS health_coverage_targets (
                target_id VARCHAR PRIMARY KEY, dataset_name VARCHAR NOT NULL,
                scope_key VARCHAR NOT NULL, expected_count BIGINT NOT NULL,
                start_date DATE, end_date DATE, description VARCHAR NOT NULL,
                denominator_evidence_json VARCHAR NOT NULL DEFAULT '{}',
                UNIQUE(dataset_name, scope_key)
            )
        """)
        self._connection.execute("ALTER TABLE health_coverage_targets ADD COLUMN IF NOT EXISTS denominator_evidence_json VARCHAR DEFAULT '{}'")
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS health_coverage_observations (
                observation_id VARCHAR PRIMARY KEY, target_id VARCHAR NOT NULL,
                observed_count BIGINT NOT NULL, measured_at TIMESTAMP WITH TIME ZONE NOT NULL,
                evidence_json VARCHAR NOT NULL
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS health_comparison_results (
                comparison_id VARCHAR PRIMARY KEY, dataset_name VARCHAR NOT NULL,
                comparison_type VARCHAR NOT NULL, left_source VARCHAR NOT NULL,
                right_source VARCHAR NOT NULL, sample_count BIGINT NOT NULL,
                mismatch_count BIGINT NOT NULL, measured_at TIMESTAMP WITH TIME ZONE NOT NULL,
                evidence_json VARCHAR NOT NULL
            )
        """)
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS health_pit_findings (
                finding_id VARCHAR PRIMARY KEY, dataset_name VARCHAR NOT NULL,
                finding_type VARCHAR NOT NULL, severity VARCHAR NOT NULL,
                finding_count BIGINT NOT NULL, checked_at TIMESTAMP WITH TIME ZONE NOT NULL,
                evidence_json VARCHAR NOT NULL
            )
        """)

    def register_source(self, source: dict[str, Any]) -> None:
        self._ensure_open()
        self._connection.execute("""
            INSERT INTO data_sources
                (source_id, name, source_type, status, priority, domains_json, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (source_id) DO UPDATE SET
                name=excluded.name, source_type=excluded.source_type,
                status=excluded.status, priority=excluded.priority,
                domains_json=excluded.domains_json, notes=excluded.notes,
                updated_at=now()
        """, [
            source["source_id"], source["name"], source["source_type"], source["status"],
            source["priority"], json.dumps(source["domains"], ensure_ascii=False),
            source.get("notes", ""),
        ])

    def register_source_registry(self, registry: dict[str, Any]) -> int:
        self._ensure_open()
        sources = registry.get("sources")
        if not isinstance(sources, list):
            raise ValueError("registry must contain a sources list")
        for source in sources:
            self.register_source(source)
        return len(sources)

    def register_manifest(self, manifest: DatasetManifest, *, manifest_path: str | Path | None = None) -> None:
        self._ensure_open()
        if manifest.source_id is not None:
            exists = self._connection.execute(
                "SELECT count(*) FROM data_sources WHERE source_id = ?", [manifest.source_id]
            ).fetchone()[0]
            if not exists:
                raise ValueError(f"Unknown source_id: {manifest.source_id}")
        for parent_id in manifest.parent_manifest_ids:
            exists = self._connection.execute(
                "SELECT count(*) FROM manifests WHERE manifest_id = ?", [parent_id]
            ).fetchone()[0]
            if not exists:
                raise ValueError(f"Unknown parent manifest_id: {parent_id}")
            if parent_id == manifest.manifest_id:
                raise ValueError("manifest cannot be its own parent")

        connection = self._connection
        connection.execute("BEGIN TRANSACTION")
        try:
            connection.execute("""
                INSERT INTO datasets (dataset_name, layer, latest_manifest_id, latest_version)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (dataset_name) DO UPDATE SET
                    layer=excluded.layer, latest_manifest_id=excluded.latest_manifest_id,
                    latest_version=excluded.latest_version, updated_at=now()
            """, [manifest.dataset_name, manifest.layer, manifest.manifest_id, manifest.dataset_version])
            connection.execute("""
                INSERT INTO manifests (
                    manifest_id, dataset_name, dataset_version, source_id, collected_at,
                    run_id, schema_registry_version, code_version, row_count, file_count,
                    min_date, max_date, quality_status, manifest_path, parameters_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (manifest_id) DO NOTHING
            """, [
                manifest.manifest_id, manifest.dataset_name, manifest.dataset_version,
                manifest.source_id, manifest.collected_at, manifest.run_id,
                manifest.schema_registry_version, manifest.code_version, manifest.row_count,
                len(manifest.files), manifest.min_date, manifest.max_date,
                manifest.quality_status, str(manifest_path) if manifest_path else None,
                json.dumps(manifest.parameters or {}, ensure_ascii=False, sort_keys=True),
            ])
            for item in manifest.files:
                connection.execute("""
                    INSERT INTO manifest_files
                        (manifest_id, file_path, sha256, size_bytes, row_count, schema_fingerprint)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT (manifest_id, file_path) DO NOTHING
                """, [manifest.manifest_id, item.path, item.sha256, item.size_bytes,
                      item.row_count, item.schema_fingerprint])
            for parent_id in manifest.parent_manifest_ids:
                connection.execute("""
                    INSERT INTO manifest_lineage (parent_manifest_id, child_manifest_id)
                    VALUES (?, ?) ON CONFLICT DO NOTHING
                """, [parent_id, manifest.manifest_id])
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise

    def list_manifests(self, dataset_name: str) -> list[dict[str, Any]]:
        self._ensure_open()
        rows = self._connection.execute("""
            SELECT manifest_id, dataset_name, dataset_version, source_id, collected_at,
                   run_id, schema_registry_version, code_version, row_count, file_count,
                   min_date, max_date, quality_status, manifest_path, created_at
            FROM manifests WHERE dataset_name = ?
            ORDER BY created_at DESC, manifest_id DESC
        """, [dataset_name]).fetchall()
        columns = [item[0] for item in self._connection.description]
        return [dict(zip(columns, row)) for row in rows]

    def list_files(self, manifest_id: str) -> list[dict[str, Any]]:
        self._ensure_open()
        rows = self._connection.execute("""
            SELECT file_path, sha256, size_bytes, row_count, schema_fingerprint
            FROM manifest_files WHERE manifest_id = ? ORDER BY file_path
        """, [manifest_id]).fetchall()
        columns = [item[0] for item in self._connection.description]
        return [dict(zip(columns, row)) for row in rows]

    def lineage(self, manifest_id: str) -> list[str]:
        self._ensure_open()
        rows = self._connection.execute(
            "SELECT parent_manifest_id FROM manifest_lineage WHERE child_manifest_id = ? ORDER BY parent_manifest_id",
            [manifest_id],
        ).fetchall()
        return [row[0] for row in rows]

    def record_collection_attempt(
        self, *, source_id: str, dataset_name: str, run_id: str,
        started_at: datetime, finished_at: datetime, status: str,
        row_count: int | None = None, manifest_id: str | None = None,
        retry_count: int = 0,
        error_type: str | None = None, error_message: str | None = None,
    ) -> str:
        """Persist one execution attempt; reused idempotent runs are excluded from reliability rates."""
        self._ensure_open()
        if status not in {"success", "failed", "reused"}:
            raise ValueError("status must be success, failed or reused")
        for value, name in ((started_at, "started_at"), (finished_at, "finished_at")):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
        started = started_at.astimezone(timezone.utc)
        finished = finished_at.astimezone(timezone.utc)
        if finished < started:
            raise ValueError("finished_at cannot be earlier than started_at")
        if row_count is not None and (isinstance(row_count, bool) or row_count < 0):
            raise ValueError("row_count must be a non-negative integer")
        if isinstance(retry_count, bool) or not isinstance(retry_count, int) or retry_count < 0:
            raise ValueError("retry_count must be a non-negative integer")
        attempt_id = str(uuid4())
        duration_ms = int((finished - started).total_seconds() * 1000)
        self._connection.execute("""
            INSERT INTO collection_attempts (
                attempt_id, source_id, dataset_name, run_id, started_at, finished_at,
                duration_ms, status, retry_count, row_count, manifest_id, error_type, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [attempt_id, source_id, dataset_name, run_id, started, finished,
              duration_ms, status, retry_count, row_count, manifest_id, error_type,
              error_message[:1000] if error_message else None])
        return attempt_id

    def source_run_health(self, *, window_days: int = 30) -> list[dict[str, Any]]:
        """Return measured source attempts in a rolling window; reused runs are not reliability samples."""
        self._ensure_open()
        if window_days <= 0:
            raise ValueError("window_days must be positive")
        rows = self._connection.execute("""
            SELECT source_id,
                   count(*) FILTER (WHERE status IN ('success', 'failed')) AS measured_attempt_count,
                   count(*) FILTER (WHERE status = 'success') AS success_count,
                   count(*) FILTER (WHERE status = 'failed') AS failure_count,
                   count(*) FILTER (WHERE status = 'reused') AS reused_count,
                   coalesce(sum(retry_count) FILTER (WHERE status IN ('success', 'failed')), 0) AS retry_count,
                   max(finished_at) FILTER (WHERE status = 'success') AS last_success_at,
                   max(finished_at) FILTER (WHERE status = 'failed') AS last_failure_at
            FROM collection_attempts
            WHERE started_at >= current_timestamp - (? * INTERVAL '1 day')
            GROUP BY source_id ORDER BY source_id
        """, [window_days]).fetchall()
        columns = [item[0] for item in self._connection.description]
        return [dict(zip(columns, row)) for row in rows]

    def dataset_run_health(self, *, window_days: int = 30) -> list[dict[str, Any]]:
        """Return bounded per-dataset collection history aggregates."""
        self._ensure_open()
        if window_days <= 0:
            raise ValueError("window_days must be positive")
        rows = self._connection.execute("""
            SELECT dataset_name,
                   count(*) FILTER (WHERE status IN ('success', 'failed')) AS measured_attempt_count,
                   count(*) FILTER (WHERE status = 'success') AS success_count,
                   count(*) FILTER (WHERE status = 'failed') AS failure_count,
                   count(*) FILTER (WHERE status = 'reused') AS reused_count,
                   coalesce(sum(retry_count), 0) AS retry_count,
                   coalesce(sum(duration_ms), 0) AS duration_ms,
                   max(finished_at) AS last_attempt_at,
                   max(finished_at) FILTER (WHERE status = 'success') AS last_success_at,
                   max(finished_at) FILTER (WHERE status = 'failed') AS last_failure_at
            FROM collection_attempts
            WHERE started_at >= current_timestamp - (? * INTERVAL '1 day')
            GROUP BY dataset_name ORDER BY dataset_name
        """, [window_days]).fetchall()
        columns = [item[0] for item in self._connection.description]
        return [dict(zip(columns, row)) for row in rows]

    def collection_attempt_evidence(
        self, *, window_days: int = 30, limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Return bounded, credential-safe per-run evidence with manifest date boundaries."""
        self._ensure_open()
        if window_days <= 0 or limit <= 0 or limit > 5000:
            raise ValueError("window_days must be positive and limit must be between 1 and 5000")
        rows = self._connection.execute("""
            SELECT a.attempt_id, a.source_id, a.dataset_name, a.run_id,
                   a.started_at, a.finished_at, a.duration_ms, a.status,
                   a.retry_count, a.row_count, a.manifest_id,
                   m.min_date AS data_min_date, m.max_date AS data_max_date
            FROM collection_attempts a
            LEFT JOIN manifests m ON m.manifest_id = a.manifest_id
            WHERE a.started_at >= current_timestamp - (? * INTERVAL '1 day')
            ORDER BY a.finished_at DESC, a.attempt_id
            LIMIT ?
        """, [window_days, limit]).fetchall()
        columns = [item[0] for item in self._connection.description]
        return [dict(zip(columns, row)) for row in rows]

    def record_real_data_validation_evidence(
        self, *, test_id: str, tested_at: datetime, provider: str, api: str,
        branch: str, commit_sha: str, scope: dict[str, Any], levels: dict[str, str],
        evidence: dict[str, Any], provider_version: str | None = None,
        issues: list[str] | None = None, notes: str = "",
    ) -> str:
        """Persist an evidence reference package; it never changes the RT ledger status."""
        self._ensure_open()
        if not test_id.startswith("RT-") or not provider.strip() or not api.strip():
            raise ValueError("test_id, provider and api are required")
        if tested_at.tzinfo is None or tested_at.utcoffset() is None:
            raise ValueError("tested_at must be timezone-aware")
        if not branch.strip() or not commit_sha.strip():
            raise ValueError("branch and commit_sha are required")
        encoded = (
            json.dumps(scope, ensure_ascii=False, sort_keys=True),
            json.dumps(levels, ensure_ascii=False, sort_keys=True),
            json.dumps(evidence, ensure_ascii=False, sort_keys=True),
            json.dumps(issues or [], ensure_ascii=False),
        )
        existing = self._connection.execute("""
            SELECT evidence_id, provider_version, branch, scope_json, levels_json,
                   evidence_json, issues_json, notes
            FROM real_data_validation_evidence
            WHERE test_id=? AND tested_at=? AND provider=? AND api=? AND commit_sha=?
            ORDER BY evidence_id LIMIT 1
        """, [test_id, tested_at, provider, api, commit_sha]).fetchone()
        if existing:
            expected = (provider_version, branch, *encoded, notes)
            if tuple(existing[1:]) != expected:
                raise ValueError("conflicting evidence already exists for this RT/provider/API/commit/time")
            return existing[0]
        evidence_id = str(uuid4())
        self._connection.execute("""
            INSERT INTO real_data_validation_evidence (
                evidence_id, test_id, tested_at, provider, api, provider_version,
                branch, commit_sha, scope_json, levels_json, evidence_json, issues_json, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [evidence_id, test_id, tested_at, provider, api, provider_version,
              branch, commit_sha, *encoded, notes])
        return evidence_id

    def real_data_validation_evidence(self, *, limit: int = 500) -> list[dict[str, Any]]:
        """Return newest evidence references without exposing raw provider payloads."""
        self._ensure_open()
        if limit <= 0 or limit > 5000:
            raise ValueError("limit must be between 1 and 5000")
        rows = self._connection.execute("""
            SELECT evidence_id, test_id, tested_at, provider, api, provider_version,
                   branch, commit_sha, scope_json, levels_json, evidence_json, issues_json, notes
            FROM real_data_validation_evidence
            ORDER BY tested_at DESC, evidence_id LIMIT ?
        """, [limit]).fetchall()
        columns = [item[0] for item in self._connection.description]
        return [dict(zip(columns, row)) for row in rows]

    def register_health_coverage_target(
        self, *, dataset_name: str, scope_key: str, expected_count: int,
        start_date: Any = None, end_date: Any = None, description: str = "",
        denominator_evidence: dict[str, Any] | None = None,
    ) -> str:
        """Register an explicit denominator for coverage; never infer universe size."""
        self._ensure_open()
        if not dataset_name.strip() or not scope_key.strip():
            raise ValueError("dataset_name and scope_key are required")
        if isinstance(expected_count, bool) or not isinstance(expected_count, int) or expected_count <= 0:
            raise ValueError("expected_count must be a positive integer")
        if start_date is not None and end_date is not None and start_date > end_date:
            raise ValueError("start_date cannot be later than end_date")
        existing = self._connection.execute(
            "SELECT target_id FROM health_coverage_targets WHERE dataset_name=? AND scope_key=?",
            [dataset_name, scope_key],
        ).fetchone()
        target_id = existing[0] if existing else str(uuid4())
        self._connection.execute("""
            INSERT INTO health_coverage_targets
                (target_id,dataset_name,scope_key,expected_count,start_date,end_date,description,denominator_evidence_json)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT (dataset_name,scope_key) DO UPDATE SET
                expected_count=excluded.expected_count,start_date=excluded.start_date,
                end_date=excluded.end_date,description=excluded.description,
                denominator_evidence_json=excluded.denominator_evidence_json
        """, [target_id,dataset_name,scope_key,expected_count,start_date,end_date,description,
              json.dumps(denominator_evidence or {}, ensure_ascii=False, sort_keys=True)])
        return target_id

    def record_health_coverage(
        self, *, target_id: str, observed_count: int, measured_at: datetime,
        evidence: dict[str, Any] | None = None,
    ) -> str:
        self._ensure_open()
        if isinstance(observed_count, bool) or not isinstance(observed_count, int) or observed_count < 0:
            raise ValueError("observed_count must be a non-negative integer")
        if measured_at.tzinfo is None or measured_at.utcoffset() is None:
            raise ValueError("measured_at must be timezone-aware")
        exists = self._connection.execute(
            "SELECT count(*) FROM health_coverage_targets WHERE target_id=?", [target_id]
        ).fetchone()[0]
        if not exists:
            raise ValueError(f"unknown coverage target: {target_id}")
        observation_id = str(uuid4())
        self._connection.execute("""
            INSERT INTO health_coverage_observations
            VALUES (?,?,?,?,?)
        """, [observation_id,target_id,observed_count,measured_at,json.dumps(evidence or {},ensure_ascii=False,sort_keys=True)])
        return observation_id

    def record_health_comparison(
        self, *, dataset_name: str, comparison_type: str, left_source: str,
        right_source: str, sample_count: int, mismatch_count: int,
        measured_at: datetime, evidence: dict[str, Any] | None = None,
    ) -> str:
        self._ensure_open()
        if not all(isinstance(x,str) and x.strip() for x in (dataset_name,comparison_type,left_source,right_source)):
            raise ValueError("dataset, comparison type and both sources are required")
        if isinstance(sample_count,bool) or not isinstance(sample_count,int) or sample_count <= 0:
            raise ValueError("sample_count must be positive")
        if isinstance(mismatch_count,bool) or not isinstance(mismatch_count,int) or not 0 <= mismatch_count <= sample_count:
            raise ValueError("mismatch_count must be between zero and sample_count")
        if measured_at.tzinfo is None or measured_at.utcoffset() is None:
            raise ValueError("measured_at must be timezone-aware")
        comparison_id=str(uuid4())
        self._connection.execute("""
            INSERT INTO health_comparison_results VALUES (?,?,?,?,?,?,?,?,?)
        """,[comparison_id,dataset_name,comparison_type,left_source,right_source,sample_count,
             mismatch_count,measured_at,json.dumps(evidence or {},ensure_ascii=False,sort_keys=True)])
        return comparison_id

    def record_health_pit_finding(
        self, *, dataset_name: str, finding_type: str, severity: str,
        finding_count: int, checked_at: datetime, evidence: dict[str, Any] | None = None,
    ) -> str:
        self._ensure_open()
        if severity not in {"info","warning","error","critical"}:
            raise ValueError("invalid PIT finding severity")
        if not dataset_name.strip() or not finding_type.strip():
            raise ValueError("dataset_name and finding_type are required")
        if isinstance(finding_count,bool) or not isinstance(finding_count,int) or finding_count < 0:
            raise ValueError("finding_count must be non-negative")
        if checked_at.tzinfo is None or checked_at.utcoffset() is None:
            raise ValueError("checked_at must be timezone-aware")
        finding_id=str(uuid4())
        self._connection.execute("""
            INSERT INTO health_pit_findings VALUES (?,?,?,?,?,?,?)
        """,[finding_id,dataset_name,finding_type,severity,finding_count,checked_at,
             json.dumps(evidence or {},ensure_ascii=False,sort_keys=True)])
        return finding_id

    def health_evidence_inventory(self) -> dict[str, list[dict[str, Any]]]:
        """Return explicit benchmark and audit evidence without reading dataset payloads."""
        self._ensure_open()
        output={}
        for table, order in (
            ("health_coverage_targets", "dataset_name,scope_key"),
            ("health_coverage_observations", "measured_at"),
            ("health_comparison_results", "measured_at"),
            ("health_pit_findings", "checked_at"),
        ):
            rows=self._connection.execute(f"SELECT * FROM {table} ORDER BY {order}").fetchall()
            columns=[item[0] for item in self._connection.description]
            output[table]=[dict(zip(columns,row)) for row in rows]
        return output

    def health_inventory(self, *, reliability_window_days: int = 30) -> dict[str, list[dict[str, Any]]]:
        """Return bounded metadata-only inventory for health analysis."""
        self._ensure_open()
        sources = self._connection.execute("""
            SELECT source_id, name, source_type, status, domains_json, updated_at
            FROM data_sources ORDER BY source_id
        """).fetchall()
        source_columns = [item[0] for item in self._connection.description]
        datasets = self._connection.execute("""
            SELECT d.dataset_name, d.layer, d.latest_manifest_id, d.latest_version,
                   m.source_id, m.collected_at, m.run_id, m.schema_registry_version,
                   m.code_version, m.row_count, m.file_count, m.min_date, m.max_date,
                   m.quality_status, m.manifest_path,
                   (SELECT count(*) FROM manifest_lineage l
                    WHERE l.child_manifest_id = m.manifest_id) AS parent_count,
                   (SELECT count(*) FROM manifest_files mf
                    WHERE mf.manifest_id = m.manifest_id) AS registered_file_count
            FROM datasets d
            LEFT JOIN manifests m ON m.manifest_id = d.latest_manifest_id
            ORDER BY d.dataset_name
        """).fetchall()
        dataset_columns = [item[0] for item in self._connection.description]
        run_health = {item["source_id"]: item for item in self.source_run_health(window_days=reliability_window_days)}
        source_items = [dict(zip(source_columns, row)) for row in sources]
        for source in source_items:
            source.update(run_health.get(source["source_id"], {
                "measured_attempt_count": 0, "success_count": 0, "failure_count": 0,
                "reused_count": 0, "retry_count": 0, "last_success_at": None, "last_failure_at": None,
            }))
        return {
            "sources": source_items,
            "datasets": [dict(zip(dataset_columns, row)) for row in datasets],
            "dataset_runs": self.dataset_run_health(window_days=reliability_window_days),
            "collection_attempts": self.collection_attempt_evidence(window_days=reliability_window_days),
        }

    def close(self) -> None:
        if not self._closed:
            self._connection.close()
            self._closed = True

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("MetadataCatalog is closed")

    def __enter__(self) -> MetadataCatalog:
        self._ensure_open()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()
