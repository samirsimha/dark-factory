"""The durable copy of the service's state: SQLite in the container's filesystem.

Answers are read from memory; this is written in the same synchronous step as the change in
memory, before the response is sent, and read back once at start. Every write happens inside
`tx()`, so a stop at any moment leaves whole changes only. With WAL and synchronous=NORMAL a
committed transaction survives the process being killed. Keys and values are stored as
ASCII JSON, so any string that could be received can be stored.
"""
import json
import os
import sqlite3
from contextlib import contextmanager

_TABLES = ("kv", "users", "tokens", "idem", "dossiers", "builds", "history", "feed", "batches")

# the parts of a dossier that change; its builds and history are rows of their own
_META = ("dossier_id", "domain", "state", "last_state", "researched_at", "spent_units",
         "pre_spent", "building", "build_time", "earlier_units", "in_flight")


def _j(v):
    return json.dumps(v, separators=(",", ":"))


class Db:
    def __init__(self, directory):
        os.makedirs(directory, exist_ok=True)
        self.conn = sqlite3.connect(os.path.join(directory, "state.db"), isolation_level=None)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        for name in ("kv", "users", "tokens", "idem", "dossiers", "batches"):
            self.conn.execute(f"CREATE TABLE IF NOT EXISTS {name} (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        for name in ("builds", "history", "feed"):   # append only, read back in order
            self.conn.execute(f"CREATE TABLE IF NOT EXISTS {name} (n INTEGER PRIMARY KEY, v TEXT NOT NULL)")

    @contextmanager
    def tx(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    def _put(self, table, key, value):
        self.conn.execute(f"INSERT INTO {table} (k, v) VALUES (?, ?) "
                          "ON CONFLICT(k) DO UPDATE SET v = excluded.v", (_j(key), _j(value)))

    def _append(self, table, value):
        self.conn.execute(f"INSERT INTO {table} (v) VALUES (?)", (_j(value),))

    def put_value(self, name, value):
        self._put("kv", name, value)

    def put_user(self, user):
        self._put("users", user["id"], user)

    def put_token(self, token, user_id):
        self._put("tokens", token, user_id)

    def put_idem(self, key, record):
        self._put("idem", list(key), record)

    def put_dossier(self, dossier):
        self._put("dossiers", dossier["domain"], {k: dossier.get(k) for k in _META})

    def put_batch(self, batch):
        self._put("batches", batch["batch_id"], batch)

    def add_build(self, domain, build):
        self._append("builds", [domain, build])

    def add_history(self, domain, field, entry):
        self._append("history", [domain, field, entry])

    def add_feed(self, entry):
        self._append("feed", entry)

    def clear(self):
        for name in _TABLES:
            self.conn.execute(f"DELETE FROM {name}")

    def _rows(self, table):
        order = "n" if table in ("builds", "history", "feed") else "rowid"
        for row in self.conn.execute(f"SELECT * FROM {table} ORDER BY {order}"):
            yield tuple(json.loads(x) if isinstance(x, str) else x for x in row)

    def load(self):
        """Everything stored, in the order it was first written."""
        return {
            "values": dict(self._rows("kv")),
            "users": [v for _, v in self._rows("users")],
            "tokens": dict(self._rows("tokens")),
            "idem": {tuple(k): v for k, v in self._rows("idem")},
            "dossiers": [v for _, v in self._rows("dossiers")],
            "builds": [v for _, v in self._rows("builds")],
            "history": [v for _, v in self._rows("history")],
            "feed": [v for _, v in self._rows("feed")],
            "batches": [v for _, v in self._rows("batches")],
        }
