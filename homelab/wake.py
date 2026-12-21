"""One page with one button that wakes the home PC. Bound to localhost; `tailscale serve` exposes it to the tailnet only."""
import os
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAC = bytes.fromhex(os.environ["PC_MAC"].replace(":", "").replace("-", ""))  # the PC's wired adapter; Wi-Fi often can't be woken
BROADCAST = os.environ.get("BROADCAST", "255.255.255.255")
PAGE = b"""<!doctype html><meta name=viewport content="width=device-width"><title>Wake PC</title>
<body style="font:20px system-ui;text-align:center;margin-top:30vh"><form method=post><button style="font:inherit;padding:1em 2em">Wake PC</button></form>"""
PACKET = b"\xff" * 6 + MAC * 16
assert len(PACKET) == 102


class H(BaseHTTPRequestHandler):
    def reply(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(PAGE)

    def do_POST(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.sendto(PACKET, (BROADCAST, 9))
        self.reply(PAGE + b"<p>Wake signal sent.</p>")


ThreadingHTTPServer(("127.0.0.1", 8002), H).serve_forever()
