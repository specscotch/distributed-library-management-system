#!/usr/bin/env python3
"""
user_service.py - XML-RPC User Service
Run:
    python user_service.py
Listens on port 8003
"""

import sys
import json
import hashlib
import threading
import xmlrpc.server
from socketserver import ThreadingMixIn
from datetime import datetime
import mysql.connector
from config import MASTER_DB, SLAVE_DB
# ── Configuration ─────────────────────────────────────────────────────────────

SERVICE_NAME = "UserService"
PORT = 8003
# ─────────────────────────────────────────────────────────────────────────────


# ── DB Helpers ────────────────────────────────────────────────────────────────
def get_master_conn():
    return mysql.connector.connect(**MASTER_DB)

def get_slave_conn():
    return mysql.connector.connect(**SLAVE_DB)

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def log_to_db(level, message, metadata=None):
    try:
        conn = get_master_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO system_logs (service, level, message, metadata) VALUES (%s, %s, %s, %s)",
            (SERVICE_NAME, level, message, json.dumps(metadata) if metadata else None)
        )
        conn.commit()
        cur.close()
        conn.close()
    except Exception:
        pass


# ── User Service ──────────────────────────────────────────────────────────────
class UserService:
    def __init__(self):
        print(f"[{SERVICE_NAME}] Starting on port {PORT}")

    def _row_to_dict(self, cursor, row):
        if cursor.description is None:
            return {}
        cols = [d[0] for d in cursor.description]
        return dict(zip(cols, [
            str(v) if isinstance(v, datetime) else v
            for v in row
        ]))

    # ── Login ──────────────────────────────────────────
    def login(self, username, password):
        try:
            conn = get_slave_conn()
            cur = conn.cursor()
            cur.execute(
                "SELECT * FROM users WHERE username = %s AND is_active = 1",
                (username,)
            )
            row = cur.fetchone()
            # Save column names BEFORE closing cursor
            cols = [d[0] for d in cur.description] if cur.description else []
            cur.close()
            conn.close()

            if not row:
                log_to_db("WARNING", f"Login failed - user not found: {username}")
                return {"status": "error", "message": "Invalid username or password"}

            # Build dict manually using saved cols
            user = dict(zip(cols, [
                str(v) if isinstance(v, datetime) else v
                for v in row
            ]))

            if user["password_hash"] != hash_password(password):
                log_to_db("WARNING", f"Login failed - wrong password: {username}")
                return {"status": "error", "message": "Invalid username or password"}

            user.pop("password_hash", None)
            log_to_db("INFO", f"User logged in: {username}")
            return {"status": "ok", "user": user}

        except Exception as e:
            log_to_db("ERROR", f"login error: {e}")
            return {"status": "error", "message": str(e)}




    # ── Register ──────────────────────────────────────────────────────────────
    def register(self, username, password, email, full_name):
        try:
            conn = get_master_conn()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO users (username, password_hash, email, full_name, role)
                VALUES (%s, %s, %s, %s, 'user')
            """, (username, hash_password(password), email, full_name))
            conn.commit()
            user_id = cur.lastrowid
            cur.close()
            conn.close()

            log_to_db("INFO", f"New user registered: {username} (id={user_id})")
            return {"status": "ok", "user_id": user_id}

        except mysql.connector.IntegrityError as e:
            return {"status": "error", "message": "Username or email already exists"}
        except Exception as e:
            log_to_db("ERROR", f"register error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Get User Profile ──────────────────────────────────────────────────────
    def get_user(self, user_id):
        try:
            conn = get_slave_conn()
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
            row = cur.fetchone()
            cur.close()
            conn.close()

            if not row:
                return {"status": "error", "message": "User not found"}

            user = self._row_to_dict(cur, row)
            user.pop("password_hash", None)
            return {"status": "ok", "user": user}

        except Exception as e:
            log_to_db("ERROR", f"get_user error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Get All Users (Admin) ─────────────────────────────────────────────────
    def get_all_users(self):
        try:
            conn = get_slave_conn()
            cur = conn.cursor()
            cur.execute("SELECT * FROM users ORDER BY created_at DESC")
            rows = [self._row_to_dict(cur, r) for r in cur.fetchall()]
            cur.close()
            conn.close()

            for u in rows:
                u.pop("password_hash", None)

            return {"status": "ok", "data": rows}

        except Exception as e:
            log_to_db("ERROR", f"get_all_users error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Activate / Deactivate User (Admin) ────────────────────────────────────
    def set_user_active(self, user_id, is_active):
        try:
            conn = get_master_conn()
            cur = conn.cursor()
            cur.execute(
                "UPDATE users SET is_active = %s WHERE id = %s",
                (1 if is_active else 0, user_id)
            )
            conn.commit()
            affected = cur.rowcount
            cur.close()
            conn.close()

            status = "activated" if is_active else "deactivated"
            log_to_db("INFO", f"User {status}: id={user_id}")
            return {"status": "ok", "affected": affected}

        except Exception as e:
            log_to_db("ERROR", f"set_user_active error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Delete User (Admin) ───────────────────────────────────────────────────
    def delete_user(self, user_id):
        try:
            conn = get_master_conn()
            cur = conn.cursor()
            cur.execute("DELETE FROM users WHERE id = %s AND role != 'admin'", (user_id,))
            conn.commit()
            affected = cur.rowcount
            cur.close()
            conn.close()

            log_to_db("INFO", f"User deleted: id={user_id}")
            return {"status": "ok", "affected": affected}

        except Exception as e:
            log_to_db("ERROR", f"delete_user error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Update User ───────────────────────────────────────────────────────────
    def update_user(self, user_id, email, full_name):
        try:
            conn = get_master_conn()
            cur = conn.cursor()
            cur.execute(
                "UPDATE users SET email = %s, full_name = %s WHERE id = %s",
                (email, full_name, user_id)
            )
            conn.commit()
            affected = cur.rowcount
            cur.close()
            conn.close()

            log_to_db("INFO", f"User updated: id={user_id}")
            return {"status": "ok", "affected": affected}

        except Exception as e:
            log_to_db("ERROR", f"update_user error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Change Password ───────────────────────────────────────────────────────
    def change_password(self, user_id, old_password, new_password):
        try:
            conn = get_master_conn()
            cur = conn.cursor()
            cur.execute(
                "SELECT password_hash FROM users WHERE id = %s",
                (user_id,)
            )
            row = cur.fetchone()
            if not row:
                return {"status": "error", "message": "User not found"}
            if row[0] != hash_password(old_password):
                return {"status": "error", "message": "Old password incorrect"}

            cur.execute(
                "UPDATE users SET password_hash = %s WHERE id = %s",
                (hash_password(new_password), user_id)
            )
            conn.commit()
            cur.close()
            conn.close()

            log_to_db("INFO", f"Password changed: id={user_id}")
            return {"status": "ok"}

        except Exception as e:
            log_to_db("ERROR", f"change_password error: {e}")
            return {"status": "error", "message": str(e)}

    # ── Health Check ──────────────────────────────────────────────────────────
    def ping(self):
        return {"status": "ok", "service": SERVICE_NAME, "port": PORT}


# ── Threading XML-RPC Server ──────────────────────────────────────────────────
class ThreadedXMLRPCServer(ThreadingMixIn, xmlrpc.server.SimpleXMLRPCServer):
    pass


def run_server():
    service = UserService()
    server = ThreadedXMLRPCServer(
        ("0.0.0.0", PORT),
        allow_none=True,
        logRequests=False
    )
    server.register_instance(service)
    server.register_introspection_functions()

    log_to_db("INFO", f"UserService started on port {PORT}")
    print(f"[{SERVICE_NAME}] Listening on port {PORT}... (Ctrl+C to stop)")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\n[{SERVICE_NAME}] Shutting down.")
        log_to_db("INFO", f"UserService stopped on port {PORT}")


if __name__ == "__main__":
    run_server()