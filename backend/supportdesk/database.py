import re
import sqlite3
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path

from .models import DraftWork, Source

POLICIES = Path(__file__).parent / "policies"
STOP_WORDS = set(
    "about after again also am an and any are as at be been but by can could did do "
    "does for from get had has have hello help hi how i if in is it me my of on or "
    "our please so the their them there they this to up was we were what when "
    "where which who will with would you your hey thanks thank".split()
)
HYBRID_SEEDS = {"invoice-guide.md", "subscription-cancellation.md"}
WORD = re.compile(r"[^\W_]+", re.UNICODE)


def parse_document(filename: str, text: str):
    title = Path(filename).stem.replace("-", " ").replace("_", " ").strip() or filename
    section = "Overview"
    paragraph = []
    passages = []
    found_title = False

    def flush():
        content = "\n".join(paragraph).strip()
        while len(content) > 1800:
            cut = content.rfind(" ", 900, 1801)
            if cut == -1:
                cut = 1800
            passages.append((section, content[:cut]))
            content = content[cut:].lstrip()
        if content:
            passages.append((section, content))
        paragraph.clear()

    markdown = Path(filename).suffix.lower() == ".md"
    for line in text.splitlines():
        heading = re.fullmatch(r"\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*", line) if markdown else None
        if heading:
            flush()
            if heading[1] == "#" and not found_title and not passages:
                title = heading[2][:120]
                found_title = True
            else:
                section = heading[2][:160]
        elif line.strip():
            paragraph.append(line)
        else:
            flush()
    flush()
    return title, passages


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY, title TEXT NOT NULL, filename TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS passages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id INTEGER NOT NULL REFERENCES documents(id),
                    section TEXT NOT NULL, text TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS passage_search USING fts5(
                    title, section, text, tokenize = 'porter unicode61'
                );
                CREATE TABLE IF NOT EXISTS drafts (
                    id INTEGER PRIMARY KEY, payload TEXT NOT NULL, saved INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY);
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS passage_embeddings (
                    passage_id INTEGER NOT NULL REFERENCES passages(id) ON DELETE CASCADE,
                    model TEXT NOT NULL, vector BLOB NOT NULL,
                    PRIMARY KEY (passage_id, model)
                )
            """)
            self._seed(db, "seeded", sorted(file.name for file in POLICIES.glob("*.md")
                                            if file.name not in HYBRID_SEEDS))
            self._seed(db, "hybrid_demo_seeded", sorted(HYBRID_SEEDS))

    def _seed(self, db, key, filenames):
        if not db.execute("INSERT OR IGNORE INTO settings VALUES (?)", (key,)).rowcount:
            return
        for name in filenames:
            if db.execute("SELECT 1 FROM documents WHERE filename = ?", (name,)).fetchone():
                continue
            title, passages = parse_document(name, (POLICIES / name).read_text(encoding="utf-8"))
            self._write_document(db, name, title, passages)

    def _write_document(self, db, filename, title, passages, document_id=None):
        if document_id is None:
            document_id = db.execute(
                "INSERT INTO documents (title, filename) VALUES (?, ?)", (title, filename)
            ).lastrowid
        else:
            updated = db.execute(
                """UPDATE documents SET title = ?, filename = ?, updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (title, filename, document_id),
            ).rowcount
            if not updated:
                return None
            db.execute(
                "DELETE FROM passage_search WHERE rowid IN (SELECT id FROM passages WHERE document_id = ?)",
                (document_id,),
            )
            db.execute("DELETE FROM passages WHERE document_id = ?", (document_id,))
        for section, body in passages:
            passage_id = db.execute(
                "INSERT INTO passages (document_id, section, text) VALUES (?, ?, ?)",
                (document_id, section, body),
            ).lastrowid
            db.execute(
                "INSERT INTO passage_search (rowid, title, section, text) VALUES (?, ?, ?, ?)",
                (passage_id, title, section, body),
            )
        return document_id

    def write_document(self, filename, title, passages, document_id=None):
        with self.connect() as db:
            return self._write_document(db, filename, title, passages, document_id)

    def list_documents(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT d.*, count(p.id) AS passage_count FROM documents d
                LEFT JOIN passages p ON p.document_id = d.id
                GROUP BY d.id ORDER BY d.title COLLATE NOCASE, d.id
            """)]

    def document(self, document_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
            if row is None:
                return None
            passages = db.execute(
                "SELECT id, section, text FROM passages WHERE document_id = ? ORDER BY id",
                (document_id,),
            )
            return {**dict(row), "passages": [dict(passage) for passage in passages]}

    def search(self, ticket: str, limit: int = 5):
        with self.connect() as db:
            return self._keyword_search(db, ticket, limit)

    @staticmethod
    def _keyword_search(db, ticket: str, limit: int):
        counts = Counter(word for word in WORD.findall(ticket.lower())
                         if len(word) > 2 and word not in STOP_WORDS)
        terms = [word for word, _ in counts.most_common(30)]
        if not terms:
            return []
        expression = " OR ".join(f'"{word}"' for word in terms)
        rows = db.execute("""
            SELECT p.id, d.title, p.section, p.text FROM passage_search
            JOIN passages p ON p.id = passage_search.rowid
            JOIN documents d ON d.id = p.document_id
            WHERE passage_search MATCH ?
            ORDER BY bm25(passage_search, 1.5, 2.0, 1.0), p.id LIMIT ?
        """, (expression, limit))
        return [Source(**dict(row), retrieval="keyword") for row in rows]

    def retrieval_snapshot(self, ticket: str, model: str, limit: int):
        with self.connect() as db:
            db.execute("BEGIN")
            keyword = self._keyword_search(db, ticket, limit)
            rows = db.execute("""
                SELECT p.id, d.title, p.section, p.text, e.vector
                FROM passages p JOIN documents d ON d.id = p.document_id
                LEFT JOIN passage_embeddings e ON e.passage_id = p.id AND e.model = ?
                ORDER BY p.id
            """, (model,))
            passages = []
            for row in rows:
                fields = dict(row)
                vector = fields.pop("vector")
                passages.append((Source(**fields), vector))
            return keyword, passages

    def store_embeddings(self, model: str, vectors):
        with self.connect() as db:
            # A concurrent replacement may have removed a passage during inference.
            db.executemany("""
                INSERT OR IGNORE INTO passage_embeddings (passage_id, model, vector)
                SELECT id, ?, ? FROM passages WHERE id = ?
            """, ((model, vector, passage_id) for passage_id, vector in vectors.items()))

    def record_draft(self, work: DraftWork):
        with self.connect() as db:
            return db.execute("INSERT INTO drafts (payload) VALUES (?)", (work.model_dump_json(),)).lastrowid

    def get_draft(self, draft_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
            return self._draft_response(row) if row else None

    def list_drafts(self):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM drafts WHERE saved = 1 ORDER BY updated_at DESC, id DESC")
            return [self._draft_response(row) for row in rows]

    def save_draft(self, draft_id, text):
        with self.connect() as db:
            # Acquire a write lock before reading so concurrent saves remain atomic.
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
            if row is None:
                return None
            work = DraftWork.model_validate_json(row["payload"])
            work.draft = text
            row = db.execute("""
                UPDATE drafts SET payload = ?, saved = 1, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? RETURNING *
            """, (work.model_dump_json(), draft_id)).fetchone()
            return self._draft_response(row)

    @staticmethod
    def _draft_response(row):
        return {
            **DraftWork.model_validate_json(row["payload"]).model_dump(),
            "id": row["id"],
            "saved": bool(row["saved"]),
            "updated_at": row["updated_at"].replace(" ", "T") + "Z",
        }
