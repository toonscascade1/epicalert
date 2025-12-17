from http.server import BaseHTTPRequestHandler
import json
import sqlite3
from datetime import datetime, timezone

from main import DB_PATH


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            conn = sqlite3.connect(DB_PATH)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS games (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    genres TEXT,
                    start_date TEXT,
                    end_date TEXT,
                    url TEXT,
                    last_notified_at TEXT
                )
                """
            )

            cur = conn.execute(
                "SELECT COUNT(*) FROM games WHERE last_notified_at IS NOT NULL"
            )
            total_notified = cur.fetchone()[0] or 0

            cur = conn.execute(
                """
                SELECT title, last_notified_at
                FROM games
                WHERE last_notified_at IS NOT NULL
                ORDER BY last_notified_at DESC
                LIMIT 10
                """
            )
            rows = cur.fetchall()
            conn.close()

            recent = [
                {
                    "title": title,
                    "last_notified_at": notified_at,
                }
                for (title, notified_at) in rows
            ]

            body = json.dumps(
                {
                    "status": "ok",
                    "total_notified": total_notified,
                    "recent": recent,
                    "server_time_utc": datetime.now(timezone.utc).isoformat(),
                }
            ).encode("utf-8")

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        except Exception as exc:
            error_body = json.dumps(
                {"status": "error", "message": str(exc)}
            ).encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(error_body)))
            self.end_headers()
            self.wfile.write(error_body)


