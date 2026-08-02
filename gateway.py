#!/usr/bin/env python3
"""
gateway.py - HTTP Gateway bridging Frontend <-> XML-RPC backend
Run:
    python gateway.py
Listens on port 9000
"""

import json
import xmlrpc.client
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from urllib.parse import urlparse, parse_qs

# ── Backend Service URLs ───────────────────────────────────────────────────────
LB_URL            = "http://localhost:8000"  # LoadBalancer (books)
USER_URL          = "http://localhost:8003"  # UserService
BORROW_URL        = "http://localhost:8004"  # BorrowService
NOTIF_URL         = "http://localhost:8005"  # NotificationService
HEARTBEAT_URL     = "http://localhost:8006"  # HeartbeatMonitor
PORT              = 9000
# ─────────────────────────────────────────────────────────────────────────────

def get_lb():      return xmlrpc.client.ServerProxy(LB_URL)
def get_user():    return xmlrpc.client.ServerProxy(USER_URL)
def get_borrow():  return xmlrpc.client.ServerProxy(BORROW_URL)
def get_notif():   return xmlrpc.client.ServerProxy(NOTIF_URL)
def get_hb():      return xmlrpc.client.ServerProxy(HEARTBEAT_URL)


class GatewayHandler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        pass  # Suppress default logging

    def _send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length))

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path   = parsed.path
        params = parse_qs(parsed.query)

        def p(key, default=""):
            return params.get(key, [default])[0]

        try:
            # ── Books ──────────────────────────────────────────────────────
            if path == "/api/books":
                result = get_lb().get_all_books(int(p("page", "1")), int(p("page_size", "10")))
                self._send_json(result)

            elif path == "/api/books/search":
                result = get_lb().search_books(p("q"), p("genre"), int(p("page", "1")), int(p("page_size", "10")))
                self._send_json(result)

            elif path.startswith("/api/books/"):
                book_id = int(path.split("/")[-1])
                result  = get_lb().get_book(book_id)
                self._send_json(result)

            # ── Users ──────────────────────────────────────────────────────
            elif path == "/api/users":
                result = get_user().get_all_users()
                self._send_json(result)

            elif path.startswith("/api/users/"):
                user_id = int(path.split("/")[-1])
                result  = get_user().get_user(user_id)
                self._send_json(result)

            # ── Borrow ─────────────────────────────────────────────────────
            elif path == "/api/borrows":
                result = get_borrow().get_all_borrows()
                self._send_json(result)

            elif path == "/api/reservations/all":
                result = get_borrow().get_all_reservations()
                self._send_json(result)

            elif path.startswith("/api/borrows/history/"):
                user_id = int(path.split("/")[-1])
                result  = get_borrow().get_borrow_history(user_id)
                self._send_json(result)

            elif path.startswith("/api/borrows/active/"):
                user_id = int(path.split("/")[-1])
                result  = get_borrow().get_active_borrows(user_id)
                self._send_json(result)

            elif path.startswith("/api/reservations/"):
                user_id = int(path.split("/")[-1])
                result  = get_borrow().get_reservations(user_id)
                self._send_json(result)

            # ── Notifications ──────────────────────────────────────────────
            elif path.startswith("/api/notifications/"):
                user_id = int(path.split("/")[-1])
                result  = get_notif().get_user_notifications(user_id)
                self._send_json(result)

            # ── System ─────────────────────────────────────────────────────
            elif path == "/api/heartbeat":
                result = get_hb().get_all_statuses()
                self._send_json(result)

            elif path == "/api/logs":
                limit   = int(p("limit", "50"))
                service = p("service")
                level   = p("level")
                result  = get_hb().get_logs(limit, service, level)
                self._send_json(result)

            elif path == "/api/circuit-breakers":
                result = get_lb().get_circuit_breaker_status()
                self._send_json(result)

            else:
                self._send_json({"status": "error", "message": "Not found"}, 404)

        except Exception as e:
            self._send_json({"status": "error", "message": str(e)}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        path   = parsed.path
        body   = self._read_json()

        try:
            # ── Auth ───────────────────────────────────────────────────────
            if path == "/api/login":
                try:
                    result = get_user().login(body["username"], body["password"])
                    if result is None:
                        self._send_json({"status": "error", "message": "No response from UserService"})
                    else:
                        self._send_json(result)
                except Exception as e:
                    self._send_json({"status": "error", "message": str(e)})

            elif path == "/api/register":
                result = get_user().register(
                    body["username"], body["password"],
                    body["email"],   body["full_name"]
                )
                self._send_json(result)

            # ── Books ──────────────────────────────────────────────────────
            elif path == "/api/books":
                result = get_lb().add_book(
                    body["isbn"],        body["title"],
                    body["author"],      body.get("genre", ""),
                    body.get("publisher", ""), int(body.get("publish_year", 0)),
                    int(body["total_copies"]), body.get("description", "")
                )
                self._send_json(result)

            elif path.startswith("/api/books/") and path.endswith("/update"):
                book_id = int(path.split("/")[3])
                result  = get_lb().update_book(
                    book_id,
                    body["title"],       body["author"],
                    body.get("genre", ""), body.get("publisher", ""),
                    int(body.get("publish_year", 0)),
                    int(body["total_copies"]), body.get("description", "")
                )
                self._send_json(result)

            elif path.startswith("/api/books/") and path.endswith("/delete"):
                book_id = int(path.split("/")[3])
                result  = get_lb().delete_book(book_id)
                self._send_json(result)

            # ── Borrow / Return / Reserve ──────────────────────────────────
            elif path == "/api/borrow":
                result = get_borrow().borrow_book(
                    int(body["user_id"]), int(body["book_id"])
                )
                self._send_json(result)
                

            elif path == "/api/return":
                result = get_borrow().return_book(
                    int(body["user_id"]), int(body["book_id"])
                )
                self._send_json(result)

            elif path == "/api/reserve":
                result = get_borrow().reserve_book(
                    int(body["user_id"]), int(body["book_id"])
                )
                self._send_json(result)

            elif path == "/api/reserve/cancel":
                result = get_borrow().cancel_reservation(
                    int(body["user_id"]), int(body["book_id"])
                )
                self._send_json(result)

            # ── User Management (Admin) ────────────────────────────────────
            elif path.startswith("/api/users/") and path.endswith("/toggle"):
                user_id = int(path.split("/")[3])
                result  = get_user().set_user_active(
                    user_id, bool(body["is_active"])
                )
                self._send_json(result)

            elif path.startswith("/api/users/") and path.endswith("/delete"):
                user_id = int(path.split("/")[3])
                result  = get_user().delete_user(user_id)
                self._send_json(result)

            else:
                self._send_json({"status": "error", "message": "Not found"}, 404)

        except Exception as e:
            self._send_json({"status": "error", "message": str(e)}, 500)


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    pass


if __name__ == "__main__":
    server = ThreadedHTTPServer(("0.0.0.0", PORT), GatewayHandler)
    print(f"[Gateway] Listening on port {PORT}...")
    print(f"[Gateway] Frontend should connect to http://localhost:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[Gateway] Shutting down.")