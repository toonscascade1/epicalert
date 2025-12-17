from http.server import BaseHTTPRequestHandler
import json

from main import run_check


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        """
        Vercel Python handler.
        This can be wired to a cron job calling the deployed path.
        """
        try:
            summary = run_check()
            body = json.dumps({"status": "ok", "data": summary}).encode("utf-8")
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


