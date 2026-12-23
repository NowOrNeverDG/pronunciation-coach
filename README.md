# pronunciation-coach (v0 prototype)

Read **anything** on your screen out loud; it figures out which sentence you
are reading and tells you, phoneme by phoneme, what you mispronounced.

```
mic → pause detection → Whisper (rough transcript, only to locate the sentence)
screen → screenshot + macOS Vision OCR → candidate text
fuzzy match → reference sentence → espeak-ng IPA (what it should sound like)
audio → wav2vec2 phoneme model → IPA (what you actually said)
align the two → n/l, th, v/w, dropped final consonants, extra "uh", …
→ terminal feedback + ~/.pronunciation-coach/history.db
```

Everything runs locally. In `listen`, press Enter to hear your word vs the standard one.

## Install

macOS on Apple Silicon (M1 or later). One command, no Homebrew, no sudo:

```sh
curl -fsSL https://raw.githubusercontent.com/NowOrNeverDG/pronunciation-coach/main/install.sh | sh
```

It installs the `coach` command with its own Python, downloads the speech
models (~1.7 GB, resumable, falls back to hf-mirror.com if huggingface.co is
unreachable, and to a PyPI mirror if pypi.org is), then runs `coach doctor`.
On first use macOS asks for **Microphone** and **Screen Recording** permission
for your terminal.

Uninstall: `uv tool uninstall pronunciation-coach && rm -rf ~/.pronunciation-coach`

### Development

```sh
uv venv -p 3.12 && uv pip install -e .
coach download
.venv/bin/python tests/test_scoring.py && .venv/bin/python tests/test_wordcheck.py
```

## Use

```sh
coach setup              # 3 questions: native language, region, US/UK target
coach listen -v          # read anything on screen
coach listen --text-file article.txt   # without screen OCR
coach check rec.m4a --text "I like to read a novel at night."
coach play               # replay recent problem words: yours vs standard
coach profile            # your profile -> ~/.pronunciation-coach/profile.md
```

Accent priors live in [`coach/accents/`](coach/accents/) — one TOML file per background.
Contributions welcome. Product doc: [`docs/PRD.md`](docs/PRD.md).

## Not yet

Linking / stress / intonation, LLM summaries, menu-bar UI.

## License

Copyright (C) 2026 NowOrNeverDG

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU Affero General Public License as published by the Free
Software Foundation, either version 3 of the License, or (at your option) any
later version. See [LICENSE](LICENSE).

For commercial licensing outside the AGPL, contact the author.

