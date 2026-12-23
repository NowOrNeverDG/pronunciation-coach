"""Reference phonemes (espeak-ng), heard phonemes (wav2vec2), and their alignment."""
import os
from dataclasses import dataclass, field

import numpy as np

PHONE_MODEL = "wav2vec2-lv-60-espeak-cv-ft"   # see models.py
SR = 16000

# ---------------------------------------------------------------- reference

_ESPEAK_LIBS = [
    "/opt/homebrew/lib/libespeak-ng.dylib",
    "/usr/local/lib/libespeak-ng.dylib",
]


def _setup_espeak():
    from phonemizer.backend.espeak.wrapper import EspeakWrapper
    if os.environ.get("PHONEMIZER_ESPEAK_LIBRARY"):
        return
    try:  # bundled with the pip package: no Homebrew needed
        import espeakng_loader
        EspeakWrapper.set_library(espeakng_loader.get_library_path())
        EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
        return
    except ImportError:
        pass
    for lib in _ESPEAK_LIBS:
        if os.path.exists(lib):
            EspeakWrapper.set_library(lib)
            return


_backends: dict = {}


def reference_phones(words: list[str], voice: str = "en-us") -> list[list[str]]:
    """IPA phones for each word. voice: "en-us" (American) or "en-gb" (British)."""
    from phonemizer.backend import EspeakBackend
    from phonemizer.separator import Separator
    if voice not in _backends:
        _setup_espeak()
        _backends[voice] = EspeakBackend(voice, with_stress=False)
    sep = Separator(phone=" ", word="", syllable="")
    out = _backends[voice].phonemize([w.lower() for w in words], separator=sep, strip=True)
    return [normalize(o.split()) for o in out]


# ---------------------------------------------------------------- recognizer

_model = None
_proc = None


def _load():
    global _model, _proc
    if _model is None:
        import torch
        from transformers import AutoProcessor, Wav2Vec2ForCTC
        from . import models
        d = models.path(PHONE_MODEL)
        _proc = AutoProcessor.from_pretrained(d)
        _model = Wav2Vec2ForCTC.from_pretrained(d).eval()
        if torch.backends.mps.is_available():
            _model = _model.to("mps")


PAD_S = 0.5          # silence added around each clip
FRAME_S = 0.02       # one model output frame = 20 ms


@dataclass
class Acoustics:
    """Per-frame log-probabilities over the model's phone vocabulary."""
    logp: np.ndarray     # (frames, vocab), log-softmax
    vocab: list[str]     # id -> token
    blank: int


def acoustics(audio: np.ndarray) -> Acoustics:
    import torch
    _load()
    # The model misreads speech that starts/ends right at the edge of the clip.
    pad = np.zeros(int(SR * PAD_S), dtype=np.float32)
    audio = np.concatenate([pad, audio.astype(np.float32), pad])
    inputs = _proc(audio, sampling_rate=SR, return_tensors="pt")
    x = inputs.input_values.to(_model.device)
    with torch.no_grad():
        logits = _model(x).logits[0].float().cpu()
    logp = torch.log_softmax(logits, dim=-1).numpy()
    tok = _proc.tokenizer
    vocab = tok.convert_ids_to_tokens(list(range(logp.shape[1])))
    return Acoustics(logp=logp, vocab=vocab, blank=tok.pad_token_id)


def heard_phones(ac: Acoustics) -> list[str]:
    """What phones were actually pronounced (no dictionary, no language model,
    so it does not 'auto-correct' mispronunciations the way ASR does)."""
    ids = ac.logp.argmax(axis=1)
    out, prev = [], -1
    for i in ids:
        if i != prev and i != ac.blank and not ac.vocab[i].startswith("<"):
            out.append(ac.vocab[i])
        prev = i
    return normalize(out)


# ---------------------------------------------------------------- normalize

# Differences that the two systems disagree on but that are not pronunciation
# errors (notation differences between espeak's dictionary and the model).
_NORM = {
    "r": "ɹ", "ɾ": "t", "ɐ": "ə", "ᵻ": "ɪ", "ɜ": "ɜː", "i": "iː", "u": "uː",
    "ɑ": "ɑː", "ɔ": "ɔː", "e": "ɛ", "ɡ": "g", "ʔ": "t", "əl": "l", "ɫ": "l",
    "o": "oʊ", "ɒ": "ɑː", "tʃ": "tʃ", "dʒ": "dʒ",
}


def normalize(phones: list[str]) -> list[str]:
    out = []
    for p in phones:
        # Drop stress marks and tone digits (the model is multilingual).
        p = "".join(c for c in p if c not in "ˈˌ" and not c.isdigit())
        if not p:
            continue
        if p == "ɚ":
            out += ["ə", "ɹ"]
            continue
        if p == "ɝ":
            out += ["ɜː", "ɹ"]
            continue
        # r-colored vowels: espeak writes "ɑːɹ" as one phone, the model often
        # emits "ɑː" + "ɹ". Split so both sides agree.
        if len(p) > 1 and p.endswith("ɹ"):
            out += [_NORM.get(p[:-1], p[:-1]), "ɹ"]
            continue
        out.append(_NORM.get(p, p))
    return out


VOWELS = set("iːɪɛæɑːɔːʊuːʌəɜː") | {"eɪ", "aɪ", "ɔɪ", "aʊ", "oʊ", "iː", "uː", "ɑː", "ɔː", "ɜː", "ɪə", "ɛə", "ʊə"}


def is_vowel(p: str) -> bool:
    return p in VOWELS or p[0] in "iɪɛæɑɔʊuʌəɜaeoɒ"


# ---------------------------------------------------------------- alignment

@dataclass
class Op:
    kind: str          # "sub" | "del" (not pronounced) | "ins" (extra sound)
    word: int          # index of the reference word
    ref: str = ""
    hyp: str = ""
    final: bool = False  # ref phone is the last phone of its word
    nxt: str = ""        # the ref phone after this one in the same word


def _sub_cost(a: str, b: str) -> float:
    if a == b:
        return 0.0
    if is_vowel(a) and is_vowel(b):
        return 0.6  # vowels drift; don't let them dominate the alignment
    return 1.0


def align(ref_words: list[list[str]], hyp: list[str]) -> list[Op]:
    ref, owner, last, nxt = [], [], [], []
    for wi, ph in enumerate(ref_words):
        for k, p in enumerate(ph):
            ref.append(p)
            owner.append(wi)
            last.append(k == len(ph) - 1)
            nxt.append(ph[k + 1] if k + 1 < len(ph) else "")
    n, m = len(ref), len(hyp)
    D = np.zeros((n + 1, m + 1))
    D[:, 0] = np.arange(n + 1)
    D[0, :] = np.arange(m + 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i, j] = min(D[i - 1, j] + 1, D[i, j - 1] + 1,
                          D[i - 1, j - 1] + _sub_cost(ref[i - 1], hyp[j - 1]))
    ops: list[Op] = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and np.isclose(D[i, j], D[i - 1, j - 1] + _sub_cost(ref[i - 1], hyp[j - 1])):
            if ref[i - 1] != hyp[j - 1]:
                ops.append(Op("sub", owner[i - 1], ref[i - 1], hyp[j - 1], last[i - 1], nxt[i - 1]))
            i, j = i - 1, j - 1
        elif i > 0 and np.isclose(D[i, j], D[i - 1, j] + 1):
            ops.append(Op("del", owner[i - 1], ref=ref[i - 1], final=last[i - 1]))
            i -= 1
        else:
            # Extra sound: attribute it to the word it follows.
            w = owner[i - 1] if i > 0 else 0
            ops.append(Op("ins", w, hyp=hyp[j - 1], final=(i > 0 and last[i - 1])))
            j -= 1
    ops.reverse()
    return ops


# ---------------------------------------------------------------- diagnosis

@dataclass
class Issue:
    word: int
    tag: str           # stable category id, used for the long-term profile
    message: str       # Chinese, shown to the user
    op: Op = field(repr=False, default=None)


_PAIRS = {
    ("l", "n"): ("n_l", "/l/ 读成了 /n/：舌尖抵上齿龈，但让气流从舌头两侧出来，不要走鼻腔"),
    ("n", "l"): ("n_l", "/n/ 读成了 /l/：这是鼻音，气流要从鼻腔出来，可以捏住鼻子感受一下"),
    ("θ", "s"): ("th", "th /θ/ 读成了 /s/：舌尖轻放在上下齿之间吹气"),
    ("θ", "f"): ("th", "th /θ/ 读成了 /f/：是舌头和牙齿摩擦，不是嘴唇"),
    ("θ", "t"): ("th", "th /θ/ 读成了 /t/：舌尖放在齿间，持续吹气，不要爆破"),
    ("ð", "d"): ("th", "th /ð/ 读成了 /d/：舌尖放在齿间，振动声带持续发音"),
    ("ð", "s"): ("th", "th /ð/ 读成了 /s/：舌尖放在齿间，并且振动声带"),
    ("ð", "z"): ("th", "th /ð/ 读成了 /z/：舌尖要伸到齿间"),
    ("ð", "l"): ("th", "th /ð/ 读成了 /l/：舌尖放在齿间，不要抵上齿龈"),
    ("v", "w"): ("v_w", "/v/ 读成了 /w/：上齿轻咬下唇，不要圆唇"),
    ("w", "v"): ("v_w", "/w/ 读成了 /v/：双唇收圆，牙齿不要碰嘴唇"),
    ("f", "h"): ("f_h", "/f/ 读成了 /h/：上齿咬下唇吹气"),
    ("h", "f"): ("f_h", "/h/ 读成了 /f/：嘴巴放松，从喉咙呼气"),
    ("iː", "ɪ"): ("vowel_length", "长元音 /iː/ 读短了：嘴角向两边拉，拖长一点"),
    ("ɪ", "iː"): ("vowel_length", "短元音 /ɪ/ 读成了长音 /iː/：放松、短促"),
    ("æ", "ɛ"): ("ae", "/æ/ 开口不够，读成了 /ɛ/：下巴再往下放，嘴角往两边咧"),
    ("ɹ", "l"): ("r_l", "/r/ 读成了 /l/：舌尖不要碰上颚，向后卷"),
    ("l", "ɹ"): ("r_l", "/l/ 读成了 /r/：舌尖抵住上齿龈"),
    ("ŋ", "n"): ("ng_n", "后鼻音 /ŋ/ 读成了前鼻音 /n/：舌根抬起抵住软腭"),
    ("n", "ŋ"): ("ng_n", "前鼻音 /n/ 读成了后鼻音 /ŋ/：用舌尖，不要用舌根"),
    ("z", "s"): ("voicing", "/z/ 读成了清音 /s/：声带要振动"),
    ("d", "t"): ("voicing", "/d/ 读成了清音 /t/：声带要振动"),
}


def diagnose(ref_words: list[list[str]], ops: list[Op]) -> list[Issue]:
    issues = []
    for op in ops:
        if op.kind == "sub":
            if (op.ref, op.hyp) == ("t", "d"):
                continue  # American flap t ("better", "at it"): native, not an error
            if {op.ref, op.hyp} == {"ɪ", "iː"} and op.nxt == "ɹ":
                continue  # before r ("near", "here") the two merge for natives too
            hit = _PAIRS.get((op.ref, op.hyp))
            if hit:
                issues.append(Issue(op.word, hit[0], hit[1], op))
            elif not is_vowel(op.ref) and not is_vowel(op.hyp):
                issues.append(Issue(op.word, "consonant", f"/{op.ref}/ 听起来像 /{op.hyp}/", op))
            # Other vowel substitutions are too noisy to report in v0.
        elif op.kind == "del":
            if is_vowel(op.ref):
                continue
            if op.final:
                issues.append(Issue(op.word, "final_drop", f"词尾的 /{op.ref}/ 没读出来（吞音）", op))
            else:
                issues.append(Issue(op.word, "consonant_drop", f"/{op.ref}/ 没读出来", op))
        elif op.kind == "ins":
            if op.final and op.hyp in ("ə", "ʌ"):
                issues.append(Issue(op.word, "final_schwa", "词尾多加了一个“额”音：辅音结尾要干净收住", op))
    return issues
