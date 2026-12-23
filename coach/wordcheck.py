"""Word-level reading errors: a different word said clearly ("sank" -> "sink"),
a word skipped, a word added.

Phone-level checks can't see these: "sink" said perfectly looks like "sank"
with a slightly off vowel, and vowel substitutions are deliberately not
reported (too noisy). So we use two independent signals and require both:

1. the rough transcript has a different word than the screen text;
2. acoustic evidence: force-align the audio against the sentence with the
   transcript's word swapped in. If that alternative fits clearly better than
   the on-screen word, the learner really said the other word. This guards
   against Whisper mishearing, which would otherwise blame the learner.
"""
import difflib
import re

from .phonemes import Issue, Op, reference_phones
from . import scoring

ALT_MARGIN = 15.0      # alternative word must score this much better...
REF_BELOW = 75.0       # ...and the on-screen word must score below this
SKIP_BELOW = 40.0      # a missing word that also scores this low was skipped
FILLERS = {"um", "uh", "er", "erm", "ah", "eh", "hmm", "mm", "oh"}

_W = re.compile(r"[a-z]+(?:'[a-z]+)?")


def _norm(text: str) -> list[str]:
    ws = _W.findall(text.lower())
    return [w for k, w in enumerate(ws) if k == 0 or w != ws[k - 1]]


def morphology_hint(ref: str, said: str) -> str | None:
    """Common reading slips of word endings."""
    r, s = ref.lower(), said.lower()
    for suf, what in (("es", "-es"), ("s", "-s"), ("ed", "-ed"), ("d", "-ed"), ("ing", "-ing")):
        if r == s + suf:
            return f"漏读了词尾的 {what}（{ref} 不是 {said}）"
        if s == r + suf:
            return f"多读了词尾的 {what}（这里是 {ref}，不是 {said}）"
    # Same stem, different ending: walks -> walked.
    def stem(w):
        for suf in ("ing", "ed", "es", "s", "d"):
            if w.endswith(suf) and len(w) - len(suf) >= 2:
                return w[: -len(suf)], suf
        return w, ""
    (rs, rsuf), (ss, ssuf) = stem(r), stem(s)
    if rs == ss and rsuf != ssuf:
        end = lambda x: f"-{x}" if x else "原形"
        return f"词尾读错了：这里是 {ref}（{end(rsuf)}），你读成了 {said}（{end(ssuf)}）"
    return None


def check(ref_words: list[str], heard_text: str, ref_phones: list[list[str]], ac,
          word_scores: list, voice: str = "en-us") -> list[Issue]:
    ref = [w.lower() for w in ref_words]
    said = _norm(heard_text)
    if not said or not ref:
        return []
    issues: list[Issue] = []
    sm = difflib.SequenceMatcher(None, ref, said, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        n = min(i2 - i1, j2 - j1) if tag == "replace" else 0
        # Substitutions, paired position by position.
        for k in range(n):
            i, j = i1 + k, j1 + k
            iss = _substitution(i, said[j], ref_words, ref_phones, ac, word_scores, voice)
            if iss:
                issues.append(iss)
        # Words on screen that were not said.
        for i in range(i1 + n, i2):
            sc = word_scores[i].score if i < len(word_scores) else float("nan")
            if sc == sc and sc < SKIP_BELOW:
                issues.append(Issue(i, "skipped", f"漏读了 {ref_words[i]}",
                                    Op("word", i, ref=ref_words[i], hyp="")))
        # Words said that are not on screen.
        for j in range(j1 + n, j2):
            if j1 == 0 or j2 == len(said) or i1 == 0 or i1 >= len(ref):
                break
            w = said[j]
            if w in FILLERS or len(w) < 2:
                continue
            at = min(max(i1 - 1, 0), len(ref_words) - 1)
            issues.append(Issue(at, "extra", f"多读了 “{w}”", Op("word", at, ref="", hyp=w)))
    return issues


def _variants(w: str) -> list[str]:
    """Whisper's language model 'fixes' grammar: "ship sink slowly" comes back
    as "ship sinks", "walk to" as "walked to". So also try the word's simple
    inflections and let the audio decide which one was said."""
    out = [w]
    for suf in ("ing", "ed", "es", "s", "d"):
        if w.endswith(suf) and len(w) - len(suf) >= 2:
            out.append(w[: -len(suf)])
    out += [w + "s", w + "ed"]
    seen, uniq = set(), []
    for v in out:
        if v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq


def _substitution(i, alt, ref_words, ref_phones, ac, word_scores, voice) -> Issue | None:
    if not alt.isalpha():
        return None
    cur = word_scores[i].score if i < len(word_scores) else float("nan")
    if cur != cur or cur >= REF_BELOW:
        return None
    try:
        cand = _variants(alt)
        cand_ph = reference_phones(cand, voice)
    except Exception:
        return None
    best, best_sc = None, float("-inf")
    for w, ph in zip(cand, cand_ph):
        # Same sound, different spelling (to/two, colour/color): not a reading error.
        if w == ref_words[i].lower() or ph == ref_phones[i] or not ph:
            continue
        words2, phones2 = list(ref_words), list(ref_phones)
        words2[i], phones2[i] = w, ph
        sc = scoring.score(words2, phones2, ac)[i].score
        if sc == sc and sc > best_sc:
            best, best_sc = w, sc
    if best is None or best_sc < cur + ALT_MARGIN:
        return None
    alt = best
    msg = morphology_hint(ref_words[i], alt) or f"这里是 {ref_words[i]}，你读成了 “{alt}”"
    return Issue(i, "misread", msg, Op("word", i, ref=ref_words[i], hyp=alt))
