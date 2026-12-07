import os
import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path

from fastapi import FastAPI, HTTPException


def db_path():
    return Path(os.getenv("DB_PATH", "rhflow.sqlite")).resolve()


@asynccontextmanager
async def lifespan(app):
    path = db_path()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
    app.state.db_uri = path.as_uri() + "?mode=rw"
    yield


app = FastAPI(title="RH Flow", lifespan=lifespan)


@app.get("/api/health")
def health():
    try:
        with closing(sqlite3.connect(app.state.db_uri, uri=True)) as connection:
            connection.execute("PRAGMA schema_version").fetchone()
    except sqlite3.Error as error:
        raise HTTPException(503, "SQLite is unavailable") from error
    return {"ok": True, "database": "sqlite"}
