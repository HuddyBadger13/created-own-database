"""A study tracker built on MiniDB.

This is application code. MiniDB does not know what a course, assignment,
grade, study session, or review topic is. Those are ordinary tables, and
this file is responsible for what they mean.

The rows below are fictional practice data.

Run from anywhere:

    python examples/study_db_demo.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from minidb import Database


def build_sample() -> Database:
    """Create the study tables and fill them with fictional rows."""
    db = Database()
    courses = db.create_table("courses", ["code", "title", "credits"])
    assignments = db.create_table(
        "assignments", ["course_code", "title", "due_date", "status"]
    )
    grades = db.create_table("grades", ["course_code", "assignment_title", "score"])
    sessions = db.create_table(
        "study_sessions", ["course_code", "date", "minutes", "focus"]
    )
    topics = db.create_table("review_topics", ["course_code", "topic", "confidence"])

    courses.insert({"code": "CS101", "title": "Introduction to Python", "credits": 4})
    courses.insert({"code": "MATH210", "title": "Discrete Mathematics", "credits": 3})
    courses.insert({"code": "DATA220", "title": "Data Analytics", "credits": 3})

    assignments.insert(
        {
            "course_code": "CS101",
            "title": "Functions worksheet",
            "due_date": "2026-02-01",
            "status": "done",
        }
    )
    assignments.insert(
        {
            "course_code": "CS101",
            "title": "Build a tiny database",
            "due_date": "2026-03-15",
            "status": "open",
        }
    )
    assignments.insert(
        {
            "course_code": "MATH210",
            "title": "Proof practice set",
            "due_date": "2026-02-20",
            "status": "open",
        }
    )
    assignments.insert(
        {
            "course_code": "DATA220",
            "title": "Summary statistics lab",
            "due_date": "2026-02-18",
            "status": "done",
        }
    )

    # The engine does not check that course_code exists in courses, or that
    # assignment_title exists in assignments. A foreign key would do that.
    # MiniDB does not have foreign keys, so this application keeps the
    # sample consistent by hand.
    grades.insert(
        {"course_code": "CS101", "assignment_title": "Functions worksheet", "score": 92}
    )
    grades.insert(
        {
            "course_code": "DATA220",
            "assignment_title": "Summary statistics lab",
            "score": 88,
        }
    )

    sessions.insert(
        {"course_code": "CS101", "date": "2026-02-02", "minutes": 45, "focus": "functions"}
    )
    sessions.insert(
        {
            "course_code": "CS101",
            "date": "2026-02-10",
            "minutes": 70,
            "focus": "tables and indexes",
        }
    )
    sessions.insert(
        {"course_code": "MATH210", "date": "2026-02-11", "minutes": 30, "focus": "proofs"}
    )
    sessions.insert(
        {"course_code": "DATA220", "date": "2026-02-12", "minutes": 50, "focus": "averages"}
    )

    topics.insert({"course_code": "CS101", "topic": "hash indexes", "confidence": "low"})
    topics.insert({"course_code": "MATH210", "topic": "induction", "confidence": "medium"})
    topics.insert(
        {"course_code": "DATA220", "topic": "comparing groups", "confidence": "low"}
    )
    topics.insert(
        {"course_code": "CS101", "topic": "full table scans", "confidence": "high"}
    )

    # Equality on these columns is the question we expect to ask often.
    assignments.create_index("course_code")
    topics.create_index("confidence")
    return db


def minutes_by_course(db: Database) -> dict[str, int]:
    """Add up study minutes in Python.

    MiniDB has no SUM and no GROUP BY. The application reads the rows and
    does the arithmetic itself.
    """
    totals: dict[str, int] = {}
    for session in db.get_table("study_sessions").select():
        code = str(session["course_code"])
        minutes = session["minutes"]
        if not isinstance(minutes, int):
            raise TypeError(f"expected integer minutes, got {minutes!r}")
        totals[code] = totals.get(code, 0) + minutes
    return totals


def main() -> None:
    db = build_sample()
    print("Tables:", ", ".join(db.list_tables()))
    print()

    print("Courses")
    for course in db.get_table("courses").select():
        print(f"  {course['code']}: {course['title']} ({course['credits']} credits)")
    print()

    # status is not indexed, so this plan is a full scan.
    open_work = db.execute(
        "SELECT title, course_code, due_date FROM assignments WHERE status = 'open'"
    )
    print(open_work.plan)
    print("rows checked:", open_work.rows_checked)
    print("Open assignments:")
    for row in open_work.rows:
        print(f"  {row['course_code']} — {row['title']} (due {row['due_date']})")
    print()

    # course_code is indexed, so this plan names the index.
    cs_work = db.execute(
        "SELECT title, status FROM assignments WHERE course_code = 'CS101'"
    )
    print(cs_work.plan)
    print("rows checked:", cs_work.rows_checked)
    print("CS101 assignments:", [row["title"] for row in cs_work.rows])
    print()

    review = db.execute(
        "SELECT course_code, topic FROM review_topics WHERE confidence = 'low'"
    )
    print(review.plan)
    print("rows checked:", review.rows_checked)
    print("Review soon:")
    for row in review.rows:
        print(f"  {row['course_code']}: {row['topic']}")
    print()

    print("Minutes studied (added in Python, not by SQL):")
    for code, minutes in minutes_by_course(db).items():
        print(f"  {code}: {minutes}")
    print()

    saved = db.execute(
        "UPDATE grades SET score = 95 WHERE course_code = 'CS101' "
        "AND assignment_title = 'Functions worksheet'"
    )
    print(saved.plan)
    print("grades updated:", saved.affected, "row ids:", saved.row_ids)
    print()

    path = Path(__file__).resolve().parent / "study_data.json"
    db.save(path)
    loaded = Database.load(path)
    again = loaded.execute(
        "SELECT topic FROM review_topics WHERE confidence = 'low'"
    )
    print(f"Saved {path.name} and loaded it back.")
    print(again.plan)
    print("Topics still marked low:", [row["topic"] for row in again.rows])


if __name__ == "__main__":
    main()
