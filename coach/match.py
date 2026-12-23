"""Find which part of the on-screen text the user just read."""
import re
from dataclasses import dataclass

from rapidfuzz import fuzz

_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


def words(text: str) -> list[str]:
    return _WORD.findall(text)


@dataclass
class Match:
    words: list[str]   # reference words, as written on screen
    score: float       # 0-100 similarity between what was heard and the span


def best_span(heard: str, screen: str, min_score: float = 60.0) -> Match | None:
    """Slide a window over the screen words and pick the span most similar to
    the (rough) ASR transcript. ASR may itself 'fix' mispronunciations, which is
    fine: we only use it to locate the sentence."""
    h = [w.lower() for w in words(heard)]
    # Learners repeat a word while practicing ("novel, novel"): count it once.
    h = [w for k, w in enumerate(h) if k == 0 or w != h[k - 1]]
    s_disp = words(screen)
    s = [w.lower() for w in s_disp]
    if not h or not s:
        return None
    target = " ".join(h)
    n = len(h)
    best = (0.0, 0, 0)
    for L in range(max(1, n - 3), n + 4):
        for i in range(0, max(1, len(s) - L + 1)):
            sc = fuzz.ratio(target, " ".join(s[i:i + L]))
            if sc > best[0]:
                best = (sc, i, L)
    sc, i, L = best
    if sc < min_score:
        return None
    return Match(words=s_disp[i:i + L], score=sc)
