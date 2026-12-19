"""Lazy access to the local Windows TQCenter client.

The client is imported and initialized only when a native adapter is called;
module imports and ordinary CI remain offline-safe.
"""
from pathlib import Path

_TQ_CLIENT = None
_TQ_INITIALIZED = False


def get_tqcenter_client(initialize_path=None):
    global _TQ_CLIENT, _TQ_INITIALIZED
    if _TQ_CLIENT is None:
        try:
            from tqcenter import tq
        except ImportError as exc:
            raise RuntimeError(
                "TQCenter is available only in the configured Windows client environment"
            ) from exc
        _TQ_CLIENT = tq
    if not _TQ_INITIALIZED:
        _TQ_CLIENT.initialize(str(initialize_path or Path(__file__).resolve()))
        _TQ_INITIALIZED = True
    return _TQ_CLIENT
