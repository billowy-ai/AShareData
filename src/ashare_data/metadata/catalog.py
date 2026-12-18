"""DuckDB-backed catalog for source definitions, dataset versions and lineage."""
from __future__ import annotations

import json
from pathlib import Path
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

    def health_inventory(self) -> dict[str, list[dict[str, Any]]]:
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
        return {
            "sources": [dict(zip(source_columns, row)) for row in sources],
            "datasets": [dict(zip(dataset_columns, row)) for row in datasets],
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
