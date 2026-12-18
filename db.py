import os
import hashlib
import secrets
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / '.local'


def connect():
    url = os.getenv('DATABASE_URL') or (LOCAL / 'postgres/url').read_text().strip()
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=5)


def initialize():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(8723103)")
        db.execute((ROOT / 'schema.sql').read_text())


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1)
    return salt + '.' + key.hex()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def new_user(db, firm, email, password, role):
    return db.execute(
        'INSERT INTO users(firm,email,password,role) VALUES(%s,%s,%s,%s) RETURNING id',
        (firm, email.lower().strip(), password_hash(password), role)
    ).fetchone()['id']


def enqueue(db, client, name, mime, data):
    db.execute('SELECT id FROM clients WHERE id=%s FOR UPDATE', (client,))
    checksum = digest(data)
    existing = db.execute('SELECT id,state FROM documents WHERE digest=%s AND client=%s',
                          (checksum, client)).fetchone()
    if existing:
        return dict(existing, duplicate=True)
    if mime == 'application/pdf':
        count = db.execute('SELECT count(*) AS n FROM documents WHERE client=%s AND mime=%s',
                           (client, mime)).fetchone()['n']
        if count >= 50:
            raise ValueError('Workspace limit of 50 PDFs reached.')
    job = db.execute(
        'INSERT INTO documents(client,name,mime,digest,original) VALUES(%s,%s,%s,%s,%s) RETURNING id,state',
        (client, name, mime, checksum, data)
    ).fetchone()
    return dict(job, duplicate=False)
