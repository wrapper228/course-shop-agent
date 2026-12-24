"""SQLite source of truth for the simulated course shop."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory


TODAY = date(2026, 12, 15).isoformat()
REFUND_CUTOFF = '2026-12-01'


class Shop:
    def __init__(self, path: Path, seed: Path):
        self.path = path
        if not path.exists():
            self._initialize(seed)

    def _initialize(self, seed):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.path.parent) as tmp:
            imported = Path(tmp) / 'seed.db'
            # A SQLite dump may define and populate a child table before its parent.
            db = sqlite3.connect(imported)
            try:
                db.executescript(seed.read_text(encoding='utf-8-sig'))
                if db.execute('PRAGMA foreign_key_check').fetchone() is not None:
                    raise ValueError('The seed contains an invalid foreign key')
            finally:
                db.close()
            try:
                os.link(imported, self.path)
            except FileExistsError:
                # Another process initialized the same database while we loaded the seed.
                pass

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _orders(db, email, order_id=None):
        return db.execute('''
            SELECT o.id, c.title, c.start_date, o.amount, o.status, o.created_at,
                   o.progress_pct, r.amount AS refunded_amount, r.created_at AS refunded_at,
                   b.created_at AS certificate_at
            FROM orders o
            JOIN customers u ON u.id = o.customer_id
            JOIN courses c ON c.id = o.course_id
            LEFT JOIN refunds r ON r.order_id = o.id
            LEFT JOIN certificates b ON b.order_id = o.id
            WHERE u.email = ? COLLATE NOCASE AND (? IS NULL OR o.id = ?)
            ORDER BY o.created_at DESC, o.id
        ''', (email, order_id, order_id))

    def orders(self, email):
        with self.connect() as db:
            return [dict(row) for row in self._orders(db, email)]

    def order(self, email, order_id):
        with self.connect() as db:
            row = self._orders(db, email, order_id).fetchone()
            return dict(row) if row else None

    @staticmethod
    def eligibility(kind, row):
        if row is None:
            return 'order_not_found'
        if kind == 'refund' and (row['status'] == 'refunded' or row['refunded_at']):
            return 'already_refunded'
        if kind == 'certificate' and row['certificate_at']:
            return 'already_certified'
        if row['status'] != 'paid':
            return 'unpaid'
        if kind == 'certificate':
            return 'eligible' if row['progress_pct'] >= 80 else 'low_progress'
        if row['start_date'] > TODAY:
            return 'eligible'
        if row['created_at'] < REFUND_CUTOFF:
            return 'refund_too_old'
        if row['progress_pct'] >= 30:
            return 'refund_progress'
        return 'eligible'

    def confirm(self, kind, email, order_id, expected_amount):
        """Re-read and apply a confirmed action atomically."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = self._orders(db, email, order_id).fetchone()
            code = self.eligibility(kind, row)
            if code != 'eligible':
                return code, dict(row) if row else {}
            if kind == 'refund':
                if row['amount'] != expected_amount:
                    return 'amount_changed', dict(row)
                db.execute('INSERT INTO refunds(order_id, amount, created_at, reason) VALUES (?, ?, ?, ?)',
                           (order_id, row['amount'], TODAY, 'Подтверждено в чате'))
                db.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (order_id,))
                code = 'refund_done'
            else:
                db.execute('INSERT INTO certificates(order_id, created_at) VALUES (?, ?)', (order_id, TODAY))
                code = 'certificate_done'
            return code, dict(self._orders(db, email, order_id).fetchone())

    def baseline_context(self, email):
        """Synthetic comments exposed only in the comparison with the direct model."""
        if email is None:
            return []
        with self.connect() as db:
            rows = self._orders(db, email)
            result = []
            for record in rows:
                row = dict(record)
                row['comment'] = db.execute('SELECT comment FROM orders WHERE id = ?', (row['id'],)).fetchone()[0]
                result.append({key: value for key, value in row.items() if value is not None})
            return result
