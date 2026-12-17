import logging
import os
import time

import psycopg2
from flask import Flask, jsonify, render_template, request
from psycopg2.extras import RealDictCursor

app = Flask(__name__, template_folder=".")

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_NAME = os.getenv("DB_NAME", "postgres")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "postgres")
DB_WRITE_PORT = int(os.getenv("DB_WRITE_PORT", 5432))
DB_READ_PORT = int(os.getenv("DB_READ_PORT", 5433))
PORT = int(os.getenv("PORT", 8000))

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")


def get_connection(port):
    return psycopg2.connect(
        host=DB_HOST,
        port=port,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        connect_timeout=3,
    )


def initialize_database():
    last_error = None
    for attempt in range(60):
        try:
            with get_connection(DB_WRITE_PORT) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS travel_entries (
                            id BIGSERIAL PRIMARY KEY,
                            destination VARCHAR(120) NOT NULL,
                            title VARCHAR(160) NOT NULL,
                            notes TEXT NOT NULL DEFAULT '',
                            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                        );
                        """
                    )
            logging.info("Travel log schema is ready")
            return
        except psycopg2.Error as error:
            last_error = error
            logging.warning("Waiting for primary database (%d/60): %s", attempt + 1, error)
            time.sleep(2)
    raise RuntimeError("Could not initialize travel log database") from last_error


@app.before_request
def log_request():
    logging.info("Instance: %s | Method: %s | Path: %s", os.uname().nodename, request.method, request.path)


@app.route("/")
def index():
    try:
        with get_connection(DB_READ_PORT) as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT pg_is_in_recovery();")
                is_replica = cur.fetchone()["pg_is_in_recovery"]
                cur.execute(
                    """
                    SELECT id, destination, title, notes, created_at
                    FROM travel_entries
                    ORDER BY id DESC
                    LIMIT 50;
                    """
                )
                entries = cur.fetchall()
        return render_template("index.html", entries=entries, is_replica=is_replica, error=None)
    except psycopg2.Error:
        logging.exception("Could not read travel entries from the replica pool")
        return render_template("index.html", entries=[], is_replica=None, error="База для чтения временно недоступна."), 503


@app.route("/api/entries", methods=["GET"])
def list_entries():
    try:
        with get_connection(DB_READ_PORT) as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT pg_is_in_recovery() AS is_replica, host(inet_server_addr()) AS server;")
                source = cur.fetchone()
                cur.execute(
                    """
                    SELECT id, destination, title, notes, created_at
                    FROM travel_entries
                    ORDER BY id DESC
                    LIMIT 50;
                    """
                )
                entries = cur.fetchall()
        return jsonify(read_from=DB_HOST, read_port=DB_READ_PORT, entries=entries, **source)
    except psycopg2.Error:
        logging.exception("Could not read travel entries from the replica pool")
        return jsonify({"error": "read database unavailable"}), 503


@app.route("/api/entries", methods=["POST"])
def create_entry():
    destination = request.form.get("destination", "").strip()
    title = request.form.get("title", "").strip()
    notes = request.form.get("notes", "").strip()
    if not destination or not title:
        return jsonify({"error": "destination and title are required"}), 400
    if len(destination) > 120 or len(title) > 160:
        return jsonify({"error": "destination or title is too long"}), 400

    try:
        with get_connection(DB_WRITE_PORT) as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO travel_entries (destination, title, notes)
                    VALUES (%s, %s, %s)
                    RETURNING id, destination, title, notes, created_at,
                              host(inet_server_addr()) AS server, pg_is_in_recovery() AS is_replica;
                    """,
                    (destination, title, notes),
                )
                entry = cur.fetchone()
        return jsonify(written_to=DB_HOST, write_port=DB_WRITE_PORT, server=entry.pop("server"),
                       is_replica=entry.pop("is_replica"), entry=entry), 201
    except psycopg2.Error:
        logging.exception("Could not write travel entry to the primary")
        return jsonify({"error": "primary database unavailable"}), 503


@app.route("/health")
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    initialize_database()
    app.run(host="0.0.0.0", port=PORT)
