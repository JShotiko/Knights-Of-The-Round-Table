from __future__ import annotations
import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    title TEXT,
    query TEXT NOT NULL,
    normalize_mode TEXT NOT NULL DEFAULT 'normalize',
    enabled_members TEXT NOT NULL,
    devils_advocate INTEGER NOT NULL DEFAULT 0,
    chair_model TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    stop_reason TEXT,
    total_rounds INTEGER NOT NULL DEFAULT 0,
    total_cost_usd REAL NOT NULL DEFAULT 0,
    cancelled INTEGER NOT NULL DEFAULT 0,
    roles TEXT NOT NULL DEFAULT '{}',
    temperatures TEXT NOT NULL DEFAULT '{}',
    synthesis_error TEXT NOT NULL DEFAULT '',  -- synthesis-task failure message; surfaces in the SPA banner
    -- Per-session overrides for council parameters. NULL = use global
    -- settings.council.* at runtime. Captured at session-create time so
    -- reruns reproduce the same conditions.
    max_rounds_override INTEGER,
    stagnation_threshold_override REAL,
    stagnation_patience_override INTEGER  -- consecutive stagnant rounds required to stop; default 1 (current behavior)
);
CREATE INDEX IF NOT EXISTS idx_sessions_created ON sessions(created_at DESC);

CREATE TABLE IF NOT EXISTS first_opinions (
    session_id TEXT NOT NULL,
    member_id TEXT NOT NULL,
    real_model TEXT NOT NULL,
    content TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (session_id, member_id),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS round_contributions (
    session_id TEXT NOT NULL,
    round_index INTEGER NOT NULL,
    member_id TEXT NOT NULL,
    real_model TEXT NOT NULL DEFAULT '',  -- mirror of member_map; needed for per-model spend
    label_this_round TEXT NOT NULL,
    position TEXT NOT NULL,
    agree_with_consensus INTEGER NOT NULL,
    dissent_reason TEXT,
    confidence INTEGER NOT NULL,
    citations TEXT NOT NULL,            -- JSON list
    pros TEXT NOT NULL DEFAULT '[]',    -- JSON list — reasons FOR this position
    cons TEXT NOT NULL DEFAULT '[]',    -- JSON list — acknowledged drawbacks / alternative strengths
    full_content TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (session_id, round_index, member_id),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_rc_session_round ON round_contributions(session_id, round_index);

CREATE TABLE IF NOT EXISTS label_maps (
    session_id TEXT NOT NULL,
    round_index INTEGER NOT NULL,
    mapping TEXT NOT NULL,              -- JSON: {member_id: label}
    PRIMARY KEY (session_id, round_index),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS synthesis (
    session_id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    dissent_summary TEXT NOT NULL,
    chair_model TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS session_files (
    session_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    original_name TEXT NOT NULL,
    mime TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    path TEXT NOT NULL,
    PRIMARY KEY (session_id, filename),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS memory_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_mc_status ON memory_candidates(status);

-- User-added clarifications inserted between debate rounds. Each row
-- captures the round it FIRST applies to; the runner carries forward all
-- earlier clarifications into every subsequent round's prompt.
CREATE TABLE IF NOT EXISTS session_clarifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    round_index INTEGER NOT NULL,       -- the FIRST round this applies to
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_clarif_session_round
    ON session_clarifications(session_id, round_index);

-- Out-of-band chair-LLM calls (currently: memory-suggest after a session
-- finalizes). Kept in its own table so spend_since / spend_per_model_since
-- can sum it alongside first_opinions / round_contributions / synthesis
-- without polluting their semantics.
CREATE TABLE IF NOT EXISTS auxiliary_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    kind TEXT NOT NULL,                 -- 'memory_suggest' | future: ...
    real_model TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_aux_session ON auxiliary_calls(session_id);

-- Per-image vision-pre-pass descriptions produced before round 0 when the
-- session has any image uploads (or PDF page images in normalize mode). The
-- runner injects these into every member's user prompt so text-only models
-- can debate visual content. `source` distinguishes uploads vs. PDF pages so
-- the UI can show "page 3 of doc.pdf" rather than an opaque index.
CREATE TABLE IF NOT EXISTS vision_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    source TEXT NOT NULL,
    summary TEXT NOT NULL,
    real_model TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_vision_session ON vision_summaries(session_id);
"""


_FTS5_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS sessions_fts USING fts5(
    session_id UNINDEXED,
    title,
    query,
    content,
    tokenize = 'porter unicode61'
);
"""


def _has_fts5() -> bool:
    """Detect whether the linked SQLite has FTS5 compiled in.

    Computed lazily on first call so tests that monkeypatch sqlite3 see the
    override (rather than baking the answer at import time).

    Cache hazard: `_FTS5_CACHED` is process-global. Once a single call
    succeeds, subsequent calls (in the same process) return the cached
    value even if a later test removes FTS5 support. Currently no test
    does that; if one is ever added, expose `_reset_fts5_cache()` for it.
    """
    global _FTS5_CACHED
    if _FTS5_CACHED is not None:
        return _FTS5_CACHED
    try:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE VIRTUAL TABLE _t USING fts5(x)")
            _FTS5_CACHED = True
        finally:
            conn.close()
    except sqlite3.OperationalError:
        _FTS5_CACHED = False
    return _FTS5_CACHED


_FTS5_CACHED: bool | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Session:
    id: str
    created_at: str
    query: str
    enabled_members: list[str]
    title: str = ""
    normalize_mode: str = "normalize"
    devils_advocate: bool = False
    chair_model: str = ""
    status: str = "running"
    stop_reason: str = ""
    total_rounds: int = 0
    total_cost_usd: float = 0.0
    cancelled: bool = False
    roles: dict[str, str] = field(default_factory=dict)
    temperatures: dict[str, float] = field(default_factory=dict)
    synthesis_error: str = ""  # populated by runner when synthesis fails
    # Per-session overrides. None = use global settings.council.* at runtime.
    max_rounds_override: int | None = None
    stagnation_threshold_override: float | None = None
    stagnation_patience_override: int | None = None
    # Per-session vision-pre-pass model override. Empty string = use the
    # global setting (which itself may be empty → auto-select from council).
    vision_model_override: str = ""

    @classmethod
    def new(cls, *, query: str, enabled_members: list[str], title: str = "") -> "Session":
        return cls(
            id=str(uuid.uuid4()),
            created_at=_now(),
            query=query,
            enabled_members=list(enabled_members),
            title=title or query[:80],
        )


@dataclass
class FirstOpinion:
    session_id: str
    member_id: str
    real_model: str
    content: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    created_at: str = field(default_factory=_now)


@dataclass
class RoundContribution:
    session_id: str
    round_index: int
    member_id: str
    label_this_round: str
    position: str
    agree_with_consensus: bool
    dissent_reason: str
    confidence: int
    citations: list[str]
    full_content: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    real_model: str = ""                       # populated by the runner; "" on legacy rows
    pros: list[str] = field(default_factory=list)  # reasons FOR the chosen position
    cons: list[str] = field(default_factory=list)  # acknowledged drawbacks / why alternatives could have won
    created_at: str = field(default_factory=_now)


@dataclass
class Synthesis:
    session_id: str
    content: str
    dissent_summary: str
    chair_model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    created_at: str = field(default_factory=_now)


@dataclass
class SessionFile:
    session_id: str
    filename: str           # sanitized name on disk
    original_name: str      # as uploaded
    mime: str
    size_bytes: int
    path: str               # path on disk


@dataclass
class MemoryCandidate:
    id: int
    session_id: str
    content: str
    status: str  # 'pending' | 'saved' | 'discarded'
    created_at: str


@dataclass
class VisionSummary:
    """A pre-pass description of an image attached to a session. Generated
    once before round 0 by a vision-capable model so every council member
    (including text-only locals) can debate the image content."""
    id: int
    session_id: str
    source: str          # 'upload:<filename>' | 'pdf-page:<filename>:<index>'
    summary: str
    real_model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    created_at: str


@dataclass
class SessionClarification:
    """A user-added clarification injected between rounds. `round_index` is
    the FIRST round this applies to; the runner carries it forward into
    every subsequent round."""
    id: int
    session_id: str
    round_index: int
    text: str
    created_at: str


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _conn(self):
        # WAL mode is sticky on the file — set it once via init_schema and
        # don't re-issue it per call. busy_timeout avoids SQLITE_BUSY when a
        # writer holds the lock under concurrent sessions; 5 s is generous
        # enough for typical row-write contention without hanging tests.
        conn = sqlite3.connect(self._path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # Columns added after the initial schema. CREATE TABLE IF NOT EXISTS only
    # protects table creation, not column shape — existing tables on a legacy
    # DB skip the new columns entirely. Each entry is (table, column, ddl).
    # Order matters only insofar as later entries can depend on earlier ones.
    _COLUMN_MIGRATIONS: list[tuple[str, str, str]] = [
        ("sessions", "roles", "TEXT NOT NULL DEFAULT '{}'"),
        ("sessions", "temperatures", "TEXT NOT NULL DEFAULT '{}'"),
        ("sessions", "synthesis_error", "TEXT NOT NULL DEFAULT ''"),
        ("sessions", "max_rounds_override", "INTEGER"),
        ("sessions", "stagnation_threshold_override", "REAL"),
        ("sessions", "stagnation_patience_override", "INTEGER"),
        ("sessions", "vision_model_override", "TEXT NOT NULL DEFAULT ''"),
        ("round_contributions", "real_model", "TEXT NOT NULL DEFAULT ''"),
        ("round_contributions", "pros", "TEXT NOT NULL DEFAULT '[]'"),
        ("round_contributions", "cons", "TEXT NOT NULL DEFAULT '[]'"),
    ]

    def _migrate(self, conn) -> None:
        """ALTER TABLE ADD COLUMN any post-initial-schema columns missing
        from a legacy DB. Idempotent on a fresh DB."""
        for table, column, ddl in self._COLUMN_MIGRATIONS:
            cols = {r["name"] for r in conn.execute(
                f"PRAGMA table_info({table})"
            ).fetchall()}
            if column not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")

    def init_schema(self) -> None:
        with self._conn() as c:
            # WAL is set once on file create; persists thereafter.
            c.execute("PRAGMA journal_mode=WAL;")
            c.executescript(SCHEMA)
            self._migrate(c)
            if _has_fts5():
                c.executescript(_FTS5_SCHEMA)

    def list_tables(self) -> list[str]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            return [r["name"] for r in rows]

    def create_session(self, s: Session) -> None:
        with self._conn() as c:
            c.execute(
                """INSERT INTO sessions
                (id, created_at, title, query, normalize_mode, enabled_members,
                 devils_advocate, chair_model, status, stop_reason, total_rounds,
                 total_cost_usd, cancelled, roles, temperatures,
                 max_rounds_override, stagnation_threshold_override,
                 stagnation_patience_override, vision_model_override)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    s.id, s.created_at, s.title, s.query, s.normalize_mode,
                    json.dumps(s.enabled_members),
                    int(s.devils_advocate), s.chair_model, s.status, s.stop_reason,
                    s.total_rounds, s.total_cost_usd, int(s.cancelled),
                    json.dumps(s.roles), json.dumps(s.temperatures),
                    s.max_rounds_override,
                    s.stagnation_threshold_override,
                    s.stagnation_patience_override,
                    s.vision_model_override,
                ),
            )

    @staticmethod
    def _session_from_row(row) -> Session:
        # roles/temperatures columns may be missing on legacy DBs that
        # were initialized before these columns existed; default to {}.
        try:
            roles = json.loads(row["roles"]) if row["roles"] else {}
        except (IndexError, KeyError):
            roles = {}
        try:
            temps_raw = json.loads(row["temperatures"]) if row["temperatures"] else {}
            temperatures = {k: float(v) for k, v in temps_raw.items()}
        except (IndexError, KeyError):
            temperatures = {}
        # The roles/temperatures/synthesis_error/*_override columns were
        # added after the initial schema. _migrate() guarantees they exist
        # on any DB that's been through init_schema(); the try/except below
        # is belt-and-braces against a Database constructed without
        # init_schema (e.g. a test that hand-crafts a connection).
        try:
            synthesis_error = row["synthesis_error"] or ""
        except (IndexError, KeyError):
            synthesis_error = ""
        try:
            max_rounds_override = row["max_rounds_override"]
        except (IndexError, KeyError):
            max_rounds_override = None
        try:
            stagnation_threshold_override = row["stagnation_threshold_override"]
        except (IndexError, KeyError):
            stagnation_threshold_override = None
        try:
            stagnation_patience_override = row["stagnation_patience_override"]
        except (IndexError, KeyError):
            stagnation_patience_override = None
        try:
            vision_model_override = row["vision_model_override"] or ""
        except (IndexError, KeyError):
            vision_model_override = ""
        return Session(
            id=row["id"],
            created_at=row["created_at"],
            query=row["query"],
            enabled_members=json.loads(row["enabled_members"]),
            title=row["title"] or "",
            normalize_mode=row["normalize_mode"],
            devils_advocate=bool(row["devils_advocate"]),
            chair_model=row["chair_model"] or "",
            status=row["status"],
            stop_reason=row["stop_reason"] or "",
            total_rounds=row["total_rounds"],
            total_cost_usd=row["total_cost_usd"],
            cancelled=bool(row["cancelled"]),
            roles=roles,
            temperatures=temperatures,
            synthesis_error=synthesis_error,
            max_rounds_override=max_rounds_override,
            stagnation_threshold_override=stagnation_threshold_override,
            stagnation_patience_override=stagnation_patience_override,
            vision_model_override=vision_model_override,
        )

    def get_session(self, session_id: str) -> Session | None:
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM sessions WHERE id=?", (session_id,)
            ).fetchone()
            if row is None:
                return None
            return self._session_from_row(row)

    def list_recent_sessions(self, limit: int = 20) -> list[Session]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM sessions ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._session_from_row(r) for r in rows]

    def index_session_search(self, session_id: str) -> None:
        """Upsert the FTS5 entry for a session: aggregates title, query,
        and the concatenated first_opinions.content + synthesis.content.
        No-op when FTS5 isn't available."""
        if not _has_fts5():
            return
        with self._conn() as conn:
            row = conn.execute(
                "SELECT title, query FROM sessions WHERE id=?", (session_id,),
            ).fetchone()
            if row is None:
                return
            opinions_content = " ".join(
                r["content"] for r in conn.execute(
                    "SELECT content FROM first_opinions WHERE session_id=?",
                    (session_id,),
                ).fetchall()
            )
            syn_row = conn.execute(
                "SELECT content FROM synthesis WHERE session_id=?", (session_id,),
            ).fetchone()
            syn_content = syn_row["content"] if syn_row else ""
            full_content = opinions_content + " " + syn_content
            # Delete + insert (upsert).
            conn.execute("DELETE FROM sessions_fts WHERE session_id=?", (session_id,))
            conn.execute(
                "INSERT INTO sessions_fts (session_id, title, query, content) VALUES (?,?,?,?)",
                (session_id, row["title"] or "", row["query"], full_content),
            )

    def search_sessions(self, query: str, *, limit: int = 50) -> list[Session]:
        """FTS5 search if available, else LIKE fallback. Returns full Session
        objects ordered by relevance (FTS5) or recency (LIKE)."""
        if not query.strip():
            return self.list_recent_sessions(limit=limit)
        if _has_fts5():
            with self._conn() as conn:
                # Quote the query as a phrase to escape FTS5 syntax in user input.
                phrase = '"' + query.replace('"', '""') + '"'
                try:
                    rows = conn.execute(
                        """SELECT s.* FROM sessions_fts f
                           JOIN sessions s ON s.id = f.session_id
                           WHERE sessions_fts MATCH ?
                           ORDER BY f.rank LIMIT ?""",
                        (phrase, limit),
                    ).fetchall()
                except sqlite3.OperationalError:
                    return []
            return [self._session_from_row(r) for r in rows]
        # LIKE fallback.
        like = f"%{query}%"
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT * FROM sessions
                   WHERE title LIKE ? OR query LIKE ?
                   ORDER BY created_at DESC LIMIT ?""",
                (like, like, limit),
            ).fetchall()
        return [self._session_from_row(r) for r in rows]

    def save_first_opinion(self, op: FirstOpinion) -> None:
        with self._conn() as c:
            c.execute(
                """INSERT INTO first_opinions
                (session_id, member_id, real_model, content, tokens_in,
                 tokens_out, cost_usd, created_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                (
                    op.session_id, op.member_id, op.real_model, op.content,
                    op.tokens_in, op.tokens_out, op.cost_usd, op.created_at,
                ),
            )

    def list_first_opinions(self, session_id: str) -> list[FirstOpinion]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM first_opinions WHERE session_id=? ORDER BY created_at",
                (session_id,),
            ).fetchall()
        return [
            FirstOpinion(
                session_id=r["session_id"],
                member_id=r["member_id"],
                real_model=r["real_model"],
                content=r["content"],
                tokens_in=r["tokens_in"],
                tokens_out=r["tokens_out"],
                cost_usd=r["cost_usd"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def set_session_status(
        self,
        session_id: str,
        *,
        status: str,
        stop_reason: str = "",
        total_cost_usd: float = 0.0,
    ) -> None:
        with self._conn() as c:
            c.execute(
                """UPDATE sessions
                   SET status=?, stop_reason=?, total_cost_usd=?
                   WHERE id=?""",
                (status, stop_reason, total_cost_usd, session_id),
            )

    def mark_running_interrupted(
        self,
        session_id: str | None = None,
        *,
        status: str = "failed",
        stop_reason: str = "interrupted (server restarted)",
    ) -> int:
        """End sessions stuck in 'running' with no live runner (server killed
        mid-debate). All of them by default, or just `session_id`. Leaves
        total_cost_usd untouched. Returns how many rows changed."""
        sql = "UPDATE sessions SET status=?, stop_reason=? WHERE status='running'"
        params: tuple = (status, stop_reason)
        if session_id is not None:
            sql += " AND id=?"
            params += (session_id,)
        with self._conn() as c:
            return c.execute(sql, params).rowcount

    def set_synthesis_error(self, session_id: str, message: str) -> None:
        """Persist a synthesis-failure message so the SPA can re-render the
        banner when the user reopens a finished session."""
        with self._conn() as c:
            c.execute(
                "UPDATE sessions SET synthesis_error=? WHERE id=?",
                (message, session_id),
            )

    def save_round_contribution(self, c: "RoundContribution") -> None:
        with self._conn() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO round_contributions
                (session_id, round_index, member_id, real_model, label_this_round, position,
                 agree_with_consensus, dissent_reason, confidence, citations,
                 pros, cons,
                 full_content, tokens_in, tokens_out, cost_usd, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    c.session_id, c.round_index, c.member_id, c.real_model,
                    c.label_this_round,
                    c.position, int(c.agree_with_consensus), c.dissent_reason,
                    c.confidence, json.dumps(c.citations),
                    json.dumps(c.pros), json.dumps(c.cons),
                    c.full_content, c.tokens_in, c.tokens_out, c.cost_usd, c.created_at,
                ),
            )

    def list_round_contributions(
        self, session_id: str, round_index: int | None = None
    ) -> list["RoundContribution"]:
        with self._conn() as conn:
            if round_index is None:
                rows = conn.execute(
                    """SELECT * FROM round_contributions
                       WHERE session_id=? ORDER BY round_index, member_id""",
                    (session_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT * FROM round_contributions
                       WHERE session_id=? AND round_index=? ORDER BY member_id""",
                    (session_id, round_index),
                ).fetchall()
        out: list[RoundContribution] = []
        for r in rows:
            # real_model / pros / cons are missing on rows written before
            # those columns existed. _migrate() backfills them with defaults,
            # but the try/except still guards against a Database constructed
            # without init_schema (e.g. hand-crafted in tests).
            try:
                real_model = r["real_model"] or ""
            except (IndexError, KeyError):
                real_model = ""
            try:
                pros = json.loads(r["pros"]) if r["pros"] else []
            except (IndexError, KeyError, ValueError, TypeError):
                pros = []
            try:
                cons = json.loads(r["cons"]) if r["cons"] else []
            except (IndexError, KeyError, ValueError, TypeError):
                cons = []
            out.append(RoundContribution(
                session_id=r["session_id"],
                round_index=r["round_index"],
                member_id=r["member_id"],
                real_model=real_model,
                label_this_round=r["label_this_round"],
                position=r["position"],
                agree_with_consensus=bool(r["agree_with_consensus"]),
                dissent_reason=r["dissent_reason"] or "",
                confidence=r["confidence"],
                citations=json.loads(r["citations"]),
                pros=pros,
                cons=cons,
                full_content=r["full_content"],
                tokens_in=r["tokens_in"],
                tokens_out=r["tokens_out"],
                cost_usd=r["cost_usd"],
                created_at=r["created_at"],
            ))
        return out

    def save_label_map(
        self, session_id: str, round_index: int, mapping: dict[str, str]
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO label_maps (session_id, round_index, mapping) VALUES (?,?,?)",
                (session_id, round_index, json.dumps(mapping)),
            )

    def get_label_map(self, session_id: str, round_index: int) -> dict[str, str] | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT mapping FROM label_maps WHERE session_id=? AND round_index=?",
                (session_id, round_index),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["mapping"])

    def save_synthesis(self, s: "Synthesis") -> None:
        with self._conn() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO synthesis
                (session_id, content, dissent_summary, chair_model,
                 tokens_in, tokens_out, cost_usd, created_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                (
                    s.session_id, s.content, s.dissent_summary, s.chair_model,
                    s.tokens_in, s.tokens_out, s.cost_usd, s.created_at,
                ),
            )

    def get_synthesis(self, session_id: str) -> "Synthesis | None":
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM synthesis WHERE session_id=?", (session_id,)
            ).fetchone()
            if row is None:
                return None
            return Synthesis(
                session_id=row["session_id"],
                content=row["content"],
                dissent_summary=row["dissent_summary"],
                chair_model=row["chair_model"],
                tokens_in=row["tokens_in"],
                tokens_out=row["tokens_out"],
                cost_usd=row["cost_usd"],
                created_at=row["created_at"],
            )

    def set_session_cancelled(self, session_id: str) -> None:
        with self._conn() as conn:
            conn.execute("UPDATE sessions SET cancelled=1 WHERE id=?", (session_id,))

    def get_session_cancelled(self, session_id: str) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT cancelled FROM sessions WHERE id=?", (session_id,)
            ).fetchone()
            return bool(row and row["cancelled"])

    def increment_session_rounds(self, session_id: str, total_rounds: int) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE sessions SET total_rounds=? WHERE id=?",
                (total_rounds, session_id),
            )

    def save_session_file(self, sf: "SessionFile") -> None:
        with self._conn() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO session_files
                (session_id, filename, original_name, mime, size_bytes, path)
                VALUES (?,?,?,?,?,?)""",
                (sf.session_id, sf.filename, sf.original_name, sf.mime,
                 sf.size_bytes, sf.path),
            )

    def list_session_files(self, session_id: str) -> list["SessionFile"]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM session_files WHERE session_id=? ORDER BY filename",
                (session_id,),
            ).fetchall()
        return [
            SessionFile(
                session_id=r["session_id"],
                filename=r["filename"],
                original_name=r["original_name"],
                mime=r["mime"],
                size_bytes=r["size_bytes"],
                path=r["path"],
            )
            for r in rows
        ]

    def delete_session_files(self, session_id: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "DELETE FROM session_files WHERE session_id=?",
                (session_id,),
            )

    def delete_session(self, session_id: str) -> bool:
        """Delete a session and all its rows (cascade). Returns True if deleted."""
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
            return cur.rowcount > 0

    def spend_since(self, since_iso: str) -> float:
        """Sum of cost_usd across first_opinions + round_contributions +
        synthesis + auxiliary_calls for sessions created at-or-after `since_iso`.

        We sum from per-row tables (not session.total_cost_usd) so:
          - in-flight sessions count their accumulated spend toward the cap
          - crashed sessions where set_session_status never ran still count
          - the answer is consistent with the per-model breakdown
        auxiliary_calls captures out-of-band chair calls (memory-suggest)
        whose cost would otherwise be invisible to the budget cap.
        """
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT COALESCE((
                    SELECT SUM(cost_usd) FROM first_opinions
                    WHERE session_id IN (SELECT id FROM sessions WHERE created_at >= ?)
                ), 0) + COALESCE((
                    SELECT SUM(cost_usd) FROM round_contributions
                    WHERE session_id IN (SELECT id FROM sessions WHERE created_at >= ?)
                ), 0) + COALESCE((
                    SELECT SUM(cost_usd) FROM synthesis
                    WHERE session_id IN (SELECT id FROM sessions WHERE created_at >= ?)
                ), 0) + COALESCE((
                    SELECT SUM(cost_usd) FROM auxiliary_calls
                    WHERE session_id IN (SELECT id FROM sessions WHERE created_at >= ?)
                ), 0) AS total
                """,
                (since_iso, since_iso, since_iso, since_iso),
            ).fetchone()
        return float(row["total"] or 0.0)

    def spend_per_model_since(self, since_iso: str) -> dict[str, float]:
        """Per-model spend (by real_model) since `since_iso`. Sums first_opinions,
        round_contributions, and synthesis (chair) costs.

        Rows from before the real_model column existed (or sessions where the
        runner didn't populate it) are bucketed under '<unknown>'.
        """
        out: dict[str, float] = {}
        def _add(model: str, amount: float) -> None:
            key = model or "<unknown>"
            out[key] = out.get(key, 0.0) + amount

        with self._conn() as conn:
            for row in conn.execute(
                """SELECT real_model AS model, SUM(cost_usd) AS total
                   FROM first_opinions
                   WHERE session_id IN (SELECT id FROM sessions WHERE created_at >= ?)
                   GROUP BY real_model""",
                (since_iso,),
            ).fetchall():
                _add(row["model"], float(row["total"] or 0.0))
            for row in conn.execute(
                """SELECT real_model AS model, SUM(cost_usd) AS total
                   FROM round_contributions
                   WHERE session_id IN (SELECT id FROM sessions WHERE created_at >= ?)
                   GROUP BY real_model""",
                (since_iso,),
            ).fetchall():
                _add(row["model"], float(row["total"] or 0.0))
            for row in conn.execute(
                """SELECT chair_model AS model, SUM(cost_usd) AS total
                   FROM synthesis
                   WHERE session_id IN (SELECT id FROM sessions WHERE created_at >= ?)
                   GROUP BY chair_model""",
                (since_iso,),
            ).fetchall():
                _add(row["model"], float(row["total"] or 0.0))
            for row in conn.execute(
                """SELECT real_model AS model, SUM(cost_usd) AS total
                   FROM auxiliary_calls
                   WHERE session_id IN (SELECT id FROM sessions WHERE created_at >= ?)
                   GROUP BY real_model""",
                (since_iso,),
            ).fetchall():
                _add(row["model"], float(row["total"] or 0.0))
        return out

    def save_auxiliary_call(
        self,
        *,
        session_id: str,
        kind: str,
        real_model: str,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
    ) -> None:
        """Persist an out-of-band chair call (e.g. memory-suggest) so its
        cost is visible to spend_since / spend_per_model_since."""
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO auxiliary_calls
                (session_id, kind, real_model, tokens_in, tokens_out, cost_usd, created_at)
                VALUES (?,?,?,?,?,?,?)""",
                (session_id, kind, real_model, tokens_in, tokens_out, cost_usd, _now()),
            )

    def list_auxiliary_calls(self, session_id: str) -> list[dict]:
        """Return all auxiliary_calls rows for a session as dicts. Used by tests
        and (future) debug views; spend rollups go through SUM queries instead."""
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT id, kind, real_model, tokens_in, tokens_out,
                          cost_usd, created_at
                   FROM auxiliary_calls
                   WHERE session_id=? ORDER BY id""",
                (session_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def save_session_clarification(
        self, *, session_id: str, round_index: int, text: str,
    ) -> int:
        """Insert a clarification for the given session + first-applicable
        round. Returns the row id."""
        with self._conn() as conn:
            cur = conn.execute(
                """INSERT INTO session_clarifications
                (session_id, round_index, text, created_at)
                VALUES (?,?,?,?)""",
                (session_id, round_index, text, _now()),
            )
            return cur.lastrowid

    def list_session_clarifications(
        self, session_id: str, *, up_to_round: int | None = None,
    ) -> list["SessionClarification"]:
        """All clarifications for a session, ordered by round_index then
        creation. If `up_to_round` is set, only those that apply at-or-before
        that round are returned (used by the runner to build prompts)."""
        with self._conn() as conn:
            if up_to_round is None:
                rows = conn.execute(
                    """SELECT * FROM session_clarifications
                       WHERE session_id=?
                       ORDER BY round_index, created_at, id""",
                    (session_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT * FROM session_clarifications
                       WHERE session_id=? AND round_index <= ?
                       ORDER BY round_index, created_at, id""",
                    (session_id, up_to_round),
                ).fetchall()
        return [
            SessionClarification(
                id=r["id"],
                session_id=r["session_id"],
                round_index=r["round_index"],
                text=r["text"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def save_vision_summary(
        self, *, session_id: str, source: str, summary: str,
        real_model: str, tokens_in: int, tokens_out: int, cost_usd: float,
    ) -> int:
        """Persist one image's vision-pre-pass description. Returns row id."""
        with self._conn() as conn:
            cur = conn.execute(
                """INSERT INTO vision_summaries
                (session_id, source, summary, real_model,
                 tokens_in, tokens_out, cost_usd, created_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                (session_id, source, summary, real_model,
                 tokens_in, tokens_out, cost_usd, _now()),
            )
            return cur.lastrowid

    def list_vision_summaries(self, session_id: str) -> list["VisionSummary"]:
        with self._conn() as conn:
            rows = conn.execute(
                """SELECT * FROM vision_summaries
                   WHERE session_id=? ORDER BY id""",
                (session_id,),
            ).fetchall()
        return [
            VisionSummary(
                id=r["id"], session_id=r["session_id"], source=r["source"],
                summary=r["summary"], real_model=r["real_model"],
                tokens_in=r["tokens_in"], tokens_out=r["tokens_out"],
                cost_usd=r["cost_usd"], created_at=r["created_at"],
            )
            for r in rows
        ]

    def save_memory_candidate(self, *, session_id: str, content: str) -> int:
        """Insert a new candidate (status='pending'). Returns the row id."""
        with self._conn() as conn:
            cursor = conn.execute(
                """INSERT INTO memory_candidates
                (session_id, content, status, created_at)
                VALUES (?,?,?,?)""",
                (session_id, content, "pending", _now()),
            )
            return cursor.lastrowid

    def list_memory_candidates(
        self, *, session_id: str | None = None, status: str | None = None
    ) -> list["MemoryCandidate"]:
        sql = "SELECT * FROM memory_candidates WHERE 1=1"
        params: list = []
        if session_id is not None:
            sql += " AND session_id=?"
            params.append(session_id)
        if status is not None:
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY created_at DESC"
        with self._conn() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [
            MemoryCandidate(
                id=r["id"],
                session_id=r["session_id"],
                content=r["content"],
                status=r["status"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def update_memory_candidate_status(self, candidate_id: int, status: str) -> bool:
        """Update the status. Returns True if a row was updated."""
        if status not in ("pending", "saved", "discarded"):
            raise ValueError(f"Invalid status: {status!r}")
        with self._conn() as conn:
            cursor = conn.execute(
                "UPDATE memory_candidates SET status=? WHERE id=?",
                (status, candidate_id),
            )
            return cursor.rowcount > 0
