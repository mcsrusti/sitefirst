"""CLI helpers for creating the first admin account and optional test accounts."""

from __future__ import annotations

import argparse
import getpass
import sys

from config import USER_ROLES
from database import db, init_db, query_one, utcnow
from services.auth import hash_password


def create_user(email: str, full_name: str, role: str, password: str, phone: str = "") -> int:
    init_db()
    email = email.strip().lower()
    if role not in USER_ROLES:
        raise ValueError(f"Role must be one of: {', '.join(USER_ROLES)}")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    with db() as conn:
        existing = query_one(conn, "SELECT id FROM users WHERE LOWER(email) = ?", (email,))
        if existing:
            conn.execute(
                """
                UPDATE users
                SET name = ?, full_name = ?, phone = ?, password_hash = ?, role = ?, account_status = 'active', updated_at = ?
                WHERE id = ?
                """,
                (full_name, full_name, phone, hash_password(password), role, utcnow(), existing["id"]),
            )
            return existing["id"]
        cur = conn.execute(
            """
            INSERT INTO users (name, full_name, email, phone, password_hash, role, account_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (full_name, full_name, email, phone, hash_password(password), role, utcnow()),
        )
        uid = cur.lastrowid
        conn.execute("UPDATE users SET worker_code = printf('SF-%04d', id) WHERE id = ?", (uid,))
        return uid


def main() -> int:
    parser = argparse.ArgumentParser(description="SITEFIRST management CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    adm = sub.add_parser("create-admin", help="Create or update the initial administrator account")
    adm.add_argument("--email", required=True)
    adm.add_argument("--name", required=True)
    adm.add_argument("--phone", default="")
    adm.add_argument("--password", help="If omitted, prompts securely")

    usr = sub.add_parser("create-user", help="Create or update any user account")
    usr.add_argument("--email", required=True)
    usr.add_argument("--name", required=True)
    usr.add_argument("--role", choices=USER_ROLES, required=True)
    usr.add_argument("--phone", default="")
    usr.add_argument("--password", help="If omitted, prompts securely")

    args = parser.parse_args()
    password = args.password or getpass.getpass("Password (min 8 chars): ")
    role = "admin" if args.cmd == "create-admin" else args.role
    uid = create_user(args.email, args.name, role, password, args.phone)
    print(f"Saved {role} account #{uid} ({args.email}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
