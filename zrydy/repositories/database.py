import sqlite3
from typing import Any

from flask import current_app, g

psycopg: Any = None
dict_row: Any = None

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    pass


class PostgresDatabase:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, parameters=()):
        return self.connection.execute(sql.replace("?", "%s"), parameters)

    def executemany(self, sql, parameters):
        with self.connection.cursor() as cursor:
            cursor.executemany(sql.replace("?", "%s"), parameters)
            return cursor

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.connection.close()


def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        database_url = current_app.config["DATABASE_URL"]
        if database_url:
            if psycopg is None:
                raise RuntimeError("psycopg is required when DATABASE_URL is configured")
            db = PostgresDatabase(psycopg.connect(database_url, row_factory=dict_row))
        else:
            db = sqlite3.connect(current_app.config["DATABASE"])
            db.row_factory = sqlite3.Row
        g._database = db
    return db
