import json, sqlite3, threading, time
from contextlib import contextmanager

from . import policy

SCHEMA = """
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  recipient TEXT NOT NULL,
  amount_cents INTEGER NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('reserved','executed')),
  intent_id INTEGER);
CREATE TABLE IF NOT EXISTS intents(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  recipient TEXT NOT NULL,
  amount_cents INTEGER NOT NULL,
  max_uses INTEGER NOT NULL CHECK(max_uses >= 1));
CREATE TABLE IF NOT EXISTS decisions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL, session TEXT, tool TEXT, args TEXT,
  verdict TEXT, rule TEXT, reason TEXT);
CREATE INDEX IF NOT EXISTS payments_ts ON payments(ts);
"""

class PolicyStore:
    def __init__(self, path=":memory:", clock=time.time, reservation_ttl=120):
        self.clock = clock
        self.reservation_ttl = reservation_ttl
        self._lock = threading.Lock()
        # autocommit mode (isolation_level=None): we issue BEGIN/COMMIT ourselves
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.executescript(SCHEMA)
        self._bound = False

    @contextmanager
    def _tx(self):
        with self._lock:                                  # one thread at a time on this connection
            self._db.execute("BEGIN IMMEDIATE")           # take the write lock now (cross-process safe)
            try:
                yield self._db
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def bind_intents(self, intents):
        """Called once by the host app before the agent starts. Never fed from tool output."""
        with self._tx() as db:
            if self._bound:
                raise RuntimeError("intents are already bound to this store")
            for it in intents:
                db.execute("INSERT INTO intents(recipient, amount_cents, max_uses) VALUES (?,?,?)",
                           (it.recipient, it.cents, it.max_uses))
            self._bound = True

    def _intents(self, db):
        if not self._bound:
            return None                     # unbound: rule skipped. NOT the same as []
        rows = db.execute(
            "SELECT i.id, i.recipient, i.amount_cents, i.max_uses - COUNT(p.id)"
            " FROM intents i LEFT JOIN payments p ON p.intent_id = i.id GROUP BY i.id").fetchall()
        return [policy.IntentState(*r) for r in rows]

    def _recent(self, db, now):
        rows = db.execute("SELECT ts, recipient, amount_cents FROM payments WHERE ts > ?",
                          (now - 86400,)).fetchall()
        return [policy.Payment(*r) for r in rows]

    def _expire_stale(self, db, now):
        rows = db.execute("SELECT id, recipient, amount_cents FROM payments"
                      " WHERE status='reserved' AND ts < ?",
                      (now - self.reservation_ttl,)).fetchall()
        for rid, recipient, cents in rows:
            db.execute("DELETE FROM payments WHERE id=?", (rid,))
            db.execute("INSERT INTO decisions(ts, session, tool, args, verdict, rule, reason)"
                        " VALUES (?,?,?,?,?,?,?)",
                        (now, None, "send_payment",
                        json.dumps({"recipient": recipient, "cents": cents}),
                        "release", "reservation_expired", f"reservation {rid} was never committed"))

    def _log(self, db, session, tool, args, d):
        db.execute("INSERT INTO decisions(ts, session, tool, args, verdict, rule, reason)"
                   " VALUES (?,?,?,?,?,?,?)",
                   (self.clock(), session, tool, json.dumps(args, default=str),
                    d.verdict, d.rule, d.reason))

    def _reserve(self, db, d, now):
        cur = db.execute("INSERT INTO payments(ts, recipient, amount_cents, status, intent_id)"
                         " VALUES (?,?,?,'reserved',?)", (now, d.recipient, d.cents, d.intent_id))
        return cur.lastrowid

    def check_and_reserve(self, tool, args, session=None):
        """Decide and, if allowed to move money, hold the budget: one atomic step."""
        now = self.clock()
        with self._tx() as db:
            self._expire_stale(db, now)
            d = policy.evaluate(tool, args, self._recent(db, now), now,
                                intents=self._intents(db))
            self._log(db, session, tool, args, d)
            rid = (self._reserve(db, d, now)
                   if d.verdict == policy.ALLOW and d.cents is not None else None)
        return d, rid

    def reserve_approved(self, tool, args, session=None):
        """After a human says yes: re-run the hard rules against the current state, then reserve."""
        now = self.clock()
        with self._tx() as db:
            self._expire_stale(db, now)
            d = policy.evaluate(tool, args, self._recent(db, now), now, approved=True, intents=self._intents(db))
            self._log(db, session, tool, args, d)
            rid = (self._reserve(db, d, now)
                   if d.verdict == policy.ALLOW and d.cents is not None else None)
        return d, rid

    def commit(self, rid):
        with self._tx() as db:
            cur = db.execute("UPDATE payments SET status='executed' WHERE id=? AND status='reserved'", (rid,))
            return cur.rowcount == 1  # True if the reservation was still valid and is now committed

    def release(self, rid):
        with self._tx() as db:
            db.execute("DELETE FROM payments WHERE id=? AND status='reserved'", (rid,))

    # helpers for tests, seeding and the demo
    def add_executed(self, recipient, amount, age=0.0):
        with self._tx() as db:
            db.execute("INSERT INTO payments(ts, recipient, amount_cents, status)"
                       " VALUES (?,?,?,'executed')",
                       (self.clock() - age, recipient.strip().lower(), round(float(amount) * 100)))

    def exposure_cents(self):
        now = self.clock()
        with self._tx() as db:
            self._expire_stale(db, now)
            return db.execute(
                "SELECT COALESCE(SUM(amount_cents),0) "
                "FROM payments "
                "WHERE ts > ?",
                (now - 86400,)
            ).fetchone()[0]