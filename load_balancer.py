#!/usr/bin/env python3
"""
load_balancer.py - Round-Robin Load Balancer for BookService instances.
Single entry point on port 8000.
Distributes requests across BookService instances on 8001 and 8002.
Run:
    python load_balancer.py
Listens on port 8000
"""

import json
import threading
import xmlrpc.server
import xmlrpc.client
from socketserver import ThreadingMixIn
from datetime import datetime
import mysql.connector
from config import MASTER_DB, SLAVE_DB
# ── Configuration ─────────────────────────────────────────────────────────────

SERVICE_NAME = "LoadBalancer"
PORT         = 8000
BOOK_SERVICES = [
    "http://localhost:8001",
    "http://localhost:8002",
]
TIMEOUT = 3  # seconds
# ─────────────────────────────────────────────────────────────────────────────


# ── Circuit Breaker ───────────────────────────────────────────────────────────
class CircuitBreaker:
    CLOSED    = "CLOSED"
    OPEN      = "OPEN"
    HALF_OPEN = "HALF_OPEN"

    def __init__(self, name, failure_threshold=3, recovery_timeout=15):
        self.name              = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout  = recovery_timeout
        self.state             = self.CLOSED
        self.failure_count     = 0
        self.last_failure_time = None
        self._lock             = threading.Lock()

    def call(self, func, *args, **kwargs):
        with self._lock:
            if self.state == self.OPEN:
                elapsed = (datetime.now() - self.last_failure_time).total_seconds()
                if elapsed >= self.recovery_timeout:
                    self.state = self.HALF_OPEN
                    print(f"[CircuitBreaker:{self.name}] → HALF_OPEN")
                else:
                    raise Exception(f"Circuit breaker OPEN for {self.name}")

        try:
            result = func(*args, **kwargs)
            with self._lock:
                if self.state == self.HALF_OPEN:
                    self.state         = self.CLOSED
                    self.failure_count = 0
                    print(f"[CircuitBreaker:{self.name}] → CLOSED (recovered)")
            return result

        except Exception as e:
            with self._lock:
                self.failure_count    += 1
                self.last_failure_time = datetime.now()
                if self.failure_count >= self.failure_threshold:
                    self.state = self.OPEN
                    print(f"[CircuitBreaker:{self.name}] → OPEN (failures={self.failure_count})")
            raise e

    def get_state(self):
        return self.state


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


# ── Load Balancer ─────────────────────────────────────────────────────────────
class LoadBalancer:
    def __init__(self):
        self._index    = 0
        self._lock     = threading.Lock()
        self._breakers = {
            url: CircuitBreaker(url) for url in BOOK_SERVICES
        }
        print(f"[{SERVICE_NAME}] Starting on port {PORT}")
        print(f"[{SERVICE_NAME}] Balancing across: {BOOK_SERVICES}")

    def _next_service(self):
        """Round-robin selection skipping OPEN circuit breakers."""
        with self._lock:
            total = len(BOOK_SERVICES)
            for _ in range(total):
                url = BOOK_SERVICES[self._index % total]
                self._index += 1
                if self._breakers[url].get_state() != CircuitBreaker.OPEN:
                    return url
            return None  # all services down

    def _call(self, url, method, *args):
        def rpc_call():
            proxy = xmlrpc.client.ServerProxy(url)
            proxy._ServerProxy__transport.timeout = TIMEOUT
            return getattr(proxy, method)(*args)

        return self._breakers[url].call(rpc_call)

    def _route(self, method, *args):
        url = self._next_service()
        if url is None:
            log_to_db("ERROR", "All BookService instances are DOWN")
            return {"status": "error", "message": "All BookService instances are unavailable"}

        try:
            result = self._call(url, method, *args)
            print(f"[{SERVICE_NAME}] {method} → {url} ✓")
            return result
        except Exception as e:
            log_to_db("WARNING", f"BookService at {url} failed: {e}")
            # Try the other instance
            fallback = self._next_service()
            if fallback and fallback != url:
                try:
                    result = self._call(fallback, method, *args)
                    print(f"[{SERVICE_NAME}] {method} → {fallback} ✓ (fallback)")
                    return result
                except Exception as e2:
                    log_to_db("ERROR", f"Fallback also failed: {e2}")

            return {"status": "error", "message": "BookService unavailable. Please try again later."}

    # ── Proxied BookService Methods ───────────────────────────────────────────
    def search_books(self, keyword, genre="", page=1, page_size=10):
        return self._route("search_books", keyword, genre, page, page_size)

    def get_book(self, book_id):
        return self._route("get_book", book_id)

    def get_all_books(self, page=1, page_size=10):
        return self._route("get_all_books", page, page_size)

    def add_book(self, isbn, title, author, genre, publisher,
                 publish_year, total_copies, description=""):
        return self._route("add_book", isbn, title, author, genre,
                           publisher, publish_year, total_copies, description)

    def update_book(self, book_id, title, author, genre,
                    publisher, publish_year, total_copies, description=""):
        return self._route("update_book", book_id, title, author, genre,
                           publisher, publish_year, total_copies, description)

    def delete_book(self, book_id):
        return self._route("delete_book", book_id)

    def invalidate_cache(self):
        return self._route("invalidate_cache")

    # ── Circuit Breaker Status ────────────────────────────────────────────────
    def get_circuit_breaker_status(self):
        return {
            "status": "ok",
            "data": [
                {
                    "service": url,
                    "state":   self._breakers[url].get_state(),
                    "failures": self._breakers[url].failure_count
                }
                for url in BOOK_SERVICES
            ]
        }

    # ── Health Check ──────────────────────────────────────────────────────────
    def ping(self):
        return {"status": "ok", "service": SERVICE_NAME, "port": PORT}


# ── Threading XML-RPC Server ──────────────────────────────────────────────────
class ThreadedXMLRPCServer(ThreadingMixIn, xmlrpc.server.SimpleXMLRPCServer):
    pass


def run_server():
    balancer = LoadBalancer()
    server   = ThreadedXMLRPCServer(
        ("0.0.0.0", PORT),
        allow_none=True,
        logRequests=False
    )
    server.register_instance(balancer)
    server.register_introspection_functions()

    log_to_db("INFO", f"LoadBalancer started on port {PORT}")
    print(f"[{SERVICE_NAME}] Listening on port {PORT}... (Ctrl+C to stop)")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\n[{SERVICE_NAME}] Shutting down.")
        log_to_db("INFO", "LoadBalancer stopped")


if __name__ == "__main__":
    run_server()