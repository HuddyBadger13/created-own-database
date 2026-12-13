"""Errors raised by MiniDB.

Every custom error inherits from MiniDBError, so a caller can catch one
base class or a more specific one. The messages name the table, column,
or file involved, because a beginner needs to see what went wrong.
"""


class MiniDBError(Exception):
    """Base class for errors raised by MiniDB."""


class SchemaError(MiniDBError):
    """A table name or column list cannot be used."""


class ValidationError(MiniDBError):
    """A row or value breaks a table's rules."""


class TableExistsError(MiniDBError):
    """A table with this name is already in the database."""


class TableNotFoundError(MiniDBError):
    """The database has no table with this name."""


class ColumnNotFoundError(MiniDBError):
    """A query or index names a column the table does not have."""


class RowNotFoundError(MiniDBError):
    """A row id is not in the table."""


class StorageError(MiniDBError):
    """The database file could not be read or written safely."""


class QueryError(MiniDBError):
    """A SQL statement could not be parsed or executed."""
