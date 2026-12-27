"""SQLite ledger with atomic page commit and immutable plan. No external storage."""
from contextlib import contextmanager
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from evidence import validate, key, normalize_ingest_date
from .models import Plan, canonical_json, fingerprint

def utcnow():
    return datetime.now(timezone.utc).isoformat()
SCHEMA = 1
DDL = '\nCREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, plan TEXT NOT NULL, plan_hash TEXT NOT NULL, created TEXT NOT NULL);\nCREATE TABLE IF NOT EXISTS jobs(run TEXT NOT NULL, id TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL, next_page INTEGER NOT NULL, reason TEXT, PRIMARY KEY(run,id), FOREIGN KEY(run) REFERENCES runs(id));\nCREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY AUTOINCREMENT,run TEXT NOT NULL, job TEXT NOT NULL,page INTEGER NOT NULL,at TEXT NOT NULL,status TEXT NOT NULL,http INTEGER,reason TEXT,retry_after TEXT,FOREIGN KEY(run,job) REFERENCES jobs(run,id));\nCREATE TABLE IF NOT EXISTS pages(run TEXT NOT NULL,job TEXT NOT NULL,page INTEGER NOT NULL,at TEXT NOT NULL,status TEXT NOT NULL,reported INTEGER,counter TEXT,raw_count INTEGER,accepted INTEGER,rejected INTEGER,new_count INTEGER,signature TEXT,reason TEXT,PRIMARY KEY(run,job,page),FOREIGN KEY(run,job) REFERENCES jobs(run,id));\nCREATE TABLE IF NOT EXISTS records(run TEXT NOT NULL, identity TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(run,identity),FOREIGN KEY(run) REFERENCES runs(id));\nCREATE TABLE IF NOT EXISTS observations(run TEXT NOT NULL,job TEXT NOT NULL,page INTEGER NOT NULL,identity TEXT NOT NULL,payload TEXT NOT NULL, PRIMARY KEY(run,job,page,identity),FOREIGN KEY(run,identity) REFERENCES records(run,identity),FOREIGN KEY(run,job) REFERENCES jobs(run,id));\n'

class Ledger:

    def __init__(self, path, *, readonly=False):
        from . import secure_io
        if str(path) != ':memory:':
            path=secure_io.checked(path)
            with secure_io.directory(path.parent) as fd:
                for suffix in ('','-wal','-shm','-journal'):
                    secure_io.regular(fd,path.name+suffix)
        if readonly:
            self.db=sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)
            self.db.row_factory=sqlite3.Row
            return
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA busy_timeout=10000')
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, SCHEMA):
            self.db.close()
            raise ValueError('unsupported database schema')
        self.db.executescript(DDL)
        self.db.execute(f'PRAGMA user_version={SCHEMA}')
        self.db.commit()

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    @contextmanager
    def tx(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def init(self, plan: Plan):
        p = plan.as_dict()
        digest = fingerprint(p)
        with self.tx():
            existing = self.db.execute('SELECT plan_hash FROM runs WHERE id=?', (plan.run_id,)).fetchone()
            if existing:
                if existing[0] != digest:
                    raise ValueError('run plan differs; choose new run_id')
                return
            self.db.execute('INSERT INTO runs VALUES (?,?,?,?)', (plan.run_id, canonical_json(p), digest, utcnow()))
            self.db.executemany("INSERT INTO jobs VALUES (?,?,?,'pending',1,NULL)", [(plan.run_id, j.id, j.source) for j in plan.jobs])

    def plan(self, run):
        r = self.db.execute('SELECT plan FROM runs WHERE id=?', (run,)).fetchone()
        if not r:
            raise ValueError('unknown run')
        return Plan.load(json.loads(r[0]))

    def job(self, run, id):
        row = self.db.execute('SELECT * FROM jobs WHERE run=? AND id=?', (run, id)).fetchone()
        if row is None:
            raise ValueError('unknown job')
        return dict(row)

    def attempt(self, run, job, page, result):
        with self.tx():
            self.db.execute('INSERT INTO attempts(run,job,page,at,status,http,reason,retry_after) VALUES(?,?,?,?,?,?,?,?)', (run, job, page, utcnow(), result.status, result.http_status, result.reason, result.retry_after))

    def fail(self, run, job, page, status, reason):
        with self.tx():
            self.db.execute('INSERT INTO pages(run,job,page,at,status,reason) VALUES(?,?,?,?,?,?)\n                ON CONFLICT(run,job,page) DO UPDATE SET at=excluded.at,status=excluded.status,reason=excluded.reason', (run, job, page, utcnow(), status, reason))
            self.db.execute('UPDATE jobs SET status=?,reason=? WHERE run=? AND id=?', (status, reason, run, job))

    def retry_source(self, run, source):
        """Retry only unavailable jobs; never retry access-blocked jobs automatically."""
        with self.tx():
            cur = self.db.execute("UPDATE jobs SET status='pending',reason=NULL WHERE run=? AND source=? AND status='unavailable'", (run, source))
            return cur.rowcount

    def commit_page(self, run, job, page, result, max_pages):
        entries = {}
        bad = 0
        by_id = {}
        for original in result.rows:
            row=normalize_ingest_date(original)
            if validate(row):
                bad += 1
                continue
            identity = fingerprint(key(row))
            eid = row['evidence_id']
            if eid in by_id and by_id[eid] != identity:
                bad += 1
                continue
            by_id[eid] = identity
            if identity in entries:
                continue
            entries[identity] = row
        sign = fingerprint(sorted(entries))
        with self.tx():
            current = self.job(run, job)
            if current['next_page'] != page or current['status'] != 'pending':
                raise ValueError('stale page or job checkpoint')
            prior = self.db.execute("SELECT 1 FROM pages WHERE run=? AND job=? AND signature=? AND status='read'", (run, job, sign)).fetchone()
            new = 0
            for identity, row in entries.items():
                cur = self.db.execute('INSERT OR IGNORE INTO records VALUES (?,?,?)', (run, identity, canonical_json(row)))
                new += cur.rowcount
                self.db.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?)', (run, job, page, identity, canonical_json(row)))
            stop = bool(prior) or not entries or page >= max_pages
            reason = 'repeated_page' if prior else 'no_usable_text' if not entries else 'requested_page_limit' if stop else None
            if bad and (not entries):
                reason = 'all_rows_rejected'
            previous_bad = self.db.execute('SELECT COALESCE(SUM(rejected),0) FROM pages WHERE run=? AND job=? AND page<?', (run, job, page)).fetchone()[0]
            status = 'sample_complete' if stop and entries and (not bad) and (not previous_bad) else 'partial' if stop else 'pending'
            self.db.execute('INSERT INTO pages VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)\n            ON CONFLICT(run,job,page) DO UPDATE SET at=excluded.at,status=excluded.status,reported=excluded.reported,\n            counter=excluded.counter,raw_count=excluded.raw_count,accepted=excluded.accepted,rejected=excluded.rejected,\n            new_count=excluded.new_count,signature=excluded.signature,reason=excluded.reason', (run, job, page, utcnow(), 'read', result.reported_count, result.counter_type, result.raw_count, len(entries), bad, new, sign, reason))
            self.db.execute('UPDATE jobs SET next_page=?,status=?,reason=? WHERE run=? AND id=?', (page + 1, status, reason, run, job))
            return status

    def rows(self, run):
        self.plan(run)
        return [json.loads(r[0]) for r in self.db.execute('SELECT payload FROM records WHERE run=? ORDER BY identity', (run,))]

    def status(self, run):
        plan = self.plan(run)

        def many(query):
            return [dict(r) for r in self.db.execute(query, (run,))]
        return {'run_id': run, 'objective': plan.objective, 'market': plan.market, 'jobs': many('SELECT * FROM jobs WHERE run=? ORDER BY id'), 'pages': many('SELECT * FROM pages WHERE run=? ORDER BY job,page'), 'attempts': many('SELECT * FROM attempts WHERE run=? ORDER BY id'), 'unique_records': self.db.execute('SELECT COUNT(*) FROM records WHERE run=?', (run,)).fetchone()[0], 'note': 'Sample coverage only. No site-wide or sales claim.'}
