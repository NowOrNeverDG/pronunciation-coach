"""The user's pronunciation profile: accent priors + everything they have read.

Each tracked issue starts from the prior of the user's accent background and is
pulled toward the observed rate as data comes in (a Beta prior worth K
pseudo-opportunities). The result is rendered to a plain-text profile.md that
the user can read, back up, or later hand to an LLM for a coach-style summary.
"""
import json
import math
import os
import time
import tomllib
from dataclasses import dataclass, field

from .db import DB_PATH
from .tags import TAGS

HOME = os.path.dirname(DB_PATH)
SETTINGS_PATH = os.path.join(HOME, "settings.json")
PROFILE_PATH = os.path.join(HOME, "profile.md")
ACCENTS_DIR = os.path.join(os.path.dirname(__file__), "accents")

K = 10                 # prior strength, in pseudo-opportunities (real data wins fast)
DEFAULT_PRIOR = 0.05   # for issues the accent file doesn't mention
MIN_OPPS = 15          # below this we say "not enough data"
FOCUS_RATE = 0.12      # above this an issue is worth working on
SOLVED_RATE = 0.06
WEEK = 7 * 86400
MIN_WORDS_GUESS = 300  # words read before we guess the accent background
GUESS_MARGIN = 5.0     # log-likelihood lead needed over the chosen background


# ---------------------------------------------------------------- settings

def load_settings() -> dict | None:
    if not os.path.exists(SETTINGS_PATH):
        return None
    with open(SETTINGS_PATH) as f:
        return json.load(f)


def save_settings(s: dict):
    os.makedirs(HOME, exist_ok=True)
    with open(SETTINGS_PATH, "w") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)


def espeak_voice(settings: dict | None) -> str:
    return "en-gb" if settings and settings.get("target") == "uk" else "en-us"


# ---------------------------------------------------------------- accents

def load_accents() -> dict[str, dict]:
    out = {}
    for fn in sorted(os.listdir(ACCENTS_DIR)):
        if fn.endswith(".toml"):
            with open(os.path.join(ACCENTS_DIR, fn), "rb") as f:
                d = tomllib.load(f)
            out[d["id"]] = d
    return out


def priors(accent_id: str, accents: dict | None = None) -> dict[str, tuple[float, str]]:
    """tag -> (prior, note), following the parent chain; children override."""
    accents = accents or load_accents()
    chain = []
    a = accents.get(accent_id)
    while a:
        chain.append(a)
        a = accents.get(a.get("parent", ""))
    out: dict[str, tuple[float, str]] = {}
    for a in reversed(chain):
        for p in a.get("pattern", []):
            out[p["tag"]] = (float(p["prior"]), p.get("note", ""))
    return out


# ---------------------------------------------------------------- stats

@dataclass
class TagStat:
    tag: str
    prior: float
    note: str
    opps: int = 0
    errors: int = 0
    opps_recent: int = 0
    errors_recent: int = 0
    opps_before: int = 0
    errors_before: int = 0
    words: list[tuple[str, int]] = field(default_factory=list)

    @property
    def rate(self) -> float:
        return (self.prior * K + self.errors) / (K + self.opps)

    @property
    def enough(self) -> bool:
        return self.opps >= MIN_OPPS

    def trend(self) -> tuple[float, float] | None:
        """(rate before the last 7 days, rate in the last 7 days), if both known."""
        if self.opps_recent >= MIN_OPPS and self.opps_before >= MIN_OPPS:
            return self.errors_before / self.opps_before, self.errors_recent / self.opps_recent
        return None

    @property
    def priority(self) -> float:
        return self.rate * TAGS[self.tag].weight


def compute(con, settings: dict | None, now: float | None = None) -> dict[str, TagStat]:
    now = now or time.time()
    pri = priors(settings["accent"]) if settings and settings.get("accent") else {}
    stats = {t: TagStat(t, *pri.get(t, (DEFAULT_PRIOR, ""))) for t in TAGS}
    cut = now - WEEK

    # Phones of words that were misread or skipped are not chances to show an
    # accent habit: the learner said a different word.
    for phone, final, ts in con.execute("""
            SELECT p.phone, p.final, p.ts FROM phone_score p
            WHERE NOT EXISTS (SELECT 1 FROM issue i WHERE i.utterance_id = p.utterance_id
                              AND i.word_idx = p.word_idx AND i.tag IN ('misread', 'skipped'))"""):
        recent = ts >= cut
        for t, tag in TAGS.items():
            if tag.opportunity(phone, bool(final)):
                s = stats[t]
                s.opps += 1
                if recent:
                    s.opps_recent += 1
                else:
                    s.opps_before += 1

    for tag, ts in con.execute("SELECT tag, ts FROM issue"):
        if tag not in stats:
            continue
        s = stats[tag]
        s.errors += 1
        if ts >= cut:
            s.errors_recent += 1
        else:
            s.errors_before += 1

    for tag, w, c in con.execute(
            "SELECT tag, LOWER(word), COUNT(*) c FROM issue GROUP BY tag, LOWER(word) ORDER BY c DESC"):
        if tag in stats and len(stats[tag].words) < 5:
            stats[tag].words.append((w, c))
    # Errors can't exceed chances (e.g. a phone the scorer skipped); keep sane.
    for s in stats.values():
        s.opps = max(s.opps, s.errors)
    return stats


def retry_stats(con) -> dict[str, tuple[int, int]]:
    """tag -> (fixed on re-reading, still wrong on re-reading)."""
    issues: dict[int, dict[str, str]] = {}
    for uid, word, tag in con.execute("SELECT utterance_id, LOWER(word), tag FROM issue"):
        issues.setdefault(uid, {})[word] = tag
    out: dict[str, list[int]] = {}
    for uid, prev, sentence in con.execute(
            "SELECT id, retry_of, sentence FROM utterance WHERE retry_of IS NOT NULL"):
        now_words = {w.lower() for w in sentence.split()}
        now_bad = issues.get(uid, {})
        for word, tag in issues.get(prev, {}).items():
            if word not in now_words:
                continue
            c = out.setdefault(tag, [0, 0])
            c[1 if word in now_bad else 0] += 1
    return {t: (a, b) for t, (a, b) in out.items()}


# Minimal pairs to drill each issue: read each pair back to back.
DRILLS = {
    "n_l": "night / light · no / low · snow / slow · nine / line",
    "th": "think / sink · three / free · this / dis · thank / sank",
    "v_w": "vest / west · vine / wine · very / wary",
    "f_h": "fat / hat · fold / hold · feel / heel",
    "r_l": "right / light · rice / lice · road / load",
    "ng_n": "sing / sin · thing / thin · rang / ran",
    "vowel_length": "ship / sheep · live / leave · fit / feet",
    "ae": "bad / bed · man / men · sad / said",
    "voicing": "zoo / sue · bad / bat · eyes / ice",
    "final_drop": "need · night · work · stopped —— 每个词尾都要听得见",
    "final_schwa": "book · good · big · that —— 说完辅音立刻停",
}


def weak_form_rate(con) -> tuple[int, int]:
    """(function-word vowels read weak, function-word vowels read)."""
    row = con.execute(
        "SELECT COALESCE(SUM(weak),0), COUNT(weak) FROM phone_score WHERE weak IS NOT NULL").fetchone()
    return int(row[0]), int(row[1])


def guess_background(stats: dict[str, TagStat]) -> list[tuple[str, float]]:
    """Accent files ranked by how well they explain the observed errors (log-likelihood)."""
    accents = load_accents()
    scores = []
    for aid in accents:
        pri = priors(aid, accents)
        ll = 0.0
        for t, s in stats.items():
            if t == "consonant" or s.opps < 10:
                continue
            p = min(max(pri.get(t, (DEFAULT_PRIOR, ""))[0], 0.01), 0.99)
            ll += s.errors * math.log(p) + (s.opps - s.errors) * math.log(1 - p)
        scores.append((aid, ll))
    scores.sort(key=lambda x: -x[1])
    return scores


# ---------------------------------------------------------------- render

def _accent_label(a: dict) -> str:
    return f"{a['language']} · {a['name']}" if a.get("parent") else a["name"]


def _pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def render(con, settings: dict | None) -> str:
    stats = compute(con, settings)
    retries = retry_stats(con)
    accents = load_accents()
    n_utt, n_words = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(n_words),0) FROM utterance").fetchone()
    n_days = con.execute(
        "SELECT COUNT(DISTINCT date(ts, 'unixepoch', 'localtime')) FROM utterance").fetchone()[0]

    bg = "未设置（运行 coach setup）"
    if settings:
        a = accents.get(settings.get("accent", ""), {})
        bg = f"{_accent_label(a) if a else '未选'} · 目标{'英音' if settings.get('target') == 'uk' else '美音'}"

    L = [f"# 我的发音画像",
         "",
         f"更新于 {time.strftime('%Y-%m-%d %H:%M')}　·　背景：{bg}",
         f"累计：{n_days} 天，{n_utt} 句，{n_words} 个词",
         ""]

    tracked = [s for t, s in stats.items() if t != "consonant"]
    focus = sorted([s for s in tracked if s.rate >= FOCUS_RATE and (s.enough or s.prior >= FOCUS_RATE)],
                   key=lambda s: -s.priority)
    solved = [s for s in tracked if s.enough and s.rate < SOLVED_RATE and s.prior >= 0.15]
    unknown = [s for s in tracked if not s.enough and s.prior >= 0.15 and s not in focus]

    L.append("## 当前重点（按优先级）")
    if not focus:
        L.append("- 暂时没有明显问题 👍")
    for i, s in enumerate(focus, 1):
        name = TAGS[s.tag].name
        if s.enough:
            line = f"{i}. **{name}** — 估计错误率 {_pct(s.rate)}（{s.errors}/{s.opps} 次）"
            tr = s.trend()
            if tr:
                arrow = "↓" if tr[1] < tr[0] - 0.03 else "↑" if tr[1] > tr[0] + 0.03 else "→"
                line += f"，近 7 天 {arrow} {_pct(tr[0])} → {_pct(tr[1])}"
        else:
            line = f"{i}. **{name}** — 预判 {_pct(s.prior)}（来自口音背景，还在收集数据：{s.opps} 次）"
        L.append(line)
        if s.words:
            L.append(f"   - 最常错：{', '.join(w for w, _ in s.words)}")
        if s.note:
            L.append(f"   - 为什么：{s.note}")
        fixed, stuck = retries.get(s.tag, (0, 0))
        if fixed + stuck >= 3:
            if stuck / (fixed + stuck) >= 0.5:
                L.append(f"   - 🔁 提示后重读，{stuck}/{fixed + stuck} 次还是没改过来：这是肌肉习惯，"
                         f"光知道不够，需要专项练习")
            elif s.enough and s.rate >= FOCUS_RATE:
                L.append(f"   - 💡 提示后重读基本能读对（{fixed}/{fixed + stuck}），但自然朗读时还会忘："
                         f"巩固中，多读多提醒")
            else:
                L.append(f"   - ✨ 一点就通：提示后重读 {fixed}/{fixed + stuck} 次都改对了")
        if s.tag in DRILLS:
            L.append(f"   - 练习：{DRILLS[s.tag]}")

    L += ["", "## 已经没问题的"]
    if not solved:
        L.append("- （还没有。读得越多，这里越准）")
    for s in solved:
        L.append(f"- ✓ **{TAGS[s.tag].name}** — 预判 {_pct(s.prior)}，实际 {_pct(s.errors / s.opps)}"
                 f"（{s.errors}/{s.opps} 次）")

    if unknown:
        L += ["", "## 数据还不够的"]
        for s in unknown:
            L.append(f"- {TAGS[s.tag].name}：只遇到过 {s.opps} 次，需要 {MIN_OPPS} 次以上才能判断")

    reading = con.execute("""
        SELECT tag, COUNT(*), GROUP_CONCAT(DISTINCT LOWER(word)) FROM issue
        WHERE tag IN ('misread', 'skipped', 'extra') GROUP BY tag""").fetchall()
    if reading:
        names = {"misread": "读成了别的词", "skipped": "漏读", "extra": "多读"}
        L += ["", "## 朗读准确度（不计入口音统计）"]
        for tag, c, ws in reading:
            ex = ", ".join((ws or "").split(",")[:5])
            L.append(f"- {names[tag]}：{c} 次（每 100 词 {100 * c / max(n_words, 1):.1f} 次）"
                     + (f"　例：{ex}" if ex else ""))

    weak, total = weak_form_rate(con)
    if total >= 10:
        L += ["", "## 地道程度",
              f"- 弱读：功能词（to, a, of, and…）有 {_pct(weak / total)} 读成了弱读形式"
              f"（{weak}/{total}）。母语者在自然朗读中大多会弱读，这个比例越高越地道。"]

    g = guess_background(stats) if n_words >= MIN_WORDS_GUESS else []
    chosen = dict(g).get(settings.get("accent")) if settings else None
    if g and chosen is not None and g[0][0] != settings.get("accent") \
            and g[0][1] - chosen > GUESS_MARGIN:
        best = accents[g[0][0]]
        L += ["", "## 一个发现",
              f"- 你的错误模式最像 **{_accent_label(best)}** 背景的人，"
              f"和你选的背景不完全一致。这只是统计推断，仅供参考。"]

    return "\n".join(L) + "\n"


def write(con, settings: dict | None) -> str:
    md = render(con, settings)
    os.makedirs(HOME, exist_ok=True)
    with open(PROFILE_PATH, "w") as f:
        f.write(md)
    return md
