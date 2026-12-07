from contextlib import contextmanager
from pathlib import Path
import json
import sqlite3

from .canonical import encode


class MissingRecord(LookupError):
    pass


class Store:
    def __init__(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / 'cable-quorum.sqlite3'
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''CREATE TABLE IF NOT EXISTS materials (
                kind TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(kind, id)
            )''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def put(self, *records):
        with self.connect() as db:
            db.executemany('INSERT OR IGNORE INTO materials VALUES (?,?,?,?)', [
                (kind, key, title, encode(body)) for kind, key, title, body in records
            ])

    def fetch(self, kind, key):
        with self.connect() as db:
            found = db.execute('SELECT payload FROM materials WHERE kind=? AND id=?', (kind, key)).fetchone()
        if found is None:
            raise MissingRecord(key)
        return json.loads(found[0])

    def list(self, kind):
        with self.connect() as db:
            rows = db.execute('SELECT id, title FROM materials WHERE kind=? ORDER BY title, id', (kind,)).fetchall()
        return [{'id': key, 'title': title} for key, title in rows]
