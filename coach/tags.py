"""Every kind of pronunciation issue we track, and what counts as a chance to make it.

An error rate needs a denominator: "30 wrong" means nothing without "out of 200
/l/ sounds read". `opportunity(phone, final)` says whether one reference phone
was a chance to make this kind of mistake.
"""
from dataclasses import dataclass
from typing import Callable

from .phonemes import is_vowel


@dataclass(frozen=True)
class Tag:
    id: str
    name: str                  # Chinese, shown to the user
    weight: float              # how much it hurts being understood (0-1)
    opportunity: Callable[[str, bool], bool]


def _ph(*ps):
    s = set(ps)
    return lambda p, final: p in s


def _final_consonant(p, final):
    return final and not is_vowel(p)


TAGS: dict[str, Tag] = {t.id: t for t in [
    Tag("n_l", "n / l 不分", 1.0, _ph("n", "l")),
    Tag("th", "th 发音", 0.5, _ph("θ", "ð")),
    Tag("v_w", "v / w 混淆", 0.7, _ph("v", "w")),
    Tag("f_h", "f / h 混淆", 0.8, _ph("f", "h")),
    Tag("r_l", "r / l 不分", 0.9, _ph("ɹ", "l")),
    Tag("ng_n", "前后鼻音", 0.6, _ph("ŋ", "n")),
    Tag("vowel_length", "长短元音", 0.6, _ph("iː", "ɪ")),
    Tag("ae", "/æ/ 开口不够", 0.4, _ph("æ")),
    Tag("voicing", "清浊不分", 0.5, _ph("z", "d", "b", "g", "v", "ð", "ʒ", "dʒ")),
    Tag("final_drop", "词尾辅音吞掉", 0.9, _final_consonant),
    Tag("final_schwa", "词尾加“额”", 0.6, _final_consonant),
    Tag("consonant_drop", "辅音漏读", 0.7, lambda p, f: not f and not is_vowel(p)),
    Tag("consonant", "其他辅音问题", 0.6, lambda p, f: not is_vowel(p)),
]}
