"""Ma'lumotlar bazasi qatlami.

DATABASE_URL berilgan bo'lsa PostgreSQL (asyncpg), aks holda lokal SQLite (aiosqlite).
SQL so'rovlarda o'rin egalari doim '?' ko'rinishida yoziladi; PostgreSQL uchun
ular avtomatik $1, $2 ... ga almashtiriladi.
"""
import logging
from datetime import datetime, timezone

import aiosqlite
import asyncpg

from config import DATABASE_URL, SQLITE_PATH

log = logging.getLogger(__name__)

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users (
        user_id BIGINT PRIMARY KEY,
        username TEXT,
        full_name TEXT,
        blocked INTEGER DEFAULT 0,
        joined_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS contents (
        code TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        genre TEXT,
        year TEXT,
        language TEXT,
        description TEXT,
        poster_file_id TEXT,
        storage_msg_id BIGINT,
        file_id TEXT,
        views INTEGER DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS episodes (
        code TEXT NOT NULL,
        number INTEGER NOT NULL,
        storage_msg_id BIGINT,
        file_id TEXT,
        PRIMARY KEY (code, number)
    )""",
    """CREATE TABLE IF NOT EXISTS saved (
        user_id BIGINT NOT NULL,
        code TEXT NOT NULL,
        PRIMARY KEY (user_id, code)
    )""",
    """CREATE TABLE IF NOT EXISTS channels (
        chat_id TEXT PRIMARY KEY,
        title TEXT,
        invite_link TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS searches (
        query TEXT PRIMARY KEY,
        count INTEGER DEFAULT 0
    )""",
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _to_pg(sql: str) -> str:
    """'?' o'rin egalarini PostgreSQL uchun $1, $2 ... ga aylantiradi."""
    parts = sql.split("?")
    out = [parts[0]]
    for i, part in enumerate(parts[1:], start=1):
        out.append(f"${i}")
        out.append(part)
    return "".join(out)


class Database:
    def __init__(self) -> None:
        self.is_pg = DATABASE_URL.startswith(("postgres://", "postgresql://"))
        self.pool: asyncpg.Pool | None = None
        self.conn: aiosqlite.Connection | None = None

    # ---------- ulanish ----------
    async def connect(self) -> None:
        if self.is_pg:
            self.pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
        else:
            self.conn = await aiosqlite.connect(SQLITE_PATH)
            self.conn.row_factory = aiosqlite.Row
            await self.conn.execute("PRAGMA journal_mode=WAL")
        for stmt in SCHEMA:
            await self.execute(stmt)
        log.info("Ma'lumotlar bazasi tayyor: %s", "PostgreSQL" if self.is_pg else "SQLite")

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()
        if self.conn:
            await self.conn.close()

    # ---------- past darajadagi yordamchilar ----------
    async def execute(self, sql: str, params: tuple = ()) -> None:
        if self.is_pg:
            async with self.pool.acquire() as c:
                await c.execute(_to_pg(sql), *params)
        else:
            await self.conn.execute(sql, params)
            await self.conn.commit()

    async def fetchall(self, sql: str, params: tuple = ()) -> list[dict]:
        if self.is_pg:
            async with self.pool.acquire() as c:
                rows = await c.fetch(_to_pg(sql), *params)
                return [dict(r) for r in rows]
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    async def fetchone(self, sql: str, params: tuple = ()) -> dict | None:
        rows = await self.fetchall(sql, params)
        return rows[0] if rows else None

    async def fetchval(self, sql: str, params: tuple = ()):
        row = await self.fetchone(sql, params)
        return next(iter(row.values())) if row else None

    # ---------- foydalanuvchilar ----------
    async def upsert_user(self, user_id: int, username: str | None, full_name: str) -> None:
        await self.execute(
            """INSERT INTO users (user_id, username, full_name, blocked, joined_at)
               VALUES (?, ?, ?, 0, ?)
               ON CONFLICT (user_id) DO UPDATE SET
                 username = excluded.username,
                 full_name = excluded.full_name,
                 blocked = 0""",
            (user_id, username, full_name, _now()),
        )

    async def user_ids(self) -> list[int]:
        rows = await self.fetchall("SELECT user_id FROM users WHERE blocked = 0")
        return [r["user_id"] for r in rows]

    async def mark_blocked(self, user_id: int) -> None:
        await self.execute("UPDATE users SET blocked = 1 WHERE user_id = ?", (user_id,))

    # ---------- kontent (kino / serial) ----------
    async def get_content(self, code: str) -> dict | None:
        return await self.fetchone("SELECT * FROM contents WHERE code = ?", (code,))

    async def add_content(self, code, kind, title, genre, year, language, description, poster_file_id) -> None:
        await self.execute(
            """INSERT INTO contents
               (code, kind, title, genre, year, language, description, poster_file_id, views)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)""",
            (code, kind, title, genre, year, language, description, poster_file_id),
        )

    async def set_movie_video(self, code: str, storage_msg_id: int, file_id: str) -> None:
        await self.execute(
            "UPDATE contents SET storage_msg_id = ?, file_id = ? WHERE code = ?",
            (storage_msg_id, file_id, code),
        )

    async def inc_views(self, code: str) -> None:
        await self.execute("UPDATE contents SET views = views + 1 WHERE code = ?", (code,))

    async def top_movies(self, limit: int = 10) -> list[dict]:
        return await self.fetchall(
            "SELECT code, kind, title, year, views FROM contents "
            "WHERE kind = 'movie' ORDER BY views DESC LIMIT ?",
            (limit,),
        )

    async def random_movie(self) -> dict | None:
        return await self.fetchone(
            "SELECT code, kind, title, year FROM contents WHERE kind = 'movie' "
            "ORDER BY RANDOM() LIMIT 1"
        )

    async def search_title(self, query: str, limit: int = 10) -> list[dict]:
        return await self.fetchall(
            "SELECT code, kind, title, year FROM contents "
            "WHERE LOWER(title) LIKE ? ORDER BY title LIMIT ?",
            (f"%{query.lower()}%", limit),
        )

    # ---------- serial qismlari ----------
    async def next_episode_number(self, code: str) -> int:
        value = await self.fetchval("SELECT MAX(number) FROM episodes WHERE code = ?", (code,))
        return (value or 0) + 1

    async def add_episode(self, code: str, number: int, storage_msg_id: int, file_id: str) -> None:
        await self.execute(
            "INSERT INTO episodes (code, number, storage_msg_id, file_id) VALUES (?, ?, ?, ?)",
            (code, number, storage_msg_id, file_id),
        )

    async def episode_numbers(self, code: str) -> list[int]:
        rows = await self.fetchall(
            "SELECT number FROM episodes WHERE code = ? ORDER BY number", (code,)
        )
        return [r["number"] for r in rows]

    async def get_episode(self, code: str, number: int) -> dict | None:
        return await self.fetchone(
            "SELECT * FROM episodes WHERE code = ? AND number = ?", (code, number)
        )

    # ---------- saqlanganlar ----------
    async def is_saved(self, user_id: int, code: str) -> bool:
        return await self.fetchone(
            "SELECT 1 AS x FROM saved WHERE user_id = ? AND code = ?", (user_id, code)
        ) is not None

    async def toggle_saved(self, user_id: int, code: str) -> bool:
        """Saqlaydi yoki olib tashlaydi. Yangi holatni (saqlandimi) qaytaradi."""
        if await self.is_saved(user_id, code):
            await self.execute("DELETE FROM saved WHERE user_id = ? AND code = ?", (user_id, code))
            return False
        await self.execute("INSERT INTO saved (user_id, code) VALUES (?, ?)", (user_id, code))
        return True

    async def saved_list(self, user_id: int) -> list[dict]:
        return await self.fetchall(
            """SELECT c.code, c.kind, c.title, c.year FROM saved s
               JOIN contents c ON c.code = s.code
               WHERE s.user_id = ?""",
            (user_id,),
        )

    # ---------- majburiy obuna kanallari ----------
    async def channels(self) -> list[dict]:
        return await self.fetchall("SELECT chat_id, title, invite_link FROM channels")

    async def add_channel(self, chat_id: str, title: str, invite_link: str) -> None:
        await self.execute(
            """INSERT INTO channels (chat_id, title, invite_link) VALUES (?, ?, ?)
               ON CONFLICT (chat_id) DO UPDATE SET
                 title = excluded.title, invite_link = excluded.invite_link""",
            (chat_id, title, invite_link),
        )

    async def delete_channel(self, chat_id: str) -> None:
        await self.execute("DELETE FROM channels WHERE chat_id = ?", (chat_id,))

    # ---------- qidiruv statistikasi ----------
    async def log_search(self, query: str) -> None:
        await self.execute(
            """INSERT INTO searches (query, count) VALUES (?, 1)
               ON CONFLICT (query) DO UPDATE SET count = searches.count + 1""",
            (query,),
        )

    async def stats(self) -> dict:
        return {
            "users": await self.fetchval("SELECT COUNT(*) FROM users"),
            "movies": await self.fetchval("SELECT COUNT(*) FROM contents WHERE kind = 'movie'"),
            "serials": await self.fetchval("SELECT COUNT(*) FROM contents WHERE kind = 'serial'"),
            "episodes": await self.fetchval("SELECT COUNT(*) FROM episodes"),
            "top_queries": await self.fetchall(
                "SELECT query, count FROM searches ORDER BY count DESC LIMIT 10"
            ),
  }
