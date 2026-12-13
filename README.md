# MiniDB

MiniDB is a small database engine written in Python. It keeps tables in memory, finds rows with either a full scan or a hash index, and can save the whole database to a JSON file.

It is a learning project. It shows the pieces inside a database without pretending to be one you would use in production.

## What it supports

- Several named tables in one database
- Insert, select, update, delete, and count
- Automatic integer row ids, which are not reused after a delete
- A hash index on a column, maintained on insert, update, and delete
- A query plan that says **full table scan** or **index lookup**, plus how many rows were checked
- A JSON snapshot you can save and load
- A small SQL subset: `SELECT`, `INSERT`, `UPDATE`, `DELETE`, and `WHERE` combined with `AND`

## What it does not support

MiniDB is not a replacement for SQLite, PostgreSQL, or any other real database.

- No `JOIN`, `ORDER BY`, `GROUP BY`, `LIMIT`, or `OR`
- No column types, primary keys, or foreign keys
- No transactions, concurrency, or crash recovery beyond one safe file replace
- No B-tree. An index only helps **equality** (`=`), not ranges (`>`, `<`)
- A Python `where` function always scans, even if an index exists
- The whole database lives in memory

## Project layout

```
Database/
├── examples/
│   ├── cards_demo.py       # scan vs index, using fictional Pokémon cards
│   └── study_db_demo.py    # a study tracker built on top of MiniDB
├── src/minidb/
│   ├── __init__.py         # public imports
│   ├── errors.py           # custom exceptions
│   ├── index.py            # hash index
│   ├── table.py            # one table
│   ├── database.py         # many tables
│   ├── storage.py          # JSON save and load
│   └── query.py            # SQL parser and planner
├── tests/
├── pyproject.toml
├── LICENSE
└── README.md
```

Read the engine in this order: `errors.py`, `index.py`, `table.py`, `database.py`, `storage.py`, `query.py`. The examples are applications. They are not part of the engine.

## Setup

Requires Python 3.11 or newer. There are no runtime dependencies.

From the project root:

```bash
python3 -m unittest discover -s tests -v
python3 examples/cards_demo.py
python3 examples/study_db_demo.py
```

The tests add `src/` to the import path themselves. The examples do the same. You do not need to install the package to run them.

Optional, if you want `import minidb` to work in any directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Use the Python API

```python
from minidb import Database

db = Database()
cards = db.create_table("cards", ["name", "type", "power"])
cards.insert({"name": "Pikachu", "type": "Electric", "power": 55})
cards.insert({"name": "Charmander", "type": "Fire", "power": 52})

strong = cards.select(where=lambda row: row["power"] > 50)
print(strong)
print("rows checked:", cards.checked)

print(cards.explain("name"))          # Full table scan on cards
cards.create_index("name")
print(cards.explain("name"))          # Index lookup on cards.name
print(cards.find("name", "Charmander"))
print("rows checked:", cards.checked)

db.save("cards.json")
restored = Database.load("cards.json")
```

`select`, `update`, and `delete` accept a Python function. That function always causes a full scan. Use `find`, or SQL equality on an indexed column, when you want the index.

`insert` returns the new row id. `update` and `delete` return how many rows changed. Passing no `where` updates or deletes **every** row.

## SQL

`Database.execute` runs one statement and returns a `QueryResult`.

```python
result = db.execute("SELECT name, power FROM cards WHERE type = 'Fire'")
print(result.rows)
print(result.plan)
print(result.rows_checked)
```

```sql
SELECT * FROM cards
SELECT name, power FROM cards WHERE power > 50 AND type = 'Fire'
INSERT INTO cards (name, type, power) VALUES ('Mew', 'Psychic', 100)
UPDATE cards SET power = 60 WHERE name = 'Pikachu'
DELETE FROM cards WHERE type = 'Water'
```

Rules that are easy to miss:

- Keywords are case-insensitive. Table and column names keep the case you used when you created them.
- One statement per call. A final semicolon is optional.
- Strings use single quotes. A quote inside a string is doubled: `'O''Brien'`.
- `NULL`, `TRUE`, and `FALSE` are values.
- `WHERE` is a chain of comparisons joined by `AND` only.
- Comparisons are `=`, `!=`, `<>`, `<`, `>`, `<=`, `>=`, and the right side must be a literal.
- `SELECT` can list columns or use `*`.
- `INSERT` inserts one row and must name the columns.
- There is no `CREATE TABLE` or `CREATE INDEX` in SQL. Use `Database.create_table` and `Table.create_index`.

A result looks like this:

| Field | Meaning |
| --- | --- |
| `kind` | `"select"`, `"insert"`, `"update"`, or `"delete"` |
| `rows` | Selected rows. Empty for changes |
| `row_ids` | Ids inserted, changed, deleted, or returned |
| `affected` | How many rows that was |
| `plan` | Scan or index lookup |
| `rows_checked` | How many rows the plan inspected |

## Examples

Pokémon cards, with 1,000 filler rows so the scan is obvious:

```bash
python3 examples/cards_demo.py
```

```text
1003 cards in the binder
Power over 50: ['Pikachu', 'Raichu', 'Charmander'] | rows checked: 1003
Full table scan on cards
  found [{'name': 'Charmander', 'type': 'Fire', 'power': 52}] | rows checked: 1003
Index lookup on cards.name
  found [{'name': 'Charmander', 'type': 'Fire', 'power': 52}] | rows checked: 1
  found [{'name': 'Mew', 'type': 'Psychic', 'power': 100}] | rows checked: 1
  found [] | rows checked: 0
```

The study tracker is a separate program. It stores courses, assignments, grades, study sessions, and review topics. MiniDB does not know those words. The example also adds up study minutes in Python, because the engine has no `SUM`.

```bash
python3 examples/study_db_demo.py
```

That writes `examples/study_data.json`. The file is generated output and is listed in `.gitignore`.

## Architecture

```mermaid
flowchart TD
    app[Your program]
    sql[SQL string]
    database[database.py]
    query[query.py parser and planner]
    table[table.py]
    index[index.py hash map]
    storage[storage.py]
    disk[(JSON snapshot)]

    app --> database
    app --> sql
    sql --> query
    query --> database
    database --> table
    table --> index
    database --> storage
    storage --> disk
```

`examples/` calls `Database` and `Table`. It does not reach into the index or the file format. `query.py` calls public table methods. It does not write files. `storage.py` asks each table for a snapshot and later asks `Table.from_snapshot` to rebuild it.

## How a query runs

1. You call `db.execute("SELECT ...")` or a table method such as `select` or `find`.
2. For SQL, `query.py` splits the string into tokens and builds a statement object. It does not use `eval`.
3. The planner looks at each `WHERE` comparison.
4. If some comparison is `column = value` and that column has a hash index, the planner asks the index for those row ids. Other `AND` conditions are checked only on that smaller list.
5. Otherwise the table walks every row. That is a full table scan.
6. `rows_checked` is the number of rows inspected. An index miss checks **zero** rows, because the map says the value is absent.
7. Insert, update, and delete change the row dictionary and then update every index so the map still matches the rows.

Python functions are opaque. `cards.select(where=lambda row: row["name"] == "Charmander")` scans even after `create_index("name")`. The SQL form can use the index because the planner can see the column and the operator.

## Full scans and hash indexes

A table stores rows in a dictionary:

```text
row id -> {column: value}
```

A full scan visits every entry. With `n` rows that is O(n) time.

An index is a second dictionary:

```text
value -> [row id, row id, ...]
```

`cards.create_index("name")` builds that map for one column. Finding `"Charmander"` is average O(1) to reach the list, then O(k) to read the k rows that have that name. The index uses extra memory proportional to the number of rows.

```mermaid
flowchart LR
    subgraph scan [Full table scan]
        r1[row 1] --> r2[row 2] --> r3[row 3] --> r4[row 1003]
    end
    subgraph indexed [Hash index on name]
        key[Charmander] --> id[row id 3] --> row[row 3]
    end
```

This is a hash index, like a Python `dict`, not a sorted tree. It answers "which rows have this exact value?" It does not answer "which rows are greater than 50?" A range comparison scans the table even when that column is indexed. `!=` scans too.

If several equalities could use an index, MiniDB uses the first one in the `WHERE` clause. It does not estimate which one matches fewer rows.

## Persistence

`db.save(path)` writes one JSON object. `Database.load(path)` reads it back.

```json
{
  "format": "minidb",
  "version": 1,
  "tables": {
    "courses": {
      "columns": ["code", "title", "credits"],
      "next_id": 4,
      "rows": {
        "1": {"code": "CS101", "title": "Introduction to Python", "credits": 4}
      },
      "indexes": []
    }
  }
}
```

The write uses a temporary file in the same directory, flushes it, and then `os.replace` swaps it over the destination. If the write fails first, the old file is left as it was. This is not a write-ahead log. A crash before the replace finishes loses the new save. Two programs must not write the same file. Loading reads the whole file into memory.

Indexes are stored as column names only. On load, MiniDB rebuilds them from the rows. The rows are the source of truth. A saved index map could have drifted, so it is not trusted.

### Values you can store

Any column can hold:

| Python | JSON | SQL literal |
| --- | --- | --- |
| `None` | `null` | `NULL` |
| `True` / `False` | `true` / `false` | `TRUE` / `FALSE` |
| `int` | number | `55` |
| finite `float` | number | `1.5`, `-2.5` |
| `str` | string | `'Fire'` |

There is no per-column type. `power` can be a number in one row and a string in another if you write it that way. Lists, dicts, bytes, `nan`, and infinity are rejected. Dates in the study example are plain strings such as `"2026-02-01"`.

Equality uses Python's `==`. That has two consequences:

- `NULL = NULL` matches in MiniDB. In real SQL it does not.
- `True` and `1` are equal, and so are `1` and `1.0`. They share an index entry.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

| File | What it checks |
| --- | --- |
| `tests/test_table.py` | Schema, insert, select, update, delete, scans, index maintenance |
| `tests/test_database.py` | Create, duplicate names, list, drop |
| `tests/test_index.py` | The hash map by itself |
| `tests/test_storage.py` | Save, load, missing files, bad JSON, a failed write |
| `tests/test_query.py` | Parser, plans, SQL insert/update/delete |

`tests/helpers.py` adds `src/` to `sys.path`. It is not a test.

## Design limitations

- One process, one in-memory database. No locks.
- Row ids are a Python `int` that only increases. Deletes leave gaps.
- `table.rows` and `table.indexes` are visible so you can inspect them. Editing them yourself will desynchronize the indexes. Use `insert`, `update`, `delete`, and `create_index`.
- `select` returns copies. Changing a returned dictionary does not change the table.
- Save rewrites the entire file every time. Pretty-printed JSON is easy to read and wasteful compared with a page-based file.
- Directory `fsync` after the rename is best-effort. A power loss can still lose the newest snapshot if the operating system has not flushed its cache. It should not leave a half-written destination file.
- The SQL layer is a teaching parser. It is not a subset you can point an existing SQL program at.

## Roadmap

Ideas that would teach the next layer, without turning this into a real server:

- Column types, so a column named `power` can only store numbers
- SQL `NULL` logic, where `NULL = NULL` is not true
- A B-tree index so range queries and `ORDER BY` can avoid a scan
- `LIMIT`
- Nested-loop `JOIN` between two tables
- `GROUP BY` and `SUM`, which the study example currently does in Python
- Transactions: begin, commit, and roll back
- A write-ahead log so a crash during `save` can be recovered

## License

MIT. See [LICENSE](LICENSE).
