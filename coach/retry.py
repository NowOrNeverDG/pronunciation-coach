"""Recognize a re-reading and show what changed since the previous attempt.

Two cases:
- right after feedback (within RECENT_S), the learner re-reads the sentence, or
  just a few words of it ("like... like"). We match the transcript against the
  last few sentences *before* the screen, so a lone "like" is tied to the
  sentence that was just corrected, not to any "like" on screen.
- days later, the same sentence comes up again: compare with that reading.
"""
import difflib
import time
from dataclasses import dataclass

from rapidfuzz import fuzz

from .match import Match, best_span

RECENT_S = 10 * 60
RECENT_N = 5
PASS = 75.0          # word score that counts as "right"
IMPROVED = 10.0      # score gain that counts as progress


@dataclass
class Previous:
    utt_id: int
    ts: float
    words: list[str]     # the previous attempt's words
    attempt: int         # that attempt's number (1 = first reading)


def _attempt_no(con, utt_id: int) -> int:
    """How many readings of this sentence so far, counting partial re-reads:
    walk up to the first reading, then count everything that hangs off it."""
    root = utt_id
    while True:
        row = con.execute("SELECT retry_of FROM utterance WHERE id=?", (root,)).fetchone()
        if not row or row[0] is None:
            break
        root = row[0]
    return con.execute("""
        WITH RECURSIVE t(id) AS (
            SELECT ? UNION SELECT u.id FROM utterance u JOIN t ON u.retry_of = t.id)
        SELECT COUNT(*) FROM t""", (root,)).fetchone()[0]


def find_recent(con, heard: str, now: float | None = None) -> tuple[Previous, Match] | None:
    """Is this a re-reading of (part of) a sentence read in the last few minutes?"""
    if con is None:
        return None
    now = now or time.time()
    rows = con.execute(
        "SELECT id, ts, sentence FROM utterance WHERE ts >= ? ORDER BY ts DESC LIMIT ?",
        (now - RECENT_S, RECENT_N)).fetchall()
    for uid, ts, sentence in rows:
        m = best_span(heard, sentence, min_score=80.0)
        if m:
            return Previous(uid, ts, sentence.split(), _attempt_no(con, uid)), m
    return None


def find_same_sentence(con, words: list[str]) -> Previous | None:
    """The last time this exact sentence was read (any time ago)."""
    if con is None or len(words) < 4:
        return None
    target = " ".join(words).lower()
    for uid, ts, sentence in con.execute(
            "SELECT id, ts, sentence FROM utterance ORDER BY ts DESC LIMIT 2000"):
        if fuzz.ratio(target, sentence.lower()) >= 92:
            return Previous(uid, ts, sentence.split(), _attempt_no(con, uid))
    return None


# ---------------------------------------------------------------- diff

@dataclass
class Row:
    word: str
    before: float
    after: float
    before_like: str | None   # what it sounded like last time
    after_like: str | None
    status: str               # fixed | better | same | worse | new
    hint: str = ""            # what to do, for rows that still need work
    prev_idx: int = -1        # word index in the previous attempt
    cur_idx: int = -1         # word index in this attempt


def _word_scores(con, utt_id: int) -> dict[int, float]:
    by_word: dict[int, list[float]] = {}
    for wi, sc in con.execute("SELECT word_idx, score FROM phone_score WHERE utterance_id=?", (utt_id,)):
        by_word.setdefault(wi, []).append(sc)
    # Same formula as scoring.score: half mean, half worst phone.
    return {wi: 0.5 * sum(v) / len(v) + 0.5 * min(v) for wi, v in by_word.items()}


def _issues(con, utt_id: int, words: list[str]) -> dict[int, tuple]:
    out: dict[int, tuple] = {}
    for wi, word, kind, ref, hyp in con.execute(
            "SELECT word_idx, word, kind, ref, hyp FROM issue WHERE utterance_id=?", (utt_id,)):
        if wi is None:   # rows from before word_idx was stored: find by text
            low = [w.lower() for w in words]
            wi = low.index(word.lower()) if word.lower() in low else None
        if wi is not None and wi not in out:
            out[wi] = (kind, ref, hyp)
    return out


def _like(word: str, issue: tuple | None) -> str | None:
    from .feedback import sounded_like
    if not issue:
        return None
    kind, ref, hyp = issue
    # initial/final: approximate from the spelling search order
    lk = sounded_like(word, kind, ref, hyp, initial=True, final=kind in ("del", "ins"))
    return lk if lk and lk != word.lower() else None


def diff(con, prev: Previous, words: list[str], scores, points) -> tuple[list[Row], float, float]:
    """Per-word comparison of the previous attempt with this one, for the words
    both readings share. Returns (rows worth showing, previous score, now score)
    over the shared words."""
    p_scores = _word_scores(con, prev.utt_id)
    p_issues = _issues(con, prev.utt_id, prev.words)
    c_issues = {p.word_idx: p for p in points}

    sm = difflib.SequenceMatcher(None, [w.lower() for w in prev.words], [w.lower() for w in words])
    pairs = [(b.a + k, b.b + k) for b in sm.get_matching_blocks() for k in range(b.size)]

    rows, before_all, after_all = [], [], []
    for i, j in pairs:
        b = p_scores.get(i)
        a = scores[j].score if j < len(scores) else float("nan")
        if b is None or a != a:
            continue
        before_all.append(b)
        after_all.append(a)
        cur = c_issues.get(j)
        had, has = i in p_issues, cur is not None
        bad_before = had or b < PASS
        bad_after = has or a < PASS
        # Show a word if an issue was reported in either reading, or its score
        # crossed the pass line. A score that is merely low both times, with no
        # issue found, is usually measurement noise.
        if not (had or has or (bad_before != bad_after)):
            continue
        if bad_before and not bad_after:
            status = "fixed"
        elif not bad_before:
            status = "new"
        elif a - b >= IMPROVED:
            status = "better"
        elif b - a >= IMPROVED:
            status = "worse"
        else:
            status = "same"
        hint = ""
        if cur is not None and status != "fixed":
            hint = f"{cur.what}：{cur.action}"
        rows.append(Row(words[j], b, a, _like(prev.words[i], p_issues.get(i)),
                        cur.like if cur else None, status, hint, i, j))
    avg = lambda v: sum(v) / len(v) if v else float("nan")
    return rows, avg(before_all), avg(after_all)


# ---------------------------------------------------------------- render

GRAY, RED, YEL, GRN, END = "\033[90m", "\033[91m", "\033[93m", "\033[92m", "\033[0m"
_STATUS = {
    "fixed": (GRN, "✓ 改好了"),
    "better": (YEL, "↑ 进步了，还差一点"),
    "same": (RED, "✗ 还没改过来"),
    "worse": (RED, "↓ 变差了"),
    "new": (RED, "⚠ 新问题"),
}


def _dots(score: float) -> str:
    n = max(0, min(5, round(score / 20)))
    return "●" * n + "○" * (5 - n)


def _bar(score: float, width: int = 10) -> str:
    n = max(0, min(width, round(score / 100 * width)))
    return "█" * n + "░" * (width - n)


def _ago(ts: float) -> str:
    d = time.time() - ts
    if d < 3600:
        return "刚才"
    if d < 86400:
        return f"{d / 3600:.0f} 小时前"
    return f"{d / 86400:.0f} 天前"


def render(prev: Previous, rows: list[Row], before: float, after: float, partial: bool) -> str:
    n = prev.attempt + 1
    what = "重读其中几个词" if partial else "重读这句"
    L = [f"  ↻ {what}（第 {n} 次，上次是{_ago(prev.ts)}）"]
    if not rows:
        L.append(f"  {GRN}两次都读得很好{END}")
    w = max([len(r.word) for r in rows] + [4])
    for r in rows:
        col, label = _STATUS[r.status]
        bl = f"“{r.before_like}”" if r.before_like else ""
        al = f"“{r.after_like}”" if r.after_like else ("✓" if r.status == "fixed" else "")
        L.append(f"  {r.word:<{w}}  {bl:<10} {_dots(r.before)} {r.before:3.0f}  →  "
                 f"{al:<10} {_dots(r.after)} {r.after:3.0f}   {col}{label}{END}")
        if r.hint:
            L.append(f"  {'':<{w}}  {GRAY}👉 {r.hint}{END}")
    if before == before and after == after:
        d = after - before
        col = GRN if d > 2 else RED if d < -2 else GRAY
        L.append(f"  {'整句' if not partial else '这几个词':<{w}}  {_bar(before)} {before:3.0f}  →  "
                 f"{_bar(after)} {after:3.0f}   {col}{d:+.0f}{END}")
    return "\n".join(L)
