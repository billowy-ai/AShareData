"""Dataset metadata, manifests and lineage primitives."""

from .catalog import MetadataCatalog
from .manifest import DatasetManifest, ManifestFile, build_manifest, file_record, read_manifest, write_manifest
from .source_registry import SourceRegistryError, load_source_registry, source_by_id

__all__ = [
    "DatasetManifest", "ManifestFile", "MetadataCatalog", "SourceRegistryError",
    "build_manifest", "file_record", "load_source_registry", "read_manifest",
    "source_by_id", "write_manifest",
]
