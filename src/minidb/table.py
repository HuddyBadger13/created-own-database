"""One in-memory table: schema, rows, and optional hash indexes.

Rows are a dictionary from integer row id to a dictionary of column
values. Scanning that dictionary is a full table scan. A hash index is
a second dictionary that lets an equality lookup skip the other rows.

A Python function passed to select, update, or delete always scans.
MiniDB cannot inspect the function and guess which index would help.
The SQL planner in query.py can, because it sees structured comparisons.
"""

import re
from collections.abc import Callable, Sequence

from minidb.errors import (
    ColumnNotFoundError,
    RowNotFoundError,
    SchemaError,
    StorageError,
    ValidationError,
)
from minidb.index import Index

# Names the SQL parser treats as keywords. Rejecting them as table and
# column names keeps statements unambiguous for a small parser.
RESERVED_WORDS = frozenset(
    {
        "AND",
        "DELETE",
        "FALSE",
        "FROM",
        "INSERT",
        "INTO",
        "NOT",
        "NULL",
        "OR",
        "SELECT",
        "SET",
        "TRUE",
        "UPDATE",
        "VALUES",
        "WHERE",
    }
)

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

Where = Callable[[dict[str, object]], bool]


def validate_identifier(name: object, kind: str) -> str:
    """Return name when it is a safe table or column name.

    kind is a word such as "table" or "column", used only in the error.
    """
    if not isinstance(name, str) or _IDENTIFIER.fullmatch(name) is None:
        raise SchemaError(
            f"{kind} names must start with a letter or underscore and "
            f"contain only letters, digits, and underscores. Got {name!r}."
        )
    if name.upper() in RESERVED_WORDS:
        raise SchemaError(f"{kind} name {name!r} is reserved by MiniDB SQL.")
    return name


def ensure_supported_value(value: object, *, table: str, column: str) -> None:
    """Reject values that cannot be stored and later written as JSON.

    Supported: None, bool, int, float, and str. bool is checked before
    int because bool is a subclass of int in Python. Containers, bytes,
    and special floats such as nan are rejected on purpose.
    """
    if value is None or isinstance(value, str) or isinstance(value, bool):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValidationError(
                f"{table}.{column} cannot store {value!r}. Use a finite number."
            )
        return
    raise ValidationError(
        f"{table}.{column} cannot store a {type(value).__name__}. "
        "Supported types are null, bool, int, float, and str."
    )


def _validate_columns(columns: object) -> tuple[str, ...]:
    """Copy a column list into an immutable tuple after checking it."""
    if isinstance(columns, str) or not isinstance(columns, Sequence):
        raise SchemaError("columns must be a list of names, not a single string.")
    if len(columns) == 0:
        raise SchemaError("a table needs at least one column.")
    validated: list[str] = []
    seen: set[str] = set()
    for column in columns:
        name = validate_identifier(column, "column")
        if name in seen:
            raise SchemaError(f"column {name!r} is listed more than once.")
        seen.add(name)
        validated.append(name)
    return tuple(validated)


class Table:
    """A named table stored entirely in memory.

    Time:
    - insert, get: average O(1), plus O(indexes) to maintain indexes
    - select, update, delete with a Python where: O(n) rows
    - find on an indexed column: average O(k) matching rows
    - find without an index: O(n)

    Space is O(n) for the rows, plus O(n) for each index.

    Public attributes you can inspect while learning:
    - rows: row id -> column values. Do not edit this dict yourself.
    - indexes: column name -> Index
    - next_id: the id the next insert will use. Deleted ids are not reused.
    - checked: how many rows the last scan or lookup inspected
    """

    def __init__(self, name: str, columns: Sequence[str]) -> None:
        self.name = validate_identifier(name, "table")
        self.columns = _validate_columns(columns)
        self.rows: dict[int, dict[str, object]] = {}
        self.next_id = 1
        self.indexes: dict[str, Index] = {}
        self.checked = 0

    def insert(self, row: dict[str, object]) -> int:
        """Store a copy of row and return its new id.

        The row must contain every column and no extras. The caller's
        dictionary is copied, so later changes to it do not change the table.
        """
        stored = self._copy_valid_row(row)
        row_id = self.next_id
        self.next_id += 1
        self.rows[row_id] = stored
        for index in self.indexes.values():
            index.add(stored[index.column], row_id)
        return row_id

    def get(self, row_id: int) -> dict[str, object]:
        """Return a copy of one row. Raises RowNotFoundError if it is gone."""
        return dict(self._require_row(row_id))

    def count(self) -> int:
        """Return how many rows are stored. This does not filter."""
        return len(self.rows)

    def select(
        self,
        where: Where | None = None,
        columns: Sequence[str] | None = None,
    ) -> list[dict[str, object]]:
        """Return copies of rows that pass where.

        where=None returns every row. The function always scans, even when
        an index exists, and sets checked to the number of rows looked at.
        columns limits which keys appear in each result, in that order.
        """
        chosen = self._resolve_columns(columns)
        row_ids = self.matching_ids(where)
        return self.rows_by_id(row_ids, chosen)

    def update(self, values: dict[str, object], where: Where | None = None) -> int:
        """Change columns in rows that pass where. Return how many changed.

        where=None updates every row. This always scans. SQL updates can
        use an index through update_by_id instead.
        """
        self._validate_assignments(values)
        return self.update_by_id(self.matching_ids(where), values)

    def update_by_id(self, row_ids: Sequence[int], values: dict[str, object]) -> int:
        """Update exact rows by id and keep indexes aligned.

        Does not change checked. The planner sets checked while it decides
        which ids match, then calls this method to apply the change.
        """
        self._validate_assignments(values)
        ids = self._existing_ids(row_ids)
        for row_id in ids:
            self._apply_update(row_id, values)
        return len(ids)

    def delete(self, where: Where | None = None) -> int:
        """Delete rows that pass where. where=None deletes every row.

        Returns how many rows were deleted. This always scans.
        """
        return self.delete_by_id(self.matching_ids(where))

    def delete_by_id(self, row_ids: Sequence[int]) -> int:
        """Delete exact rows by id and remove them from every index.

        Does not change checked. Missing ids raise RowNotFoundError before
        any row is deleted.
        """
        ids = self._existing_ids(row_ids)
        for row_id in ids:
            self._discard_row(row_id)
        return len(ids)

    def create_index(self, column: str) -> Index:
        """Build a hash index on column, replacing one if it already exists.

        The index is derived from the current rows. Saving the database
        stores only the column name and rebuilds this map on load.
        """
        self._require_column(column)
        index = Index(column)
        for row_id, row in self.rows.items():
            index.add(row[column], row_id)
        self.indexes[column] = index
        return index

    def has_index(self, column: str) -> bool:
        """Return whether column has a hash index."""
        self._require_column(column)
        return column in self.indexes

    def explain(self, column: str) -> str:
        """Describe how find() would search this column for an equal value."""
        self._require_column(column)
        if column in self.indexes:
            return f"Index lookup on {self.name}.{column}"
        return f"Full table scan on {self.name}"

    def find(self, column: str, value: object) -> list[dict[str, object]]:
        """Return rows where column equals value.

        Uses the hash index when one exists. Otherwise scans. Sets checked
        to the number of rows inspected: every row for a scan, or only the
        matching ids for an index. A missing indexed value checks 0 rows.
        """
        return self.rows_by_id(self.ids_for_value(column, value))

    def matching_ids(self, where: Where | None = None) -> list[int]:
        """Scan every row and return the ids that pass where.

        The function receives a copy of each row, so it cannot change the
        stored data. Sets checked to the table size.
        """
        self.checked = 0
        matches: list[int] = []
        for row_id, row in self.rows.items():
            self.checked += 1
            if where is None or where(dict(row)):
                matches.append(row_id)
        return matches

    def ids_for_value(self, column: str, value: object) -> list[int]:
        """Return ids where column equals value, using an index if possible."""
        self._require_column(column)
        if column in self.indexes:
            row_ids = self.indexes[column].find(value)
            self.checked = len(row_ids)
            return row_ids
        return self.matching_ids(lambda row: row[column] == value)

    def rows_by_id(
        self,
        row_ids: Sequence[int],
        columns: Sequence[str] | None = None,
    ) -> list[dict[str, object]]:
        """Return copies of specific rows, optionally projected to columns."""
        chosen = self._resolve_columns(columns)
        results: list[dict[str, object]] = []
        for row_id in row_ids:
            row = self._require_row(row_id)
            results.append({column: row[column] for column in chosen})
        return results

    def to_snapshot(self) -> dict[str, object]:
        """Return the JSON-ready contents of this table.

        Indexes are saved as a list of column names. Their dictionaries are
        rebuilt by from_snapshot, so the rows remain the only source of truth.
        """
        rows = {str(row_id): dict(self.rows[row_id]) for row_id in sorted(self.rows)}
        return {
            "columns": list(self.columns),
            "next_id": self.next_id,
            "rows": rows,
            "indexes": list(self.indexes),
        }

    @classmethod
    def from_snapshot(cls, name: str, snapshot: object) -> "Table":
        """Rebuild a table from the dictionary produced by to_snapshot.

        The loader calls this. Programs that are inserting live rows should
        call insert instead. Row ids and next_id are preserved, including
        gaps left by deleted rows.
        """
        if not isinstance(snapshot, dict):
            raise StorageError(f"table {name!r} in the database file must be an object.")
        required = {"columns", "next_id", "rows", "indexes"}
        missing = sorted(required - set(snapshot))
        extra = sorted(set(snapshot) - required)
        if missing or extra:
            raise StorageError(
                f"table {name!r} must contain keys {sorted(required)} "
                f"(missing {missing}, unexpected {extra})."
            )

        table = cls(name, snapshot["columns"])
        raw_rows = snapshot["rows"]
        if not isinstance(raw_rows, dict):
            raise StorageError(f"table {name!r} rows must be an object of id to row.")

        loaded: list[tuple[int, object]] = []
        for key, row in raw_rows.items():
            loaded.append((_parse_row_id(key, name), row))
        loaded.sort(key=lambda item: item[0])
        for row_id, row in loaded:
            if not isinstance(row, dict):
                raise StorageError(f"table {name!r} row {row_id} must be an object.")
            table.rows[row_id] = table._copy_valid_row(row)

        next_id = snapshot["next_id"]
        if isinstance(next_id, bool) or not isinstance(next_id, int) or next_id < 1:
            raise StorageError(f"table {name!r} next_id must be an integer >= 1.")
        if table.rows and next_id <= max(table.rows):
            raise StorageError(
                f"table {name!r} next_id is {next_id}, which is not greater than "
                "its existing row ids."
            )
        table.next_id = next_id

        raw_indexes = snapshot["indexes"]
        if not isinstance(raw_indexes, list):
            raise StorageError(f"table {name!r} indexes must be a list of column names.")
        seen: set[str] = set()
        for column in raw_indexes:
            if not isinstance(column, str):
                raise StorageError(f"table {name!r} index names must be strings.")
            if column in seen:
                raise StorageError(
                    f"table {name!r} lists an index on {column!r} more than once."
                )
            seen.add(column)
            table.create_index(column)
        return table

    def _copy_valid_row(self, row: object) -> dict[str, object]:
        if not isinstance(row, dict):
            raise ValidationError(
                f"{self.name} rows must be dictionaries, got {type(row).__name__}."
            )
        provided = set(row)
        expected = set(self.columns)
        missing = [column for column in self.columns if column not in provided]
        extra = sorted(name for name in provided - expected)
        if missing or extra:
            parts: list[str] = []
            if missing:
                parts.append(f"missing {missing}")
            if extra:
                parts.append(f"unexpected {extra}")
            raise ValidationError(
                f"{self.name} rows need columns {list(self.columns)} ({'; '.join(parts)})."
            )
        stored: dict[str, object] = {}
        for column in self.columns:
            value = row[column]
            ensure_supported_value(value, table=self.name, column=column)
            stored[column] = value
        return stored

    def _validate_assignments(self, values: object) -> None:
        if not isinstance(values, dict) or len(values) == 0:
            raise ValidationError(
                f"{self.name} update needs a dictionary with at least one column."
            )
        unknown = [column for column in values if column not in self.columns]
        if unknown:
            self._require_column(unknown[0])
        for column, value in values.items():
            ensure_supported_value(value, table=self.name, column=column)

    def _apply_update(self, row_id: int, values: dict[str, object]) -> None:
        row = self.rows[row_id]
        for column, new_value in values.items():
            old_value = row[column]
            # Update the index before the row. If we changed the row first
            # and index.remove failed, the index would still describe the old value.
            if column in self.indexes and old_value != new_value:
                self.indexes[column].remove(old_value, row_id)
                self.indexes[column].add(new_value, row_id)
            row[column] = new_value

    def _discard_row(self, row_id: int) -> None:
        row = self.rows.pop(row_id)
        for index in self.indexes.values():
            index.remove(row[index.column], row_id)

    def _existing_ids(self, row_ids: Sequence[int]) -> list[int]:
        if isinstance(row_ids, str) or not isinstance(row_ids, Sequence):
            raise ValidationError("row ids must be a list of integers.")
        seen: set[int] = set()
        cleaned: list[int] = []
        for row_id in row_ids:
            self._require_row(row_id)
            if row_id in seen:
                raise ValidationError(f"row id {row_id} is listed more than once.")
            seen.add(row_id)
            cleaned.append(row_id)
        return cleaned

    def _resolve_columns(self, columns: Sequence[str] | None) -> tuple[str, ...]:
        if columns is None:
            return self.columns
        if isinstance(columns, str) or not isinstance(columns, Sequence):
            raise ValidationError("columns must be a list of column names.")
        if len(columns) == 0:
            raise ValidationError("select needs at least one column.")
        resolved: list[str] = []
        for column in columns:
            self._require_column(column)
            if column in resolved:
                raise ValidationError(f"column {column!r} is listed more than once.")
            resolved.append(column)
        return tuple(resolved)

    def _require_column(self, column: object) -> None:
        if not isinstance(column, str) or column not in self.columns:
            known = ", ".join(self.columns)
            raise ColumnNotFoundError(
                f"{self.name} has no column {column!r}. Columns: {known}."
            )

    def _require_row(self, row_id: object) -> dict[str, object]:
        if isinstance(row_id, bool) or not isinstance(row_id, int):
            raise ValidationError(f"row ids must be integers, got {row_id!r}.")
        try:
            return self.rows[row_id]
        except KeyError as exc:
            raise RowNotFoundError(f"{self.name} has no row {row_id}.") from exc

    def __repr__(self) -> str:
        return (
            f"Table(name={self.name!r}, columns={list(self.columns)!r}, "
            f"rows={len(self.rows)})"
        )


def _parse_row_id(key: object, table_name: str) -> int:
    """Turn a JSON object key such as \"1\" into the integer row id 1."""
    if isinstance(key, str) and key.isdigit() and str(int(key)) == key:
        row_id = int(key)
        if row_id >= 1:
            return row_id
    raise StorageError(
        f"table {table_name!r} has an invalid row id {key!r}. "
        'Row ids are written as decimal strings such as "1".'
    )
