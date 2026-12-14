"""Regression tests for conflict handling and repeatability of the rehearsal copier."""

import unittest

from sqlalchemy import create_engine, text

from backfill import copy_missing, prepare_gates


class CopyTests(unittest.TestCase):
    def setUp(self):
        self.source = create_engine("sqlite://")
        self.target = create_engine("sqlite://")
        for db in (self.source, self.target):
            with db.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT NOT NULL)"
                    )
                )
        with self.source.begin() as connection:
            connection.execute(text("INSERT INTO users VALUES ('1', 'demo')"))

    def test_repeat_does_not_duplicate(self):
        copy_missing(self.source, self.target, ("users",))
        copy_missing(self.source, self.target, ("users",))
        with self.target.connect() as connection:
            self.assertEqual(
                connection.execute(text("SELECT count(*) FROM users")).scalar_one(), 1
            )

    def test_conflict_rolls_back_entire_target_transaction(self):
        with self.source.begin() as connection:
            connection.execute(text("INSERT INTO users VALUES ('2', 'other')"))
        with self.target.begin() as connection:
            connection.execute(text("INSERT INTO users VALUES ('2', 'different')"))
        with self.assertRaisesRegex(ValueError, "conflicting"):
            copy_missing(self.source, self.target, ("users",))
        with self.target.connect() as connection:
            self.assertEqual(
                connection.execute(text("SELECT count(*) FROM users")).scalar_one(), 1
            )

    def test_extra_target_record_rejected(self):
        with self.target.begin() as connection:
            connection.execute(text("INSERT INTO users VALUES ('2', 'extra')"))
        with self.assertRaisesRegex(ValueError, "extra"):
            copy_missing(self.source, self.target, ("users",))


class GateTests(unittest.TestCase):
    def test_gate_repeat_and_conflict(self):
        events, tickets = create_engine("sqlite://"), create_engine("sqlite://")
        with events.begin() as db:
            db.execute(
                text(
                    "CREATE TABLE events (id TEXT PRIMARY KEY, status TEXT, revision INTEGER)"
                )
            )
            db.execute(text("INSERT INTO events VALUES ('1', 'published', 0)"))
        with tickets.begin() as db:
            db.execute(
                text(
                    "CREATE TABLE sale_gates (event_id TEXT PRIMARY KEY, state TEXT, version INTEGER, event_revision INTEGER)"
                )
            )
        prepare_gates(events, tickets)
        prepare_gates(events, tickets)
        with tickets.begin() as db:
            db.execute(text("UPDATE sale_gates SET state='closed'"))
        with self.assertRaisesRegex(ValueError, "conflicting gate"):
            prepare_gates(events, tickets)


if __name__ == "__main__":
    unittest.main()
