"""Public engine exports without loading runtime dependencies during bootstrap.

Startup uses stdlib-only helpers inside this package before it can create the
private environment. Importing those helpers must not import the game engine or
Pydantic. Keep SQLite preloading eager so normal engine imports still select the
application-private runtime before any sqlite3 consumer.
"""

from .sqlite_runtime import preload_private_sqlite

preload_private_sqlite()

__all__ = ["DiceResult", "WorldEngine"]


def __getattr__(name: str):
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from .engine import DiceResult, WorldEngine

    globals().update(DiceResult=DiceResult, WorldEngine=WorldEngine)
    return globals()[name]


def __dir__():
    return sorted(set(globals()) | set(__all__))
