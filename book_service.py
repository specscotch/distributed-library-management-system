#!/usr/bin/env python3
"""
book_service.py - XML-RPC Book Service
Run two instances:
    python book_service.py 8001
    python book_service.py 8002
"""

import sys
import time
import threading
import hashlib
import json
import xmlrpc.server
import mysql.connector
from datetime import datetime
from socketserver import ThreadingMixIn
from config import MASTER_DB, SLAVE_DB
# ── Configuration ────────────────────────────────────────────────────────────
CACHE_TTL = 60  # seconds
# ─────────────────────────────────────────────────────────────────────────────


# ── TTL Cache ─────────────────────────────────────────────────────────────────
class TTLCache:
    def __init__(self, ttl=CACHE_TTL):
        self._store = {}
        self._lock = threading.Lock()
        self._ttl = ttl

    def _make_key(self, query, params):
        raw = json.dumps({"q": query, "p": params}, sort_keys=True)
        return hashlib.md5(raw.encode()).hexdigest()

    def get(self, query, params):
        key = self._make_key(query, params)
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None, False
            if time.time() - entry["ts"] > self._ttl:
                del self._store[key]
                return None, False
            return entry["data"], True

    def set(self, query, params, data):
        key = self._make_key(query, params)
        with self._lock:
            self._store[key] = {"data": data, "ts": time.time()}

    def invalidate_all(self):
        with self._lock:
            self._store.clear()


# ── DB Helpers ────────────────────────────────────────────────────────────────
def get_master_conn():
    return mysql.connector.connect(**MASTER_DB)

def get_slave_conn():
    return mysql.connector.connect(**SLAVE_DB)

def log_to_db(service, level, message, metadata=None):
    try:
        conn = get_master_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO system_logs (service, level, message, metadata) VALUES (%s, %s, %s, %s)",
            (service, level, message, json.dumps(metadata) if metadata else None)
        )
        conn.commit()
        cur.close()
        conn.close()
    except Exception:
        pass


# ── Book Service ──────────────────────────────────────────────────────────────
class BookService:
    def __init__(self, port):
        self.port = port
        self.service_name = f"BookService-{port}"
        self.cache = TTLCache(ttl=CACHE_TTL)
        print(f"[{self.service_name}] Starting on port {port}")

    def _row_to_dict(self, cursor, row):
        cols = [d[0] for d in cursor.description]
        return dict(zip(cols, [
            str(v) if isinstance(v, datetime) else v
            for v in row
        ]))

    # ── Search Books (reads from SLAVE, cached) ──────────────────────────────
    def search_books(self, keyword, genre="", page=1, page_size=10):
        try:
            cached, hit = self.cache.get("search", [keyword, genre, page, page_size])
            if hit:
                print(f"[{self.service_name}] CACHE HIT  → '{keyword}'")
                log_to_db(self.service_name, "DEBUG", f"Cache HIT for search: {keyword}")
                return {"status": "ok", "source": "cache", "data": cached}

            print(f"[{self.service_name}] CACHE MISS → '{keyword}' (querying slave)")
            log_to_db(self.service_name, "DEBUG", f"Cache MISS for search: {keyword}")

            conn = get_slave_conn()
            cur = conn.cursor()
            offset = (page - 1) * page_size
            like = f"%{keyword}%"

            if genre:
                cur.execute("""
                    SELECT * FROM books
                    WHERE (title LIKE %s OR author LIKE %s OR isbn LIKE %s)
                    AND genre = %s
                    LIMIT %s OFFSET %s
                """, (like, like, like, genre, page_size, offset))
            else:
                cur.execute("""
                    SELECT * FROM books
                    WHERE title LIKE %s OR author LIKE %s OR isbn LIKE %s
                    LIMIT %s OFFSET %s
                """, (like, like, like, page_size, offset))

            rows_raw = cur.fetchall()
            cols = [d[0] for d in cur.description] if cur.description else []
            cur.close()
            conn.close()

            rows = [dict(zip(cols, [
                str(v) if isinstance(v, datetime) else v for v in r
            ])) for r in rows_raw]

            self.cache.set("search", [keyword, genre, page, page_size], rows)
            return {"status": "ok", "source": "db", "data": rows}

        except Exception as e:
            log_to_db(self.service_name, "ERROR", f"search_books error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Get Single Book (reads from SLAVE, cached) ───────────────────────────
    def get_book(self, book_id):
        try:
            cached, hit = self.cache.get("get_book", [book_id])
            if hit:
                   return {"status": "ok", "source": "cache", "data": cached}

            conn = get_slave_conn()
            cur = conn.cursor()
            cur.execute("SELECT * FROM books WHERE id = %s", (book_id,))
            row = cur.fetchone()
            # Save cols BEFORE closing cursor
            cols = [d[0] for d in cur.description] if cur.description else []
            cur.close()
            conn.close()

            if not row:
              return {"status": "error", "message": "Book not found"}

            data = dict(zip(cols, [
                 str(v) if isinstance(v, datetime) else v
                    for v in row
            ]))
            self.cache.set("get_book", [book_id], data)
            return {"status": "ok", "source": "db", "data": data}

        except Exception as e:
            log_to_db(self.service_name, "ERROR", f"get_book error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Get All Books (reads from SLAVE) ─────────────────────────────────────
    def get_all_books(self, page=1, page_size=10):
        try:
            cached, hit = self.cache.get("all_books", [page, page_size])
            if hit:
                return {"status": "ok", "source": "cache", "data": cached}

            conn = get_slave_conn()
            cur = conn.cursor()
            offset = (page - 1) * page_size
            cur.execute("SELECT * FROM books LIMIT %s OFFSET %s", (page_size, offset))

            rows_raw = cur.fetchall()
            cols = [d[0] for d in cur.description] if cur.description else []
            cur.close()
            conn.close()

            rows = [dict(zip(cols, [
                str(v) if isinstance(v, datetime) else v for v in r
            ])) for r in rows_raw]

            self.cache.set("all_books", [page, page_size], rows)
            return {"status": "ok", "source": "db", "data": rows}

        except Exception as e:
            log_to_db(self.service_name, "ERROR", f"get_all_books error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Add Book (writes to MASTER) ───────────────────────────────────────────
    def add_book(self, isbn, title, author, genre, publisher, 
                 publish_year, total_copies, description=""):
        try:
            conn = get_master_conn()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO books 
                (isbn, title, author, genre, publisher, publish_year, 
                 total_copies, available_copies, description)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (isbn, title, author, genre, publisher, publish_year,
                  total_copies, total_copies, description))
            conn.commit()
            book_id = cur.lastrowid
            cur.close()
            conn.close()

            self.cache.invalidate_all()
            log_to_db(self.service_name, "INFO", f"Book added: {title} (id={book_id})")
            return {"status": "ok", "book_id": book_id}

        except Exception as e:
            log_to_db(self.service_name, "ERROR", f"add_book error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Update Book (writes to MASTER) ────────────────────────────────────────
    def update_book(self, book_id, title, author, genre, 
                    publisher, publish_year, total_copies, description=""):
        try:
            conn = get_master_conn()
            cur = conn.cursor()
            cur.execute("""
                UPDATE books SET title=%s, author=%s, genre=%s,
                publisher=%s, publish_year=%s, total_copies=%s, description=%s
                WHERE id=%s
            """, (title, author, genre, publisher, publish_year,
                  total_copies, description, book_id))
            conn.commit()
            affected = cur.rowcount
            cur.close()
            conn.close()

            self.cache.invalidate_all()
            log_to_db(self.service_name, "INFO", f"Book updated: id={book_id}")
            return {"status": "ok", "affected": affected}

        except Exception as e:
            log_to_db(self.service_name, "ERROR", f"update_book error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Delete Book (writes to MASTER) ────────────────────────────────────────
    def delete_book(self, book_id):
        try:
            conn = get_master_conn()
            cur = conn.cursor()
            cur.execute("DELETE FROM books WHERE id = %s", (book_id,))
            conn.commit()
            affected = cur.rowcount
            cur.close()
            conn.close()

            self.cache.invalidate_all()
            log_to_db(self.service_name, "INFO", f"Book deleted: id={book_id}")
            return {"status": "ok", "affected": affected}

        except Exception as e:
            log_to_db(self.service_name, "ERROR", f"delete_book error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Invalidate Cache (called by BorrowService on borrow/return) ───────────
    def invalidate_cache(self):
        self.cache.invalidate_all()
        return {"status": "ok", "message": "Cache invalidated"}

    # ── Health Check ──────────────────────────────────────────────────────────
    def ping(self):
        return {"status": "ok", "service": self.service_name, "port": self.port}


# ── Threading XML-RPC Server ──────────────────────────────────────────────────


class ThreadedXMLRPCServer(
    ThreadingMixIn,
    xmlrpc.server.SimpleXMLRPCServer
):
    pass


def run_server(port):
    service = BookService(port)
    server = ThreadedXMLRPCServer(
        ("0.0.0.0", port),
        allow_none=True,
        logRequests=False
    )
    server.register_instance(service)
    server.register_introspection_functions()

    log_to_db(f"BookService-{port}", "INFO", f"BookService started on port {port}")
    print(f"[BookService-{port}] Listening on port {port}... (Ctrl+C to stop)")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\n[BookService-{port}] Shutting down.")
        log_to_db(f"BookService-{port}", "INFO", f"BookService stopped on port {port}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python book_service.py <port>")
        print("  e.g: python book_service.py 8001")
        sys.exit(1)

    port = int(sys.argv[1])
    if port not in (8001, 8002):
        print("Port must be 8001 or 8002")
        sys.exit(1)

    run_server(port)