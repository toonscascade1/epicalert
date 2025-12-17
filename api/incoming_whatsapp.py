from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        """
        Simple Twilio WhatsApp webhook handler.
        Configure this URL in your Twilio console as the WhatsApp webhook.
        It just echoes a basic confirmation message.
        """
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body_bytes = self.rfile.read(length)
            params = parse_qs(body_bytes.decode("utf-8"))

            from_number = params.get("From", ["unknown"])[0]
            incoming_msg = params.get("Body", [""])[0]

            response_text = (
                "Thanks for your message! "
                "The Epic Free Games notifier bot is running.\n\n"
                "You sent: " + incoming_msg
            )

            twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Message>{response_text}</Message>
</Response>"""
            twiml_bytes = twiml.encode("utf-8")

            self.send_response(200)
            self.send_header("Content-Type", "application/xml")
            self.send_header("Content-Length", str(len(twiml_bytes)))
            self.end_headers()
            self.wfile.write(twiml_bytes)

        except Exception:
            self.send_response(500)
            self.end_headers()


