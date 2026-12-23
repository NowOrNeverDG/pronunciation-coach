"""Turn detected issues into feedback a learner understands at a glance.

Principles (see docs/PRD.md §6.3):
- no IPA by default: say what it *sounded like* ("like" -> "nike")
- one physical action + one self-check, not phonetics theory
- at most MAX_SHOWN issues per sentence, most important first (profile priority)
- a repeated mistake gets a one-line reminder, not the full lecture again
- say so when something previously wrong is now right
"""
import os
from dataclasses import dataclass, field

MAX_SHOWN = 2
WORD_TAGS = ("misread", "skipped", "extra")   # reading errors, not accent
PRAISE_SCORE = 80.0

# ---------------------------------------------------------------- spelling

# Graphemes that usually spell a phone, longest first.
_SPELL = {
    "l": ["ll", "l"], "n": ["nn", "kn", "n"], "θ": ["th"], "ð": ["th"],
    "s": ["ss", "s", "c"], "z": ["zz", "z", "s"], "v": ["v"], "w": ["wh", "w"],
    "f": ["ph", "ff", "f"], "h": ["h"], "ɹ": ["rr", "wr", "r"], "d": ["dd", "d"],
    "t": ["tt", "t"], "k": ["ck", "k", "c"], "g": ["gg", "g"], "ŋ": ["ng"],
    "b": ["bb", "b"], "p": ["pp", "p"], "m": ["mm", "m"], "æ": ["a"],
    "ʃ": ["sh"], "tʃ": ["tch", "ch"], "dʒ": ["dge", "j", "g"],
}
# How to write the phone that was actually heard.
_WRITE = {
    "l": "l", "n": "n", "θ": "th", "ð": "th", "s": "s", "z": "z", "v": "v",
    "w": "w", "f": "f", "h": "h", "ɹ": "r", "d": "d", "t": "t", "k": "k",
    "g": "g", "ŋ": "ng", "b": "b", "p": "p", "m": "m", "ɛ": "e", "ʃ": "sh",
    "tʃ": "ch", "dʒ": "j",
}
# Friendly names for phones (instead of IPA).
NAME = {
    "θ": "th", "ð": "th", "ɹ": "r", "ŋ": "ng", "iː": "长音 ee", "ɪ": "短音 i",
    "æ": "a（张大嘴）", "ɛ": "e", "ʃ": "sh", "tʃ": "ch", "dʒ": "j", "ʒ": "zh",
}


def name(p: str) -> str:
    return NAME.get(p, p)


def _find(word: str, graphemes: list[str], where: str) -> tuple[int, str] | None:
    w = word.lower()
    for g in graphemes:
        i = w.find(g) if where != "last" else w.rfind(g)
        if i >= 0:
            return i, g
    return None


def sounded_like(word: str, kind: str, ref: str, hyp: str, initial: bool, final: bool) -> str | None:
    """A rough spelling of what the learner said: like -> nike, need -> nee."""
    w = word.lower()
    if kind == "word":
        return hyp or None
    where = "last" if final and not initial else "first"
    if kind == "ins":
        return f"{w}-er" if hyp in ("ə", "ʌ") else None
    hit = _find(w, _SPELL.get(ref, []), where)
    if not hit:
        return None
    i, g = hit
    if kind == "del":
        out = w[:i] + w[i + len(g):]
        # "like" minus k -> "lie" reads better than "lie" with a dangling e: fine as is.
        return out or None
    if kind == "sub" and hyp in _WRITE:
        return w[:i] + _WRITE[hyp] + w[i + len(g):]
    return None


_WORDS: set[str] | None = None
_SHORT_OK = set("no go so to do we he me be my by in on at it is up us an as or if of".split())


def _common_words() -> set[str]:
    """Common English words: whole-word tokens of Whisper's GPT-2 vocabulary
    (a proxy for frequency) that are also in the system dictionary."""
    import base64
    import glob
    toks: set[str] = set()
    for path in glob.glob(os.path.join(os.path.dirname(__import__("mlx_whisper").__file__),
                                       "assets", "gpt2.tiktoken")):
        with open(path) as f:
            for line in f:
                t = base64.b64decode(line.split()[0])
                if t[:1] == b" " and t[1:].isalpha() and t[1:].islower():
                    toks.add(t[1:].decode())
    dic: set[str] = set()
    if os.path.exists("/usr/share/dict/words"):
        with open("/usr/share/dict/words") as f:
            dic = {line.strip() for line in f if line[:1].islower()}
    both = toks & dic if toks and dic else toks or dic
    return {w for w in both if len(w) >= 3 or w in _SHORT_OK}


def is_real_word(w: str) -> bool:
    """Would a listener hear another, common word? ("think" -> "sink")"""
    global _WORDS
    if _WORDS is None:
        _WORDS = _common_words()
    return w in _WORDS


# ---------------------------------------------------------------- tips

# (ref, hyp) -> (what happened, action, self-check)
_PAIR_TIPS = {
    ("l", "n"): ("l 读成了 n", "舌尖顶住上门牙后面，让声音从舌头两边出来，不要走鼻子",
                 "捏住鼻子说，还能出声就对了"),
    ("n", "l"): ("n 读成了 l", "这是鼻音：舌尖顶住上门牙后面，声音从鼻子出来",
                 "捏住鼻子说，应该憋住发不出声才对"),
    ("θ", "s"): ("th 读成了 s", "舌尖伸出来，轻放在上下牙之间，往外吹气",
                 "对着镜子，能看到舌尖就对了"),
    ("θ", "f"): ("th 读成了 f", "是舌头碰牙齿，不是嘴唇碰牙齿：舌尖放在上下牙之间吹气",
                 "对着镜子，下嘴唇不该碰到牙齿"),
    ("θ", "t"): ("th 读成了 t", "舌尖放在上下牙之间，持续吹气，不要“爆”出来",
                 "气流应该能持续 2 秒"),
    ("ð", "d"): ("th 读成了 d", "舌尖放在上下牙之间，同时让喉咙振动",
                 "手摸喉咙能感到振动，镜子里能看到舌尖"),
    ("ð", "z"): ("th 读成了 z", "舌尖再往前伸到上下牙之间", "镜子里能看到舌尖就对了"),
    ("ð", "s"): ("th 读成了 s", "舌尖放在上下牙之间，同时让喉咙振动",
                 "手摸喉咙能感到振动"),
    ("ð", "l"): ("th 读成了 l", "舌尖放在上下牙之间，不要顶上颚", "镜子里能看到舌尖"),
    ("v", "w"): ("v 读成了 w", "上牙轻轻咬住下嘴唇，再发声", "下嘴唇应该感到发麻"),
    ("w", "v"): ("w 读成了 v", "嘴唇撅圆像吹蜡烛，牙齿别碰嘴唇", "镜子里牙齿不该碰到嘴唇"),
    ("f", "h"): ("f 读成了 h", "上牙轻咬下嘴唇，往外吹气", "手放嘴前，能感到一股细细的气"),
    ("h", "f"): ("h 读成了 f", "嘴巴放松张开，像哈气", "牙齿不该碰到嘴唇"),
    ("ɹ", "l"): ("r 读成了 l", "舌尖往后卷，悬空，不碰任何地方", "舌尖碰到上颚了就是 l"),
    ("l", "ɹ"): ("l 读成了 r", "舌尖顶住上门牙后面", "舌尖应该碰到上颚"),
    ("ŋ", "n"): ("ng 读成了 n", "舌根抬起顶住上颚后部，像说“嗯”", "张着嘴也能发出这个音才对"),
    ("n", "ŋ"): ("n 读成了 ng", "用舌尖顶住上门牙后面，不是舌根", "舌尖应该碰到上颚"),
    ("iː", "ɪ"): ("长音 ee 读短了", "嘴角往两边咧开像微笑，拖长一点", "比你觉得的再长一倍"),
    ("ɪ", "iː"): ("短音 i 读成了长音 ee", "嘴巴放松，又短又轻，介于“一”和“诶”之间",
                  "说得越快越对"),
    ("æ", "ɛ"): ("a 的嘴张得不够，听起来像 e", "下巴往下掉，嘴角往两边拉", "嘴里能放进两根手指"),
    ("z", "s"): ("z 读成了 s", "发音时让喉咙振动，像蜜蜂嗡嗡", "手摸喉咙能感到振动"),
    ("d", "t"): ("d 读成了 t", "让喉咙振动，轻轻带出声", "手摸喉咙能感到振动"),
}


@dataclass
class Point:
    word_idx: int
    word: str
    tag: str
    what: str              # one line, plain language
    action: str
    check: str
    like: str | None       # "sounded like" spelling
    real_word: bool        # ...and that is another real English word
    severity: float        # 0-1, from the phone score
    priority: float = 0.0
    brief: bool = False    # already explained this session: one-liner


def explain(issue, word: str, ref_phones: list[str], phone_score: float | None) -> Point:
    op = issue.op
    initial = bool(ref_phones) and op.ref == ref_phones[0]
    like = sounded_like(word, op.kind, op.ref, op.hyp, initial, op.final)
    if like == word.lower():
        like = None
    real = bool(like) and op.kind != "ins" and is_real_word(like)

    if issue.tag in WORD_TAGS:
        what = issue.message
        if issue.tag == "misread":
            action = "先看清这个词再读；如果确实看清了，可能是元音没读准，慢读一遍" \
                if "词尾" not in what else "词尾要读出来：它决定了单复数和时态"
            check = f"对照屏幕，一个词一个词指着读：{word}"
        elif issue.tag == "skipped":
            action = "放慢一点，每个词都读到，小词（a, the, to）也不能丢"
            check = ""
        else:
            action = "照着屏幕读，不要自己加词"
            check = ""
        return Point(issue.word, word, issue.tag, what, action, check,
                     op.hyp or None, issue.tag == "misread", 0.9)
    if (op.ref, op.hyp) in _PAIR_TIPS:
        what, action, check = _PAIR_TIPS[(op.ref, op.hyp)]
    elif issue.tag == "final_drop":
        what = f"词尾的 {name(op.ref)} 没读出来"
        action = f"最后的 {name(op.ref)} 要发出来，哪怕很轻"
        check = "录一遍听听，词尾有没有声音"
    elif issue.tag == "final_schwa":
        what = "词尾多了一个“额”"
        action = f"读到最后一个辅音立刻收住，别再带出“额”"
        check = "想象说完马上闭嘴"
    elif issue.tag == "consonant_drop":
        what = f"中间的 {name(op.ref)} 漏掉了"
        action = f"放慢一点，把 {name(op.ref)} 读出来"
        check = "一个音一个音慢读一遍，再加速"
    else:
        what = f"{name(op.ref)} 听起来像 {name(op.hyp)}"
        action = f"注意 {name(op.ref)} 的发音"
        check = ""
    sev = 1.0 - (phone_score / 100.0) if phone_score is not None else 0.6
    return Point(issue.word, word, issue.tag, what, action, check, like, real, sev)


# ---------------------------------------------------------------- session

@dataclass
class Session:
    explained: set = field(default_factory=set)   # (tag, ref, hyp) explained once already
    sentences: int = 0
    scores: list = field(default_factory=list)
    tags: dict = field(default_factory=dict)
    praised: int = 0
    last: dict | None = None    # what Enter replays: see cli.replay


def select(points: list[Point], priorities: dict[str, float], session: Session) -> tuple[list[Point], list[Point]]:
    """Most important first; returns (shown, the rest)."""
    for p in points:
        p.priority = priorities.get(p.tag, 0.05) + 0.5 * p.severity + (0.2 if p.real_word else 0)
        if p.tag in ("misread", "skipped"):
            p.priority += 1.0   # the meaning changed: always mention first
        elif p.tag == "extra":
            p.priority -= 0.5
    pts = sorted(points, key=lambda p: -p.priority)
    # One point per word: two problems in "think" read as one lesson at a time.
    seen, uniq = set(), []
    for p in pts:
        if p.word_idx not in seen:
            uniq.append(p)
            seen.add(p.word_idx)
    shown, rest = uniq[:MAX_SHOWN], uniq[MAX_SHOWN:]
    shown.sort(key=lambda p: p.word_idx)   # read in sentence order
    for p in shown:
        key = (p.tag, p.what, p.action)   # θ→s and ð→s read alike but are fixed differently
        p.brief = key in session.explained
        session.explained.add(key)
    return shown, rest


def praise(con, words: list[str], word_scores, issue_words: set[int]) -> str | None:
    """A word that went wrong before and is right now."""
    if con is None:
        return None
    for i, w in enumerate(words):
        if i in issue_words or i >= len(word_scores):
            continue
        sc = word_scores[i].score
        if sc != sc or sc < PRAISE_SCORE:   # NaN or not good enough
            continue
        row = con.execute(
            "SELECT kind, ref, hyp, tag FROM issue WHERE LOWER(word)=? ORDER BY ts DESC LIMIT 1",
            (w.lower(),)).fetchone()
        if row:
            kind, ref, hyp, tag = row
            ph = [p.phone for p in word_scores[i].phones]
            like = sounded_like(w, kind, ref, hyp, bool(ph) and ref == ph[0], bool(ph) and ref == ph[-1])
            before = f"（之前读成 “{like}”）" if like and like != w.lower() else ""
            return f"{w} 读对了！{before}"
    return None
