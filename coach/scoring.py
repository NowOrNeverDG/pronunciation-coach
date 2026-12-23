"""Per-phone 0-100 scores ("goodness of pronunciation") and word timings.

We force-align the *reference* phones to the model's per-frame probabilities
(CTC Viterbi). Each reference phone gets the frames where it most plausibly was
said; its score is how strongly the model believed it was that phone there,
versus the best competing phone. Unlike right/wrong, this moves continuously,
so a retry that is "closer but not there yet" shows up.
"""
from dataclasses import dataclass, field

import numpy as np

from .phonemes import FRAME_S, PAD_S, Acoustics, is_vowel, normalize

# Function words that natives usually reduce ("to" -> /tə/, "a" -> /ə/).
# Their vowels also accept a reduced vowel, so a native-like weak form is not
# penalized. Which form was used is recorded for later native-ness feedback.
FUNCTION_WORDS = set("""
a an the to of and or but for from at as by in on with
is are was were be been am do does did have has had can could will would shall should must
i you he she it we they me him her us them my your his its our their
that than there some
""".split())
REDUCED = ("ə", "ɪ", "ʊ")

NEG = -1e9


@dataclass
class PhoneScore:
    phone: str
    score: float          # 0-100
    sounded_like: str     # best competing phone at the scored frame
    start: float          # seconds into the original (unpadded) clip
    end: float
    weak: bool | None = None  # function-word vowel: read reduced? (None: not applicable)


@dataclass
class WordScore:
    word: str
    score: float
    start: float
    end: float
    phones: list[PhoneScore] = field(default_factory=list)


_accept_cache: dict[int, dict[str, list[int]]] = {}


def _accept(vocab: list[str]) -> dict[str, list[int]]:
    """normalized phone -> every model token id that means that phone."""
    key = len(vocab)
    if key not in _accept_cache:
        m: dict[str, list[int]] = {}
        for i, t in enumerate(vocab):
            if t.startswith("<"):
                continue
            n = normalize([t])
            if len(n) == 1:
                m.setdefault(n[0], []).append(i)
        _accept_cache[key] = m
    return _accept_cache[key]


def _viterbi(L: np.ndarray, blank: np.ndarray, same_as_prev: np.ndarray) -> np.ndarray:
    """CTC forced alignment. L: (T, K) log-prob of each ref phone per frame.
    Returns the state per frame; state 2k+1 = phone k, even states = blank."""
    T, K = L.shape
    S = 2 * K + 1
    emit = np.full((T, S), NEG)
    emit[:, 0::2] = blank[:, None]
    emit[:, 1::2] = L
    D = np.full((T, S), NEG)
    bp = np.zeros((T, S), dtype=np.int8)
    D[0, 0] = emit[0, 0]
    D[0, 1] = emit[0, 1]
    # A skip over a blank is allowed into phone k unless phone k == phone k-1.
    can_skip = np.zeros(S, dtype=bool)
    can_skip[3::2] = ~same_as_prev[1:]
    for t in range(1, T):
        stay = D[t - 1]
        step = np.concatenate([[NEG], D[t - 1, :-1]])
        skip = np.where(can_skip, np.concatenate([[NEG, NEG], D[t - 1, :-2]]), NEG)
        cand = np.stack([stay, step, skip])
        bp[t] = cand.argmax(0)
        D[t] = cand.max(0) + emit[t]
    s = S - 1 if D[T - 1, S - 1] >= D[T - 1, S - 2] else S - 2
    path = np.empty(T, dtype=int)
    for t in range(T - 1, -1, -1):
        path[t] = s
        s -= int(bp[t, s])
    return path


def score(ref_words: list[str], ref_phones: list[list[str]], ac: Acoustics) -> list[WordScore]:
    acc = _accept(ac.vocab)
    flat, owner, ids, reducible = [], [], [], []
    for wi, ph in enumerate(ref_phones):
        func = ref_words[wi].lower() in FUNCTION_WORDS
        for p in ph:
            if p not in acc:      # phones the model has no token for are skipped
                continue
            ok = list(acc[p])
            red = func and is_vowel(p)
            if red:
                for r in REDUCED:
                    ok += acc.get(r, [])
            flat.append(p)
            owner.append(wi)
            ids.append(sorted(set(ok)))
            reducible.append(red)
    words = [WordScore(w, float("nan"), float("nan"), float("nan")) for w in ref_words]
    if not flat or ac.logp.shape[0] < 2 * len(flat) + 1:
        return words

    lp = ac.logp
    L = np.stack([np.logaddexp.reduce(lp[:, i], axis=1) for i in ids], axis=1)
    same = np.array([i > 0 and flat[i] == flat[i - 1] for i in range(len(flat))])
    path = _viterbi(L, lp[:, ac.blank], same)

    nonspecial = np.array([not t.startswith("<") for t in ac.vocab])
    for k, p in enumerate(flat):
        frames = np.where(path == 2 * k + 1)[0]
        best, alt, f_best = 0.0, p, frames[0]
        for f in frames:
            pt = float(np.exp(L[f, k]))
            comp = lp[f].copy()
            comp[ids[k]] = NEG
            comp[~nonspecial] = NEG
            j = int(comp.argmax())
            pc = float(np.exp(comp[j]))
            s = pt / (pt + pc + 1e-9)
            # Require some absolute evidence too: a deleted phone gets a frame
            # where *everything* non-blank is unlikely, which isn't "correct".
            s *= min(1.0, pt / 0.2)
            if s >= best:
                best, f_best = s, f
                alt = p if pt >= pc else ac.vocab[j]
        alt_n = normalize([alt])
        weak = None
        if reducible[k]:
            # Which accepted variant won at the scored frame: full or reduced?
            full = float(np.logaddexp.reduce(lp[f_best, acc[p]]))
            redl = [lp[f_best, i] for r in REDUCED for i in acc.get(r, []) if r != p]
            weak = bool(redl) and max(redl) > full
        w = words[owner[k]]
        w.phones.append(PhoneScore(
            phone=p, score=100 * best, weak=weak,
            sounded_like=alt_n[0] if alt_n else alt,
            start=frames[0] * FRAME_S - PAD_S, end=(frames[-1] + 1) * FRAME_S - PAD_S))
    for w in words:
        if w.phones:
            # Half mean, half worst phone: one badly wrong sound should drag
            # the word down ("like" said as "Nike" is not a 65/100 word).
            sc = [ps.score for ps in w.phones]
            w.score = float(0.5 * np.mean(sc) + 0.5 * min(sc))
            w.start, w.end = w.phones[0].start, w.phones[-1].end
    return words


def sentence_score(words: list[WordScore]) -> float:
    vals = [w.score for w in words if not np.isnan(w.score)]
    return float(np.mean(vals)) if vals else float("nan")


CONFIRM_BELOW = 70.0


def confirm(issues, words: list[WordScore], below: float = CONFIRM_BELOW):
    """Keep an issue only if the forced-alignment score agrees the phone was off.
    The free phone decoder sometimes misses a sound that is clearly there; two
    independent signals agreeing cuts false alarms. Extra sounds (insertions)
    have no reference phone to score, so they pass through."""
    out = []
    for i in issues:
        if i.op is None or i.op.kind == "ins":
            out.append(i)
            continue
        same = [p.score for p in words[i.word].phones if p.phone == i.op.ref]
        if not same or min(same) < below:
            out.append(i)
    return out
