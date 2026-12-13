"""MiniDB: a small database engine for learning.

Import Database or Table and use them directly. Nothing in this package
opens a file, binds a port, or creates a table until you ask it to.

    from minidb import Database

    db = Database()
    cards = db.create_table("cards", ["name", "type", "power"])
    cards.insert({"name": "Pikachu", "type": "Electric", "power": 55})
    db.execute("SELECT name FROM cards WHERE power > 50")
"""

from minidb.database import Database
from minidb.errors import (
    ColumnNotFoundError,
    MiniDBError,
    QueryError,
    RowNotFoundError,
    SchemaError,
    StorageError,
    TableExistsError,
    TableNotFoundError,
    ValidationError,
)
from minidb.index import Index
from minidb.query import QueryResult
from minidb.table import Table

__version__ = "0.1.0"

__all__ = [
    "ColumnNotFoundError",
    "Database",
    "Index",
    "MiniDBError",
    "QueryError",
    "QueryResult",
    "RowNotFoundError",
    "SchemaError",
    "StorageError",
    "Table",
    "TableExistsError",
    "TableNotFoundError",
    "ValidationError",
    "__version__",
]
