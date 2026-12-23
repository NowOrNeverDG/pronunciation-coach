# pronunciation-coach

**English** | [简体中文](README.zh-CN.md)

**Read anything on your Mac screen out loud. It works out which sentence you are reading and tells you, sound by sound, what to fix.**

Most pronunciation apps make you read *their* sentences. This one works with whatever you are already reading: an article, a paper, an email, a book in a PDF. It takes the text from your screen, listens, and gives feedback in plain words rather than phonetic symbols. Over time it learns the habits your accent brings with it.

Everything runs locally on your Mac. Your voice and your screen never leave your machine.

> **Status: early prototype.** It works end to end, but it has mostly been tuned with synthetic speech so far. Expect false alarms with real voices, and please [report them](../../issues).

## What it looks like

```
▶ I like to read a novel at night   64 分
  ✗ like — l 读成了 n，听起来像 “nike”
     👉 舌尖顶住上门牙后面，让声音从舌头两边出来，不要走鼻子
     🔍 自检：捏住鼻子说，还能出声就对了
  ✗ novel — n 读成了 l，听起来像 “lovel”
     👉 这是鼻音：舌尖顶住上门牙后面，声音从鼻子出来
  ⏎ 回车：对比播放　s⏎：整句对比
```

Then you read it again, and it shows what changed:

```
▶ I like to read a novel at night   96 分
  ↻ 重读这句（第 2 次，上次是刚才）
  like   “nike”   ●●○○○  32  →  ✓  ●●●●●  98   ✓ 改好了
  novel  “lovel”  ●○○○○  25  →  ✓  ●●●●●  92   ✓ 改好了
  整句   ██████░░░░  64  →  ██████████  96   +32
```

The interface is in Chinese for now; an English UI is on the roadmap.

## Features

- **Reads along with anything on screen.** It screenshots and OCRs your screen locally, then finds the sentence you just read, so there is no fixed lesson content.
- **Sound-level feedback.** It catches n/l, th, v/w, f/h, r/l, -ng/-n, long/short vowels, dropped final consonants, an extra "uh" after final consonants, and more. Every sound gets a 0–100 score.
- **Catches reading slips too.** It notices when you clearly say a *different* word ("sank" read as "sink", "books" read as "book", a skipped "to"). It checks the audio itself, so it doesn't just trust the speech recognizer.
- **Plain-language tips.** It tells you what the word *sounded like*, gives one physical action to fix it, and a quick self-check ("pinch your nose: if you can still say it, it's an l"). It shows at most two issues per sentence, most important first.
- **Knows your accent.** Pick your native language and region, and it starts from that background's typical habits: Hunan or Sichuan speakers mixing n/l, Cantonese speakers dropping final consonants, Japanese speakers mixing r/l. It then corrects those guesses with your real data.
- **Shows progress on retries.** Re-read a sentence, or just one word, and you get a before/after diff per word.
- **Hear the difference.** Press Enter to play your word, then the standard pronunciation, then a slowed-down version. After a retry it plays your last attempt and this one too.
- **A profile you can read.** `~/.pronunciation-coach/profile.md` lists your current focus areas, what you have already fixed, minimal pairs to drill, and how often you use natural weak forms.
- **American or British** target pronunciation.

## Install

Requires a Mac with Apple Silicon (M1 or later). It takes one command, with no Homebrew and no sudo:

```sh
curl -fsSL https://raw.githubusercontent.com/NowOrNeverDG/pronunciation-coach/main/install.sh | sh
```

The installer:

1. installs [uv](https://github.com/astral-sh/uv) if needed, then installs the `coach` command with its own isolated Python
2. downloads the speech models (about 1.7 GB, once). Downloads resume if interrupted. If huggingface.co is unreachable it falls back to hf-mirror.com, and if pypi.org is slow it falls back to a PyPI mirror
3. runs `coach doctor` to check the models, microphone and screen-recording permissions

On first use, macOS asks you to allow **Microphone** and **Screen Recording** for your terminal app.

To uninstall: `uv tool uninstall pronunciation-coach && rm -rf ~/.pronunciation-coach`

## Usage

```sh
coach listen        # start: open any English text and read it aloud; Ctrl+C ends with a summary
coach profile       # show your pronunciation profile
coach play          # list recent problem words; `coach play 3` replays one
coach setup         # change native language / region / US-UK target
coach doctor        # check installation and permissions
```

While `coach listen` is running:

| Key | Action |
|---|---|
| Enter | play your problem words, then the standard pronunciation, then the slow version |
| `s` + Enter | play your whole sentence, then the standard sentence |
| Ctrl+C | end the session and show a summary and your updated profile |

Other options:

```sh
coach listen -v                         # also show phonemes and per-sound scores
coach listen --text-file article.txt    # use a text file instead of the screen
coach check recording.m4a --text "I like to read a novel at night."
```

## How it works

```
microphone → split at pauses → Whisper (rough transcript, only used to find the sentence)
screen     → screenshot + macOS Vision OCR → fuzzy match → the sentence you are reading
sentence   → espeak-ng → expected phonemes
audio      → wav2vec2 phoneme model → the phonemes you actually said
           → CTC forced alignment → a 0–100 score and timing for every sound
compare    → accent issues, misread / skipped words → feedback ranked by your profile
```

It runs two independent checks and reports a problem only when both agree:

- the free phoneme decoding says a sound was wrong, *and* the forced-alignment score for that sound is low
- for a word that sounds like a different word: the transcript has a different word, *and* the audio fits that word clearly better than the one on screen

All data stays in `~/.pronunciation-coach/`: settings, history (SQLite), audio clips and the profile. Set `"save_audio": false` in `settings.json` to stop keeping recordings.

## Contributing an accent

Typical accent habits live in [`coach/accents/`](coach/accents/), one small TOML file per background:

```toml
id = "zh-hunan"
name = "湖南"
parent = "zh"            # inherits the general Chinese patterns
language = "中文"

[[pattern]]
tag = "n_l"              # see coach/tags.py
prior = 0.40             # rough share of chances where this mistake happens
note = "Most Xiang dialects merge n and l: night ↔ light, no ↔ low"
```

The current numbers are first estimates. If you know an accent well (your hometown, your students), a pull request that adds a file or corrects the numbers is very welcome.

## Limitations

- macOS on Apple Silicon only, used from the terminal. A native menu-bar app is planned.
- Tuned mostly on synthetic speech so far, so real-voice accuracy is still being measured.
- About 2–3 seconds of delay per sentence.
- Multi-column layouts can confuse the screen-text order.
- In connected speech, some differences can't be heard at all, for example "walk to" vs. "walked to". Native listeners can't tell these apart either.

## Roadmap

- English UI
- Linking, stress, rhythm and intonation feedback
- Coach-style written summaries of your progress
- Native macOS app (Core ML), then iPhone/iPad (camera reading of paper books) and Android

See [`docs/PRD.md`](docs/PRD.md) (in Chinese) for the full product notes.

## Development

```sh
git clone https://github.com/NowOrNeverDG/pronunciation-coach.git
cd pronunciation-coach
uv venv -p 3.12 && uv pip install -e .
.venv/bin/coach download
.venv/bin/python tests/test_scoring.py && .venv/bin/python tests/test_wordcheck.py
```

## License

Copyright (C) 2026 NowOrNeverDG

This program is free software: you can redistribute it and/or modify it under the terms of the GNU Affero General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version. See [LICENSE](LICENSE).

For commercial licensing outside the AGPL, contact the author.
