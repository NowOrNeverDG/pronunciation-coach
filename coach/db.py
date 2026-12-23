"""Local log of every sentence read and every issue found (the long-term profile)."""
import os
import sqlite3
import time

DB_PATH = os.path.expanduser("~/.pronunciation-coach/history.db")


def connect(path: str = DB_PATH) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS utterance (
        id INTEGER PRIMARY KEY, ts REAL, sentence TEXT, heard_text TEXT,
        ref_phones TEXT, heard_phones TEXT, match_score REAL, n_words INTEGER);
    CREATE TABLE IF NOT EXISTS issue (
        id INTEGER PRIMARY KEY, utterance_id INTEGER, ts REAL, word TEXT,
        tag TEXT, kind TEXT, ref TEXT, hyp TEXT, message TEXT);
    -- one row per reference phone read: the denominator for error rates,
    -- and the per-phone score that retries are compared on
    CREATE TABLE IF NOT EXISTS phone_score (
        id INTEGER PRIMARY KEY, utterance_id INTEGER, ts REAL, word_idx INTEGER,
        word TEXT, phone TEXT, final INTEGER, score REAL, sounded_like TEXT,
        start REAL, end REAL, weak INTEGER);
    """)
    _add_column(con, "phone_score", "weak", "INTEGER")
    # retry_of: the earlier attempt this utterance re-reads (NULL: first reading)
    _add_column(con, "utterance", "retry_of", "INTEGER")
    _add_column(con, "issue", "word_idx", "INTEGER")
    return con


def _add_column(con, table, col, typ):
    if col not in {r[1] for r in con.execute(f"PRAGMA table_info({table})")}:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")


def save(con, sentence, heard_text, ref_words, ref_phones, heard, score, issues, scores=(),
         retry_of=None) -> int:
    ts = time.time()
    cur = con.execute(
        "INSERT INTO utterance (ts, sentence, heard_text, ref_phones, heard_phones, match_score, n_words, retry_of)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (ts, sentence, heard_text, " | ".join(" ".join(p) for p in ref_phones),
         " ".join(heard), score, len(ref_words), retry_of))
    uid = cur.lastrowid
    con.executemany(
        "INSERT INTO issue (utterance_id, ts, word, word_idx, tag, kind, ref, hyp, message)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        [(uid, ts, ref_words[i.word], i.word, i.tag, i.op.kind, i.op.ref, i.op.hyp, i.message)
         for i in issues])
    rows = []
    for wi, w in enumerate(scores):
        for k, p in enumerate(w.phones):
            rows.append((uid, ts, wi, w.word, p.phone, int(k == len(w.phones) - 1),
                         p.score, p.sounded_like, p.start, p.end,
                         None if p.weak is None else int(p.weak)))
    con.executemany(
        "INSERT INTO phone_score (utterance_id, ts, word_idx, word, phone, final, score, sounded_like, start, end, weak)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    return uid


def report(con) -> str:
    n_utt, n_words = con.execute("SELECT COUNT(*), COALESCE(SUM(n_words),0) FROM utterance").fetchone()
    if not n_utt:
        return "还没有记录。先读几句吧。"
    lines = [f"共读了 {n_utt} 句、{n_words} 个词。", "", "问题类型（每 100 词出现次数）："]
    for tag, c, msg in con.execute(
            "SELECT tag, COUNT(*), message FROM issue GROUP BY tag ORDER BY COUNT(*) DESC"):
        lines.append(f"  {tag:<16} {100 * c / max(n_words, 1):5.1f}   例：{msg}")
    lines += ["", "最常出错的词："]
    for w, c in con.execute(
            "SELECT LOWER(word), COUNT(*) FROM issue GROUP BY LOWER(word) ORDER BY COUNT(*) DESC LIMIT 10"):
        lines.append(f"  {w:<16} {c} 次")
    return "\n".join(lines)
