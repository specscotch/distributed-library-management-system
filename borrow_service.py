#!/usr/bin/env python3
"""
borrow_service.py - XML-RPC Borrow Service
Handles borrow, return, reserve operations with DB-level locking.
Run:
    python borrow_service.py
Listens on port 8004
"""

import json
import xmlrpc.server
import xmlrpc.client
from socketserver import ThreadingMixIn
from datetime import datetime, timedelta
import mysql.connector
from config import MASTER_DB, SLAVE_DB
# ── Configuration ─────────────────────────────────────────────────────────────

SERVICE_NAME  = "BorrowService"
PORT          = 8004
BORROW_DAYS   = 14
NOTIFICATION_SERVICE_URL = "http://localhost:8005"
BOOK_SERVICE_URLS = [
    "http://localhost:8001",
    "http://localhost:8002"
]
# ─────────────────────────────────────────────────────────────────────────────


# ── DB Helpers ────────────────────────────────────────────────────────────────
def get_master_conn():
    return mysql.connector.connect(**MASTER_DB)

def get_slave_conn():
    return mysql.connector.connect(**SLAVE_DB)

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

def row_to_dict(cursor, row):
    cols = [d[0] for d in cursor.description]
    return dict(zip(cols, [
        str(v) if isinstance(v, datetime) else v
        for v in row
    ]))

def invalidate_book_cache():
    """Tell both BookService instances to clear their cache."""
    for url in BOOK_SERVICE_URLS:
        try:
            proxy = xmlrpc.client.ServerProxy(url)
            proxy.invalidate_cache()
        except Exception:
            pass


# ── Borrow Service ────────────────────────────────────────────────────────────
class BorrowService:
    def __init__(self):
        print(f"[{SERVICE_NAME}] Starting on port {PORT}")

    # ── Borrow Book ───────────────────────────────────────────────────────────
    def borrow_book(self, user_id, book_id):
        conn = get_master_conn()
        try:
            cur = conn.cursor()
            conn.start_transaction()

            # Lock the book row — prevents race conditions
            cur.execute(
                "SELECT id, title, available_copies FROM books WHERE id = %s FOR UPDATE",
                (book_id,)
            )
            book = cur.fetchone()

            if not book:
                conn.rollback()
                return {"status": "error", "message": "Book not found"}

            book_id_db, title, available = book

            if available <= 0:
                conn.rollback()
                log_to_db("INFO", f"Borrow failed - no copies: book_id={book_id}")
                return {
                    "status": "error",
                    "message": f"No copies available for '{title}'. Consider reserving it."
                }

            # Check if user already has this book borrowed
            cur.execute("""
                SELECT id FROM borrow_records
                WHERE user_id = %s AND book_id = %s AND status = 'borrowed'
            """, (user_id, book_id))
            if cur.fetchone():
                conn.rollback()
                return {"status": "error", "message": "You already have this book borrowed"}

            # Decrement available copies
            cur.execute(
                "UPDATE books SET available_copies = available_copies - 1 WHERE id = %s",
                (book_id,)
            )

            # Create borrow record
            due_date = datetime.now() + timedelta(days=BORROW_DAYS)
            cur.execute("""
                INSERT INTO borrow_records (user_id, book_id, due_date, status)
                VALUES (%s, %s, %s, 'borrowed')
            """, (user_id, book_id, due_date))

            record_id = cur.lastrowid
            conn.commit()
            cur.close()

            invalidate_book_cache()
            log_to_db("INFO", f"Book borrowed: user={user_id} book={book_id} record={record_id}")

            return {
                "status": "ok",
                "record_id": record_id,
                "due_date": str(due_date),
                "message": f"Successfully borrowed '{title}'. Due: {due_date.strftime('%Y-%m-%d')}"
            }

        except Exception as e:
            conn.rollback()
            log_to_db("ERROR", f"borrow_book error: {e}")
            return {"status": "error", "message": str(e)}
        finally:
            conn.close()

    # ── Return Book ───────────────────────────────────────────────────────────
    def return_book(self, user_id, book_id):
        conn = get_master_conn()
        try:
            cur = conn.cursor()
            conn.start_transaction()

            # Lock book row
            cur.execute(
                "SELECT id, title, available_copies, total_copies FROM books WHERE id = %s FOR UPDATE",
                (book_id,)
            )
            book = cur.fetchone()
            if not book:
                conn.rollback()
                return {"status": "error", "message": "Book not found"}

            book_id_db, title, available, total = book

            # Find active borrow record
            cur.execute("""
                SELECT id FROM borrow_records
                WHERE user_id = %s AND book_id = %s AND status = 'borrowed'
                ORDER BY borrowed_at DESC LIMIT 1
            """, (user_id, book_id))
            record = cur.fetchone()

            if not record:
                conn.rollback()
                return {"status": "error", "message": "No active borrow record found"}

            record_id = record[0]

            # Update borrow record
            cur.execute("""
                UPDATE borrow_records
                SET status = 'returned', returned_at = NOW()
                WHERE id = %s
            """, (record_id,))

            # Increment available copies
            cur.execute(
                "UPDATE books SET available_copies = available_copies + 1 WHERE id = %s",
                (book_id,)
            )

            conn.commit()
            cur.close()

            invalidate_book_cache()
            log_to_db("INFO", f"Book returned: user={user_id} book={book_id}")

            # Notify waiting users via NotificationService
            try:
                notif = xmlrpc.client.ServerProxy(NOTIFICATION_SERVICE_URL)
                notif.notify_waiting_users(book_id, title)
            except Exception:
                pass

            return {
                "status": "ok",
                "message": f"Successfully returned '{title}'. Thank you!"
            }

        except Exception as e:
            conn.rollback()
            log_to_db("ERROR", f"return_book error: {e}")
            return {"status": "error", "message": str(e)}
        finally:
            conn.close()

    # ── Reserve Book ──────────────────────────────────────────────────────────
    def reserve_book(self, user_id, book_id):
        try:
            conn = get_master_conn()
            cur  = conn.cursor()

            # Check book exists
            cur.execute("SELECT title, available_copies FROM books WHERE id = %s", (book_id,))
            book = cur.fetchone()
            if not book:
                return {"status": "error", "message": "Book not found"}

            title, available = book

            if available > 0:
                return {
                    "status": "error",
                    "message": f"'{title}' is available! You can borrow it directly."
                }

            # Check already reserved
            cur.execute("""
                SELECT id FROM reservations
                WHERE user_id = %s AND book_id = %s AND status = 'waiting'
            """, (user_id, book_id))
            if cur.fetchone():
                return {"status": "error", "message": "You already have a reservation for this book"}

            cur.execute("""
                INSERT INTO reservations (user_id, book_id, status)
                VALUES (%s, %s, 'waiting')
            """, (user_id, book_id))
            conn.commit()
            reservation_id = cur.lastrowid
            cur.close()
            conn.close()

            log_to_db("INFO", f"Book reserved: user={user_id} book={book_id}")
            return {
                "status": "ok",
                "reservation_id": reservation_id,
                "message": f"Reserved '{title}'. You'll be notified when it's available."
            }

        except Exception as e:
            log_to_db("ERROR", f"reserve_book error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Get Borrowing History ─────────────────────────────────────────────────
    def get_borrow_history(self, user_id):
        try:
            conn = get_slave_conn()
            cur  = conn.cursor()
            cur.execute("""
                SELECT br.id, br.book_id, b.title, b.author,
                       br.borrowed_at, br.due_date, br.returned_at, br.status
                FROM borrow_records br
                JOIN books b ON br.book_id = b.id
                WHERE br.user_id = %s
                ORDER BY br.borrowed_at DESC
            """, (user_id,))
            rows = [row_to_dict(cur, r) for r in cur.fetchall()]
            cur.close()
            conn.close()
            return {"status": "ok", "data": rows}

        except Exception as e:
            log_to_db("ERROR", f"get_borrow_history error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Get Active Borrows ────────────────────────────────────────────────────
    def get_active_borrows(self, user_id):
        try:
            conn = get_slave_conn()
            cur  = conn.cursor()
            cur.execute("""
                SELECT br.id, br.book_id, b.title, b.author,
                       br.borrowed_at, br.due_date, br.status
                FROM borrow_records br
                JOIN books b ON br.book_id = b.id
                WHERE br.user_id = %s AND br.status = 'borrowed'
                ORDER BY br.due_date ASC
            """, (user_id,))
            rows = [row_to_dict(cur, r) for r in cur.fetchall()]
            cur.close()
            conn.close()
            return {"status": "ok", "data": rows}

        except Exception as e:
            log_to_db("ERROR", f"get_active_borrows error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Get User Reservations ─────────────────────────────────────────────────
    def get_reservations(self, user_id):
        try:
            conn = get_slave_conn()
            cur  = conn.cursor()
            cur.execute("""
                SELECT r.id, r.book_id, b.title, b.author,
                       r.reserved_at, r.status
                FROM reservations r
                JOIN books b ON r.book_id = b.id
                WHERE r.user_id = %s
                ORDER BY r.reserved_at DESC
            """, (user_id,))
            rows = [row_to_dict(cur, r) for r in cur.fetchall()]
            cur.close()
            conn.close()
            return {"status": "ok", "data": rows}

        except Exception as e:
            log_to_db("ERROR", f"get_reservations error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Cancel Reservation ────────────────────────────────────────────────────
    def cancel_reservation(self, user_id, book_id):
        try:
            conn = get_master_conn()
            cur  = conn.cursor()
            cur.execute("""
                UPDATE reservations SET status = 'cancelled'
                WHERE user_id = %s AND book_id = %s AND status = 'waiting'
            """, (user_id, book_id))
            conn.commit()
            affected = cur.rowcount
            cur.close()
            conn.close()

            if affected == 0:
                return {"status": "error", "message": "No active reservation found"}

            log_to_db("INFO", f"Reservation cancelled: user={user_id} book={book_id}")
            return {"status": "ok", "message": "Reservation cancelled successfully"}

        except Exception as e:
            log_to_db("ERROR", f"cancel_reservation error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Get All Borrows (Admin) ───────────────────────────────────────────────
    def get_all_borrows(self):
        try:
            conn = get_slave_conn()
            cur  = conn.cursor()
            cur.execute("""
                SELECT br.id, br.user_id, u.username, br.book_id,
                       b.title, br.borrowed_at, br.due_date,
                       br.returned_at, br.status
                FROM borrow_records br
                JOIN users u ON br.user_id = u.id
                JOIN books b ON br.book_id = b.id
                ORDER BY br.borrowed_at DESC
                LIMIT 100
            """)
            rows = [row_to_dict(cur, r) for r in cur.fetchall()]
            cur.close()
            conn.close()
            return {"status": "ok", "data": rows}

        except Exception as e:
            log_to_db("ERROR", f"get_all_borrows error: {e}")
            return {"status": "error", "message": str(e)}
    
    def get_all_reservations(self):
        try:
            conn = get_slave_conn()
            cur  = conn.cursor()
            cur.execute("""
                    SELECT r.id, r.user_id, u.username, r.book_id,
                            b.title, b.genre, r.reserved_at, r.status
                    FROM reservations r
                    JOIN users u ON r.user_id = u.id
                    JOIN books b ON r.book_id = b.id
                    ORDER BY r.reserved_at DESC
            """)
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
            log_to_db("ERROR", f"get_all_reservations error: {e}")
            return {"status": "error", "message": str(e)}
    # ── Health Check ──────────────────────────────────────────────────────────
    def ping(self):
        return {"status": "ok", "service": SERVICE_NAME, "port": PORT}


# ── Threading XML-RPC Server ──────────────────────────────────────────────────
class ThreadedXMLRPCServer(ThreadingMixIn, xmlrpc.server.SimpleXMLRPCServer):
    pass


def run_server():
    service = BorrowService()
    server  = ThreadedXMLRPCServer(
        ("0.0.0.0", PORT),
        allow_none=True,
        logRequests=False
    )
    server.register_instance(service)
    server.register_introspection_functions()

    log_to_db("INFO", f"BorrowService started on port {PORT}")
    print(f"[{SERVICE_NAME}] Listening on port {PORT}... (Ctrl+C to stop)")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\n[{SERVICE_NAME}] Shutting down.")
        log_to_db("INFO", f"BorrowService stopped on port {PORT}")


if __name__ == "__main__":
    run_server()