from contextlib import closing
import re
import sqlite3

import bcrypt
from werkzeug.security import check_password_hash, generate_password_hash

import db
from modules.utils import is_valid_password


def needs_setup():
    with closing(db.get_db_connection()) as conn:
        return conn.execute("SELECT 1 FROM account LIMIT 1").fetchone() is None


def legacy_password():
    with closing(db.get_db_connection()) as conn:
        row = conn.execute("SELECT config_value FROM system_config WHERE config_key='admin_password'").fetchone()
        return row[0] if row else None


def create(username, password, *, owner=False, previous=""):
    if not re.fullmatch(r"[\w.@-]{1,64}", username):
        raise ValueError("아이디는 공백 없이 문자, 숫자, 밑줄, 점, @, -로 1~64자까지 입력하세요.")
    validation = is_valid_password(password)
    if not validation.success:
        raise ValueError(validation.detail)
    if owner:
        old = legacy_password()
        if old is not None and not bcrypt.checkpw(previous.encode(), old.encode()):
            raise ValueError("기존 관리 비밀번호를 확인하세요.")
    password_hash = generate_password_hash(password)
    with closing(db.get_db_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        empty = conn.execute("SELECT 1 FROM account LIMIT 1").fetchone() is None
        if empty != owner:
            raise ValueError("최초 설정 상태가 변경되었습니다. 다시 로그인하세요.")
        try:
            cur = conn.execute("INSERT INTO account (username, password_hash, is_owner) VALUES (?, ?, ?)",
                               (username, password_hash, owner))
        except sqlite3.IntegrityError:
            raise ValueError("이미 사용 중인 아이디입니다.") from None
        if owner:
            conn.execute("DELETE FROM system_config WHERE config_key='admin_password'")
        return cur.lastrowid


def authenticate(username, password):
    with closing(db.get_db_connection()) as conn:
        row = conn.execute("SELECT id, password_hash FROM account WHERE username=?", (username,)).fetchone()
    if row and check_password_hash(row["password_hash"], password):
        return row["id"]


def list_accounts():
    with closing(db.get_db_connection()) as conn:
        return conn.execute("SELECT username, is_owner, created_at FROM account ORDER BY id").fetchall()


def change_password(account_id, current, password):
    with closing(db.get_db_connection()) as conn, conn:
        row = conn.execute("SELECT password_hash FROM account WHERE id=?", (account_id,)).fetchone()
        if not row or not check_password_hash(row[0], current):
            return False
        updated = conn.execute("UPDATE account SET password_hash=? WHERE id=? AND password_hash=?",
                               (generate_password_hash(password), account_id, row[0]))
        if not updated.rowcount:
            return False
        conn.execute("UPDATE login_session SET status='inactive' WHERE account_id=? AND status='active'",
                     (account_id,))
        return True
