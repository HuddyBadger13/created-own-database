"""A database is a dictionary of named tables.

It does not save itself. Call save when you want a snapshot on disk, and
Database.load when you want that snapshot back. There is no autocommit,
no locking, and no network server.
"""

from pathlib import Path

from minidb.errors import TableExistsError, TableNotFoundError
from minidb.table import Table, validate_identifier


class Database:
    """A group of tables living in one Python object.

    Tables are stored in a dictionary, so finding a table by name is
    average O(1). list_tables is O(t) for t tables. The dictionary remembers
    creation order.
    """

    def __init__(self) -> None:
        self._tables: dict[str, Table] = {}

    def create_table(self, name: str, columns: list[str] | tuple[str, ...]) -> Table:
        """Create an empty table and return it.

        Raises TableExistsError if name is already used. Column rules are
        the same as Table: non-empty, unique, and not SQL keywords.
        """
        validate_identifier(name, "table")
        if name in self._tables:
            raise TableExistsError(f"table {name!r} already exists.")
        table = Table(name, columns)
        self._tables[name] = table
        return table

    def get_table(self, name: str) -> Table:
        """Return the table named name. Raises TableNotFoundError if it is absent."""
        try:
            return self._tables[name]
        except KeyError as exc:
            raise TableNotFoundError(f"no table named {name!r}.") from exc

    def list_tables(self) -> list[str]:
        """Return table names in the order they were created."""
        return list(self._tables)

    def drop_table(self, name: str) -> None:
        """Remove a table from this database.

        Raises TableNotFoundError if it does not exist, instead of ignoring
        the request. If you still hold the Table object, that object remains
        in memory, but save will not write it.
        """
        if name not in self._tables:
            raise TableNotFoundError(f"no table named {name!r}.")
        del self._tables[name]

    def execute(self, sql: str) -> "QueryResult":
        """Run one SQL statement and return a QueryResult.

        The parser lives in minidb.query and is imported here, inside the
        method, so this file and the parser can call each other without a
        circular import while Python is loading the package.
        """
        from minidb.query import execute_sql

        return execute_sql(self, sql)

    def save(self, path: str | Path) -> None:
        """Write every table to path. The previous file is replaced only if the write finishes."""
        from minidb.storage import save_database

        save_database(self, path)

    @classmethod
    def load(cls, path: str | Path) -> "Database":
        """Read a snapshot written by save. Raises StorageError if path is missing or invalid."""
        from minidb.storage import load_database

        return load_database(path)

    def _attach(self, table: Table) -> None:
        """Register a table that was rebuilt from a file.

        create_table is the normal path. The loader uses this so restored
        rows keep the ids they had when they were saved.
        """
        if table.name in self._tables:
            raise TableExistsError(f"table {table.name!r} already exists.")
        self._tables[table.name] = table

    def __repr__(self) -> str:
        return f"Database(tables={self.list_tables()!r})"
