"""Notes Board - Kubernetes demo microservice.

Endpoints:
  GET    /                 -> UI (static/index.html)
  GET    /api/notes        -> saare notes (naya pehle)
  POST   /api/notes        -> {"text": "..."} naya note
  DELETE /api/notes/<id>   -> note delete
  GET    /api/info         -> pod name, uptime, is pod ki request count
  GET    /api/load?ms=800  -> CPU burn (HPA demo ke liye)
  GET    /healthz          -> liveness/readiness probe
"""
import os
import socket
import sqlite3
import threading
import time

from flask import Flask, abort, g, jsonify, request, send_from_directory

DATA_DIR = os.environ.get("DATA_DIR", "/data")
DB_PATH = os.path.join(DATA_DIR, "notes.db")
LOAD_MAX_MS = int(os.environ.get("LOAD_MAX_MS", "2000"))
POD_NAME = os.environ.get("POD_NAME") or socket.gethostname()
APP_VERSION = os.environ.get("APP_VERSION", "v1")
START = time.time()

app = Flask(__name__, static_folder="static")
_lock = threading.Lock()
_requests = 0


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(
        "CREATE TABLE IF NOT EXISTS notes ("
        " id TEXT PRIMARY KEY, text TEXT NOT NULL, ts INTEGER NOT NULL, pod TEXT)"
    )
    con.commit()
    con.close()


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    con = g.pop("db", None)
    if con is not None:
        con.close()


@app.before_request
def count():
    global _requests
    if request.path != "/healthz":
        with _lock:
            _requests += 1


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/healthz")
def healthz():
    db().execute("SELECT 1")
    return {"status": "ok", "pod": POD_NAME}


@app.get("/api/notes")
def list_notes():
    rows = db().execute("SELECT id, text, ts, pod FROM notes ORDER BY ts DESC, id DESC").fetchall()
    return jsonify([dict(r) for r in rows])


@app.post("/api/notes")
def add_note():
    data = request.get_json(silent=True) or {}
    text = str(data.get("text", "")).strip()[:300]
    if not text:
        abort(400, "text required")
    note = {"id": str(time.time_ns() // 1000), "text": text, "ts": int(time.time()), "pod": POD_NAME}
    con = db()
    con.execute("INSERT INTO notes (id, text, ts, pod) VALUES (:id, :text, :ts, :pod)", note)
    con.commit()
    return jsonify(note), 201


@app.delete("/api/notes/<note_id>")
def delete_note(note_id):
    con = db()
    cur = con.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    con.commit()
    return {"deleted": cur.rowcount}


@app.get("/api/info")
def info():
    return {"pod": POD_NAME, "version": APP_VERSION, "uptime_s": int(time.time() - START), "requests": _requests}


@app.get("/api/load")
def load():
    ms = max(0, min(int(request.args.get("ms", 500)), LOAD_MAX_MS))
    end = time.perf_counter() + ms / 1000
    x = 0
    while time.perf_counter() < end:  # jaan boojh kar CPU jalana
        x = (x * 31 + 7) % 1_000_003
    return {"pod": POD_NAME, "burned_ms": ms}


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
