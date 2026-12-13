"""Save and load a Database as one JSON file.

The file is a snapshot of memory, not a production storage engine.
A crash while writing goes into a temporary file. os.replace then swaps
that file into place. On the same disk, that swap is atomic: readers see
the old file or the new file, not a half-written mix.

What this does not do:
- recover a crash that happens before the new snapshot is finished
- let two programs write the same file safely
- store more data than fits in memory
- keep a write-ahead log

Indexes are not written as dictionaries. The file stores the indexed
column names, and Table.from_snapshot rebuilds the maps from the rows.
"""

import json
import os
import tempfile
from pathlib import Path

from minidb.errors import MiniDBError, StorageError
from minidb.table import Table

FORMAT_NAME = "minidb"
FORMAT_VERSION = 1

_DOCUMENT_KEYS = {"format", "version", "tables"}


def save_database(database, path: str | Path) -> None:
    """Write database to path as pretty-printed JSON."""
    tables: dict[str, object] = {}
    for name in database.list_tables():
        tables[name] = database.get_table(name).to_snapshot()
    document = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "tables": tables,
    }
    try:
        text = json.dumps(document, indent=2, allow_nan=False) + "\n"
    except (TypeError, ValueError) as exc:
        raise StorageError(
            "could not save because a value is not JSON-safe. "
            "MiniDB supports null, bool, int, float, and str."
        ) from exc
    atomic_write_text(path, text)


def load_database(path: str | Path):
    """Return a new Database built from a file written by save_database."""
    from minidb.database import Database

    document = read_document(path)
    database = Database()
    tables = document["tables"]
    if not isinstance(tables, dict):
        raise StorageError("'tables' must be a JSON object.")
    for name, snapshot in tables.items():
        if not isinstance(name, str):
            raise StorageError("table names in the database file must be strings.")
        try:
            table = Table.from_snapshot(name, snapshot)
        except StorageError:
            raise
        except MiniDBError as exc:
            raise StorageError(f"invalid table {name!r} in the database file: {exc}") from exc
        database._attach(table)
    return database


def atomic_write_text(path: str | Path, text: str) -> None:
    """Replace path with text, leaving the old file intact if the write fails.

    Steps:
    1. Write the full text to a temporary file in the same directory.
    2. Flush and fsync that temporary file.
    3. os.replace it over the destination.

    If step 1 or 2 fails, the destination is not touched and the temporary
    file is removed. A power loss can still lose the newest save if the
    operating system has not flushed its own cache. It should not leave a
    torn destination file.
    """
    destination = Path(path)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StorageError(f"could not create the directory for {destination}: {exc}") from exc

    try:
        fd, temp_name = tempfile.mkstemp(
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
        )
    except OSError as exc:
        raise StorageError(f"could not create a temporary file for {destination}: {exc}") from exc

    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, destination)
    except OSError as exc:
        temp_path.unlink(missing_ok=True)
        raise StorageError(f"could not write {destination}: {exc}") from exc
    _fsync_directory(destination.parent)


def read_document(path: str | Path) -> dict:
    """Read and check the top-level JSON object. Does not build tables."""
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise StorageError(f"database file not found: {source}") from exc
    except OSError as exc:
        raise StorageError(f"could not read {source}: {exc}") from exc

    try:
        document = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except StorageError:
        raise
    except json.JSONDecodeError as exc:
        raise StorageError(
            f"database file is not valid JSON: {source} ({exc.msg} at line {exc.lineno})."
        ) from exc

    if not isinstance(document, dict):
        raise StorageError("database file must contain a JSON object.")
    missing = sorted(_DOCUMENT_KEYS - set(document))
    extra = sorted(set(document) - _DOCUMENT_KEYS)
    if missing or extra:
        raise StorageError(
            "database file must contain keys "
            f"{sorted(_DOCUMENT_KEYS)} (missing {missing}, unexpected {extra})."
        )
    if document["format"] != FORMAT_NAME:
        raise StorageError(
            f"database file format is {document['format']!r}, expected {FORMAT_NAME!r}."
        )
    version = document["version"]
    if isinstance(version, bool) or not isinstance(version, int):
        raise StorageError("database file version must be an integer.")
    if version != FORMAT_VERSION:
        raise StorageError(
            f"database file uses format version {version}, "
            f"and this MiniDB reads version {FORMAT_VERSION} only."
        )
    return document


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Build an object and refuse repeated keys.

    The normal JSON parser keeps the last copy and hides the problem.
    A repeated table name or row id should be reported, not silently dropped.
    """
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise StorageError(f"database file contains duplicate key {key!r}.")
        result[key] = value
    return result


def _reject_constant(name: str):
    """Refuse NaN and Infinity, which Python's JSON reader would otherwise accept."""
    raise StorageError(f"database file contains {name}, which MiniDB does not store.")


def _fsync_directory(directory: Path) -> None:
    """Ask the OS to record the renamed file. Failure here is not fatal.

    The destination file was already replaced. Some platforms do not allow
    fsync on a directory, and losing that extra flush should not turn a
    successful save into an error.
    """
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        return
    finally:
        os.close(fd)
