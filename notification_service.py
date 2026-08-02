#!/usr/bin/env python3
"""
notification_service.py - XML-RPC Notification Service
Maintains waiting list and notifies users when books become available.
Run:
    python notification_service.py
Listens on port 8005
"""

import json
import threading
import xmlrpc.server
from socketserver import ThreadingMixIn
from datetime import datetime
import mysql.connector
from config import MASTER_DB, SLAVE_DB
# ── Configuration ─────────────────────────────────────────────────────────────

SERVICE_NAME = "NotificationService"
PORT = 8005
# ─────────────────────────────────────────────────────────────────────────────


# ── DB Helpers ────────────────────────────────────────────────────────────────
def get_master_conn():
    return mysql.connector.connect(**MASTER_DB)

def get_slave_conn():
    return mysql.connector.connect(**SLAVE_DB)

def log_to_db(level, message, metadata=None):
    try:
        conn = get_master_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO system_logs (service, level, message, metadata) VALUES (%s,%s,%s,%s)",
            (SERVICE_NAME, level, message, json.dumps(metadata) if metadata else None)
        )
        conn.commit()
        cur.close()
        conn.close()
    except Exception:
        pass


# ── Notification Service ──────────────────────────────────────────────────────
class NotificationService:
    def __init__(self):
        # In-memory notification log (cross-process via XML-RPC)
        self._notifications = []
        self._lock = threading.Lock()
        print(f"[{SERVICE_NAME}] Starting on port {PORT}")

    # ── Notify Waiting Users (called by BorrowService on return) ─────────────
    def notify_waiting_users(self, book_id, book_title):
        try:
            conn = get_master_conn()
            cur = conn.cursor()

            # Get all waiting reservations for this book ordered by time
            cur.execute("""
                SELECT r.id, r.user_id, u.username, u.email, u.full_name
                FROM reservations r
                JOIN users u ON r.user_id = u.id
                WHERE r.book_id = %s AND r.status = 'waiting'
                ORDER BY r.reserved_at ASC
            """, (book_id,))

            waiting = cur.fetchall()

            if not waiting:
                cur.close()
                conn.close()
                return {"status": "ok", "message": "No waiting users", "notified": 0}

            notified = 0
            for reservation_id, user_id, username, email, full_name in waiting:
                # Mark as notified
                cur.execute("""
                    UPDATE reservations
                    SET status = 'notified', notified_at = NOW()
                    WHERE id = %s
                """, (reservation_id,))

                # Store notification in memory
                notification = {
                    "user_id": user_id,
                    "username": username,
                    "email": email,
                    "full_name": full_name,
                    "book_id": book_id,
                    "book_title": book_title,
                    "message": f"Good news {full_name}! '{book_title}' is now available. Please borrow it soon!",
                    "timestamp": str(datetime.now())
                }

                with self._lock:
                    self._notifications.append(notification)

                log_to_db("INFO",
                    f"Notification sent to {username} for book '{book_title}'",
                    {"user_id": user_id, "book_id": book_id}
                )
                notified += 1

            conn.commit()
            cur.close()
            conn.close()

            return {
                "status": "ok",
                "notified": notified,
                "message": f"Notified {notified} waiting user(s) for '{book_title}'"
            }

        except Exception as e:
            log_to_db("ERROR", f"notify_waiting_users error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Get Notifications for a User ──────────────────────────────────────────
    def get_user_notifications(self, user_id):
        try:
            with self._lock:
                user_notifs = [
                    n for n in self._notifications
                    if n["user_id"] == user_id
                ]
            return {"status": "ok", "data": user_notifs}

        except Exception as e:
            return {"status": "error", "message": str(e)}

    # ── Get All Notifications (Admin) ─────────────────────────────────────────
    def get_all_notifications(self):
        try:
            with self._lock:
                all_notifs = list(self._notifications)
            return {"status": "ok", "data": all_notifs}

        except Exception as e:
            return {"status": "error", "message": str(e)}

    # ── Get Waiting List for a Book ───────────────────────────────────────────
    def get_waiting_list(self, book_id):
        try:
            conn = get_slave_conn()
            cur = conn.cursor()
            cur.execute("""
                SELECT r.id, r.user_id, u.username, u.full_name,
                       r.reserved_at, r.status
                FROM reservations r
                JOIN users u ON r.user_id = u.id
                WHERE r.book_id = %s AND r.status IN ('waiting', 'notified')
                ORDER BY r.reserved_at ASC
            """, (book_id,))

            cols = [d[0] for d in cur.description]
            rows = []
            for row in cur.fetchall():
                d = dict(zip(cols, row))
                if isinstance(d.get("reserved_at"), datetime):
                    d["reserved_at"] = str(d["reserved_at"])
                rows.append(d)

            cur.close()
            conn.close()
            return {"status": "ok", "data": rows}

        except Exception as e:
            log_to_db("ERROR", f"get_waiting_list error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Clear Notifications for User ──────────────────────────────────────────
    def clear_user_notifications(self, user_id):
        try:
            with self._lock:
                self._notifications = [
                    n for n in self._notifications
                    if n["user_id"] != user_id
                ]
            return {"status": "ok", "message": "Notifications cleared"}

        except Exception as e:
            return {"status": "error", "message": str(e)}

    # ── Health Check ──────────────────────────────────────────────────────────
    def ping(self):
        return {"status": "ok", "service": SERVICE_NAME, "port": PORT}


# ── Threading XML-RPC Server ──────────────────────────────────────────────────
class ThreadedXMLRPCServer(ThreadingMixIn, xmlrpc.server.SimpleXMLRPCServer):
    pass


def run_server():
    service = NotificationService()
    server = ThreadedXMLRPCServer(
        ("0.0.0.0", PORT),
        allow_none=True,
        logRequests=False
    )
    server.register_instance(service)
    server.register_introspection_functions()

    log_to_db("INFO", f"NotificationService started on port {PORT}")
    print(f"[{SERVICE_NAME}] Listening on port {PORT}... (Ctrl+C to stop)")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\n[{SERVICE_NAME}] Shutting down.")
        log_to_db("INFO", f"NotificationService stopped on port {PORT}")


if __name__ == "__main__":
    run_server()