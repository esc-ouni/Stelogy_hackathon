import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app


class HealthTests(unittest.TestCase):
    def test_sqlite_is_available_and_persists_after_app_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "rhflow.sqlite"
            with patch.dict("os.environ", {"DB_PATH": str(database)}):
                with TestClient(app) as client:
                    self.assertEqual(client.get("/api/health").json(), {"ok": True, "database": "sqlite"})
                    with closing(sqlite3.connect(database)) as connection, connection:
                        connection.execute("CREATE TABLE sample (value TEXT)")
                        connection.execute("INSERT INTO sample VALUES ('persisted')")
                with TestClient(app) as client:
                    self.assertEqual(client.get("/api/health").status_code, 200)
                    with closing(sqlite3.connect(database)) as connection:
                        self.assertEqual(connection.execute("SELECT value FROM sample").fetchone(), ("persisted",))
