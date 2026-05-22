"""
NextClaw Desktop - SQLite + ChromaDB persistent storage
user_profile (upsert), core_facts, memory_store, vector grid (RAG add/query)
"""
from __future__ import annotations

import aiosqlite
from pathlib import Path
from typing import Any

import chromadb

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "nextclaw.db"
CHROMA_DIR = Path(__file__).resolve().parent.parent / "data" / "chroma_db"

# ── ChromaDB client (persistent, lazy-init) ──
_chroma_client: chromadb.ClientAPI | None = None
_collection: chromadb.Collection | None = None


def _get_chroma() -> tuple[chromadb.ClientAPI, chromadb.Collection]:
    """Lazy-init ChromaDB persistent client and collection."""
    global _chroma_client, _collection
    if _chroma_client is None:
        CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        _chroma_client = chromadb.PersistentClient(path=str(CHROMA_DIR))
        _collection = _chroma_client.get_or_create_collection(
            name="nextclaw_facts",
            metadata={"hnsw:space": "cosine"},
        )
    return _chroma_client, _collection


async def init_db() -> None:
    """Initialize SQLite tables."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS user_profile (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                key         TEXT    UNIQUE NOT NULL,
                value       TEXT    NOT NULL,
                updated_at  TEXT    DEFAULT (datetime('now', 'localtime'))
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS core_facts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                content     TEXT    NOT NULL,
                source      TEXT    DEFAULT 'session',
                created_at  TEXT    DEFAULT (datetime('now', 'localtime'))
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS memory_store (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                category    TEXT    NOT NULL DEFAULT 'warm',
                summary     TEXT    NOT NULL,
                detail      TEXT,
                created_at  TEXT    DEFAULT (datetime('now', 'localtime')),
                accessed_at TEXT    DEFAULT (datetime('now', 'localtime'))
            )
        """)
        await db.commit()

    # Init ChromaDB
    _get_chroma()


# ━━━━━━ SQLite operations ━━━━━━

async def upsert_user_profile(key: str, value: str) -> None:
    """Upsert: insert or update user profile entry (dedup by key)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO user_profile (key, value, updated_at) VALUES (?, ?, datetime('now', 'localtime'))",
            (key, value),
        )
        await db.commit()


async def batch_upsert_user_profile(entries: dict[str, str]) -> None:
    """Batch upsert multiple profile entries."""
    async with aiosqlite.connect(DB_PATH) as db:
        for key, value in entries.items():
            await db.execute(
                "INSERT OR REPLACE INTO user_profile (key, value, updated_at) VALUES (?, ?, datetime('now', 'localtime'))",
                (key, value),
            )
        await db.commit()


async def load_user_profile() -> dict[str, str]:
    """Load full user profile."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await db.execute_fetchall("SELECT key, value FROM user_profile")
        return {row["key"]: row["value"] for row in rows}


async def save_core_fact(content: str, source: str = "session") -> None:
    """Save core fact (dedup check: skip if identical content already exists)."""
    async with aiosqlite.connect(DB_PATH) as db:
        # Check for duplicate
        existing = await db.execute_fetchall(
            "SELECT id FROM core_facts WHERE content = ? LIMIT 1", (content,)
        )
        if existing:
            return  # Skip duplicate
        await db.execute(
            "INSERT INTO core_facts (content, source) VALUES (?, ?)",
            (content, source),
        )
        await db.commit()


async def save_memory(category: str, summary: str, detail: str | None = None) -> None:
    """Save warm/cold memory."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO memory_store (category, summary, detail) VALUES (?, ?, ?)",
            (category, summary, detail),
        )
        await db.commit()


async def load_warm_memories(limit: int = 20) -> list[dict]:
    """Load recent warm memories."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await db.execute_fetchall(
            "SELECT id, summary, category FROM memory_store WHERE category = 'warm' ORDER BY accessed_at DESC LIMIT ?",
            (limit,),
        )
        return [dict(row) for row in rows]


async def mark_memory_cold(ids: list[int]) -> None:
    """Transition warm memories to cold."""
    async with aiosqlite.connect(DB_PATH) as db:
        for mid in ids:
            await db.execute(
                "UPDATE memory_store SET category = 'cold' WHERE id = ?", (mid,)
            )
        await db.commit()


# ━━━━━━ ChromaDB vector operations ━━━━━━

def vector_add(doc_id: str, content: str, metadata: dict[str, Any] | None = None) -> None:
    """Add a document to the ChromaDB vector collection."""
    _, collection = _get_chroma()
    meta = metadata or {}
    collection.add(
        ids=[doc_id],
        documents=[content],
        metadatas=[meta],
    )


def vector_add_batch(docs: list[dict[str, Any]]) -> None:
    """Batch add documents. Each doc: {"id": str, "content": str, "metadata": dict}"""
    _, collection = _get_chroma()
    ids = [d["id"] for d in docs]
    documents = [d["content"] for d in docs]
    metadatas = [d.get("metadata", {}) for d in docs]
    collection.add(ids=ids, documents=documents, metadatas=metadatas)


def vector_query(query: str, n_results: int = 5) -> list[dict[str, Any]]:
    """Query the vector collection for similar documents."""
    _, collection = _get_chroma()
    results = collection.query(
        query_texts=[query],
        n_results=n_results,
    )
    # Parse results into friendly format
    docs = []
    if results and results.get("documents"):
        for i, doc in enumerate(results["documents"][0]):
            meta = results["metadatas"][0][i] if results["metadatas"] else {}
            dist = results["distances"][0][i] if results["distances"] else 0.0
            docs.append({"content": doc, "metadata": meta, "distance": dist})
    return docs


def vector_count() -> int:
    """Return number of documents in the vector collection."""
    _, collection = _get_chroma()
    return collection.count()