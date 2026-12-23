"""Run: .venv/bin/python tests/test_scoring.py  (no models needed)"""
import numpy as np

from coach.scoring import _viterbi


def test_viterbi_long_sentence():
    # >127 states used to overflow the int8 backtrace (OverflowError).
    K, T = 150, 600
    rng = np.random.default_rng(0)
    L = np.log(rng.uniform(0.01, 1, (T, K)))
    blank = np.log(rng.uniform(0.01, 1, T))
    same = np.zeros(K, dtype=bool)
    path = _viterbi(L, blank, same)
    phones = sorted({(s - 1) // 2 for s in path if s % 2 == 1})
    assert phones == list(range(K)), "every phone must get at least one frame"
    assert all(np.diff(path) >= 0), "alignment must move forward"


if __name__ == "__main__":
    test_viterbi_long_sentence()
    print("ok")
