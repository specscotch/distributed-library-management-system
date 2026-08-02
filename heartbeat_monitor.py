#!/usr/bin/env python3
"""
heartbeat_monitor.py - Monitors all services via periodic heartbeats.
Run:
    python heartbeat_monitor.py
Listens on port 8006
"""

import json
import time
import threading
import xmlrpc.server
import xmlrpc.client
from socketserver import ThreadingMixIn
from datetime import datetime
import mysql.connector
from config import MASTER_DB, SLAVE_DB
# ── Configuration ─────────────────────────────────────────────────────────────

SERVICE_NAME     = "HeartbeatMonitor"
PORT             = 8006
CHECK_INTERVAL   = 10   # seconds between health checks
TIMEOUT          = 3    # seconds before a service is considered down

SERVICES = {
    "BookService-1":      "http://localhost:8001",
    "BookService-2":      "http://localhost:8002",
    "UserService":        "http://localhost:8003",
    "BorrowService":      "http://localhost:8004",
    "NotificationService":"http://localhost:8005",
}
# ─────────────────────────────────────────────────────────────────────────────


# ── DB Helpers ────────────────────────────────────────────────────────────────
def get_master_conn():
    return mysql.connector.connect(**MASTER_DB)

def log_to_db(level, message, metadata=None):
    try:
        conn = get_master_conn()
        cur  = conn.cursor()
        cur.execute(
            "INSERT INTO system_logs (service, level, message, metadata) VALUES (%s,%s,%s,%s)",
            (SERVICE_NAME, level, message, json.dumps(metadata) if metadata else None)
        )
        conn.commit()
        cur.close()
        conn.close()
    except Exception:
        pass


# ── Heartbeat Monitor ─────────────────────────────────────────────────────────
class HeartbeatMonitor:
    def __init__(self):
        self._status = {name: "UNKNOWN" for name in SERVICES}
        self._last_seen = {name: None for name in SERVICES}
        self._lock = threading.Lock()
        print(f"[{SERVICE_NAME}] Starting on port {PORT}")
        # Start background checker
        t = threading.Thread(target=self._check_loop, daemon=True)
        t.start()

    def _check_service(self, name, url):
        try:
            proxy = xmlrpc.client.ServerProxy(url)
            proxy._ServerProxy__transport.timeout = TIMEOUT
            result = proxy.ping()
            if result.get("status") == "ok":
                return "UP"
            return "DOWN"
        except Exception:
            return "DOWN"

    def _check_loop(self):
        while True:
            for name, url in SERVICES.items():
                status = self._check_service(name, url)
                now    = datetime.now()

                with self._lock:
                    old_status = self._status.get(name)
                    self._status[name]    = status
                    self._last_seen[name] = str(now) if status == "UP" else self._last_seen[name]

                # Update DB
                try:
                    conn = get_master_conn()
                    cur  = conn.cursor()
                    cur.execute("""
                        INSERT INTO heartbeats (service_name, port, status, last_seen)
                        VALUES (%s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            status    = VALUES(status),
                            last_seen = IF(VALUES(status)='UP', NOW(), last_seen)
                    """, (name, int(url.split(":")[-1]), status, now))
                    conn.commit()
                    cur.close()
                    conn.close()
                except Exception:
                    pass

                # Log status changes
                if old_status != status:
                    level = "INFO" if status == "UP" else "WARNING"
                    log_to_db(level, f"{name} is now {status}", {"url": url})
                    print(f"[{SERVICE_NAME}] {name} → {status}")

            time.sleep(CHECK_INTERVAL)

    # ── Get All Service Statuses ──────────────────────────────────────────────
    def get_all_statuses(self):
        with self._lock:
            return {
                "status": "ok",
                "data": [
                    {
                        "service":   name,
                        "status":    self._status[name],
                        "last_seen": self._last_seen[name],
                        "url":       SERVICES[name]
                    }
                    for name in SERVICES
                ]
            }

    # ── Get Single Service Status ─────────────────────────────────────────────
    def get_service_status(self, service_name):
        with self._lock:
            if service_name not in self._status:
                return {"status": "error", "message": "Unknown service"}
            return {
                "status":      "ok",
                "service":     service_name,
                "health":      self._status[service_name],
                "last_seen":   self._last_seen[service_name]
            }

    # ── Get System Logs (Admin) ───────────────────────────────────────────────
    def get_logs(self, limit=50, service="", level=""):
        try:
            conn = get_master_conn()
            cur  = conn.cursor()

            query  = "SELECT * FROM system_logs WHERE 1=1"
            params = []

            if service:
                query += " AND service = %s"
                params.append(service)
            if level:
                query += " AND level = %s"
                params.append(level)

            query += " ORDER BY created_at DESC LIMIT %s"
            params.append(limit)

            cur.execute(query, params)
            cols = [d[0] for d in cur.description]
            rows = []
            for row in cur.fetchall():
                d = dict(zip(cols, row))
                if isinstance(d.get("created_at"), datetime):
                    d["created_at"] = str(d["created_at"])
                rows.append(d)

            cur.close()
            conn.close()
            return {"status": "ok", "data": rows}

        except Exception as e:
            return {"status": "error", "message": str(e)}

    # ── Health Check ──────────────────────────────────────────────────────────
    def ping(self):
        return {"status": "ok", "service": SERVICE_NAME, "port": PORT}


# ── Threading XML-RPC Server ──────────────────────────────────────────────────
class ThreadedXMLRPCServer(ThreadingMixIn, xmlrpc.server.SimpleXMLRPCServer):
    pass


def run_server():
    monitor = HeartbeatMonitor()
    server  = ThreadedXMLRPCServer(
        ("0.0.0.0", PORT),
        allow_none=True,
        logRequests=False
    )
    server.register_instance(monitor)
    server.register_introspection_functions()

    log_to_db("INFO", f"HeartbeatMonitor started on port {PORT}")
    print(f"[{SERVICE_NAME}] Listening on port {PORT}... (Ctrl+C to stop)")
    print(f"[{SERVICE_NAME}] Checking services every {CHECK_INTERVAL} seconds...")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\n[{SERVICE_NAME}] Shutting down.")
        log_to_db("INFO", "HeartbeatMonitor stopped")


if __name__ == "__main__":
    run_server()