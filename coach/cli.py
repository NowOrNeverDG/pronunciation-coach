"""coach setup | coach listen | coach check AUDIO --text "..." | coach profile"""
import argparse
import os
import sys
import time

from . import db, profile
from .match import Match, best_span, words

GRAY, RED, YEL, GRN, END = "\033[90m", "\033[91m", "\033[93m", "\033[92m", "\033[0m"


def analyze(audio, screen: str | None, con=None, verbose=False, voice="en-us",
            session: "feedback.Session | None" = None, settings=None):
    from . import asr, phonemes, playback, retry, scoring, wordcheck
    from . import feedback as fb

    session = session or fb.Session()
    t0 = time.time()
    heard_text = asr.transcribe(audio)
    if not heard_text:
        return
    # A re-reading of what was just corrected? Check that before the screen, so
    # a lone "like" is tied to the sentence it came from.
    prev, partial = None, False
    rec = retry.find_recent(con, heard_text)
    if rec:
        prev, m = rec
        partial = len(m.words) < len(prev.words) - 1
    else:
        m = best_span(heard_text, screen) if screen else None
        if m:
            prev = retry.find_same_sentence(con, m.words)
    free = m is None
    if free:
        # Not reading on-screen text (free speech): fall back to the transcript.
        # Less reliable, because ASR already "auto-corrects" what it hears.
        m = Match(words=words(heard_text), score=0.0)
    if not m.words:
        return

    ref = phonemes.reference_phones(m.words, voice)
    ac = phonemes.acoustics(audio)
    heard = phonemes.heard_phones(ac)
    ops = phonemes.align(ref, heard)
    issues = phonemes.diagnose(ref, ops)
    scores = scoring.score(m.words, ref, ac)
    issues = scoring.confirm(issues, scores)
    # Word-level reading errors (sank -> sink, skipped "to"). A misread or
    # skipped word replaces any phone-level complaints about that word.
    w_issues = wordcheck.check(m.words, heard_text, ref, ac, scores, voice)
    replaced = {i.word for i in w_issues if i.tag in ("misread", "skipped")}
    issues = w_issues + [i for i in issues if i.word not in replaced]
    total = scoring.sentence_score(scores)

    # Explain each issue in plain language, then keep the most important few.
    points = []
    for i in issues:
        ph = [p for p in scores[i.word].phones if p.phone == i.op.ref] if i.op.kind != "ins" else []
        points.append(fb.explain(i, m.words[i.word], ref[i.word], min(p.score for p in ph) if ph else None))
    pri = {}
    if con is not None:
        pri = {t: st.priority for t, st in profile.compute(con, settings).items()}
    shown, rest = fb.select(points, pri, session)
    good = fb.praise(con, m.words, scores, {p.word_idx for p in points})

    # ---- render
    red = {p.word_idx for p in shown}
    yel = {p.word_idx for p in rest}
    sent = " ".join(f"{RED}{w}{END}" if k in red else f"{YEL}{w}{END}" if k in yel else w
                    for k, w in enumerate(m.words))
    color = GRN if total >= 85 else YEL if total >= 65 else RED
    print(f"\n▶ {sent}   {color}{total:.0f} 分{END}")
    if free:
        print(f"  {YEL}（屏幕上没找到这句，按自由说话处理，准确度较低）{END}")
    rows = []
    if prev:
        rows, before, after = retry.diff(con, prev, m.words, scores, points)
        print(retry.render(prev, rows, before, after, partial))
        shown, good = [], None   # the diff already covers every word
        rest = [p for p in rest if p.word not in {r.word for r in rows}]
    for p in shown:
        like = ""
        if p.like and p.tag not in fb.WORD_TAGS:
            like = f"，{RED}会被听成另一个词 “{p.like}”{END}" if p.real_word else f"，听起来像 “{p.like}”"
        if p.brief:
            print(f"  {RED}✗ {p.word}{END} — 又是 {p.what}{like}")
            continue
        print(f"  {RED}✗ {p.word}{END} — {p.what}{like}")
        print(f"     👉 {p.action}")
        if p.check:
            print(f"     🔍 自检：{p.check}")
    if good:
        session.praised += 1
        print(f"  {GRN}✓ {good}{END}")
    if not points and not good and not prev:
        print(f"  {GRN}✓ 读得很好{END}")
    if rest:
        print(f"  {GRAY}还有 {len(rest)} 处小问题：{', '.join(p.word for p in rest)}"
              f"{'' if verbose else '（加 -v 查看）'}{END}")
    if verbose:
        for p in rest:
            print(f"{GRAY}    · {p.word}: {p.what}{END}")
        print(f"{GRAY}  屏幕匹配 {m.score:.0f}　识别 “{heard_text}”{END}")
        print(f"{GRAY}  标准: {' | '.join(' '.join(p) for p in ref)}{END}")
        print(f"{GRAY}  你读: {' '.join(heard)}{END}")
        print(f"{GRAY}  得分: " + "  ".join(
            f"{w.word}={w.score:.0f}(" + ",".join(f"{p.phone}{p.score:.0f}{'ʷ' if p.weak else ''}" for p in w.phones) + ")"
            for w in scores) + END)
        print(f"{GRAY}  ({time.time() - t0:.1f}s){END}")

    session.sentences += 1
    if total == total:
        session.scores.append(total)
    for p in points:
        session.tags[p.tag] = session.tags.get(p.tag, 0) + 1
    uid = None
    if con is not None:
        uid = db.save(con, " ".join(m.words), heard_text, m.words, ref, heard, m.score, issues, scores,
                      retry_of=prev.utt_id if prev else None)
        if (settings or {}).get("save_audio", True):
            playback.save_clip(uid, audio)

    # What pressing Enter replays: the problem words (yours vs standard), or
    # for a retry: last attempt vs this one vs standard.
    spans = playback.word_spans([(w.start, w.end) for w in scores], len(audio) / phonemes.SR)
    if rows:
        items = [("retry", r.word, r.prev_idx, r.cur_idx) for r in rows if r.status != "fixed"] \
            or [("retry", r.word, r.prev_idx, r.cur_idx) for r in rows]
    else:
        items = [("word", p.word, -1, p.word_idx) for p in shown if p.tag not in ("skipped", "extra")]
    session.last = dict(audio=audio, spans=spans, words=m.words, items=items, voice=voice,
                        prev=prev.utt_id if prev else None)
    if items and sys.stdin.isatty() and getattr(session, "interactive", False):
        print(f"{GRAY}  ⏎ 回车：对比播放　s⏎：整句对比{END}")
    return issues


def replay(session, con, whole: bool = False):
    """Play the comparisons for the last sentence."""
    from . import playback
    last = session.last
    if not last:
        print(f"{GRAY}  还没有可以播放的内容{END}")
        return
    voice, audio, spans = last["voice"], last["audio"], last["spans"]
    if whole or not last["items"]:
        print(f"{GRAY}  ▶ 你读的整句 → 标准{END}")
        playback.play_sequence([audio, playback.tts(" ".join(last["words"]), voice)])
        return
    for kind, word, pi, ci in last["items"]:
        mine = playback.cut(audio, *spans[ci]) if ci < len(spans) and spans[ci][0] == spans[ci][0] else None
        std = playback.tts(word, voice)
        slow = playback.tts(word, voice, slow=True)
        if kind == "retry" and last["prev"] is not None:
            before = playback.word_audio_from_db(con, last["prev"], pi) if con else None
            print(f"{GRAY}  ▶ {word}：上次 → 这次 → 标准 → 标准慢速{END}")
            playback.play_sequence([before, mine, std, slow])
        else:
            print(f"{GRAY}  ▶ {word}：你读的 → 标准 → 标准慢速{END}")
            playback.play_sequence([mine, std, slow])


def session_summary(session) -> str:
    from .tags import TAGS
    if not session.sentences:
        return "这次没有读任何句子。"
    avg = sum(session.scores) / len(session.scores) if session.scores else float("nan")
    L = [f"本次练习：{session.sentences} 句，平均 {avg:.0f} 分"]
    if session.tags:
        top = sorted(session.tags.items(), key=lambda kv: -kv[1])[:3]
        L.append("出现最多的问题：" + "、".join(f"{TAGS[t].name}（{c} 次）" for t, c in top if t in TAGS))
    if session.praised:
        L.append(f"之前读错、这次读对的：{session.praised} 个词 👏")
    return "\n".join(L)


def _choose(prompt: str, options: list[str]) -> int:
    print(prompt)
    for i, o in enumerate(options, 1):
        print(f"  {i}. {o}")
    while True:
        a = input("> ").strip()
        if a.isdigit() and 1 <= int(a) <= len(options):
            return int(a) - 1
        print(f"请输入 1–{len(options)}")


def cmd_setup(args):
    accents = profile.load_accents()
    if args.accent:
        if args.accent not in accents:
            sys.exit(f"没有这个口音背景：{args.accent}。可选：{', '.join(accents)}")
        accent, target = args.accent, args.target or "us"
    else:
        print("先回答 3 个问题，我会据此预判你可能的发音习惯。\n")
        order = ["中文", "日本語", "한국어", "Indian languages", "Español"]
        langs = sorted({a["language"] for a in accents.values()},
                       key=lambda l: (order.index(l) if l in order else len(order), l))
        label = {"日本語": "日本語（日语）", "한국어": "한국어（韩语）",
                 "Indian languages": "Indian languages（印地语等）", "Español": "Español（西班牙语）"}
        li = _choose("1. 你的母语是？", [label.get(l, l) for l in langs] + ["其他"])
        accent = None
        if li < len(langs):
            group = [a for a in accents.values() if a["language"] == langs[li]]
            base = next(a for a in group if not a.get("parent"))
            regions = [a for a in group if a.get("parent")]
            if regions:
                ri = _choose("\n2. 你在哪里长大？（选最接近的）", [a["name"] for a in regions] + ["其他 / 不确定"])
                accent = regions[ri]["id"] if ri < len(regions) else base["id"]
            else:
                accent = base["id"]
        ti = _choose("\n3. 你想学哪种口音？", ["美音", "英音"])
        target = ["us", "uk"][ti]
    s = profile.load_settings() or {"created": time.time()}
    s.update(accent=accent, target=target)
    profile.save_settings(s)

    print(f"\n{GRN}✓ 已保存{END}")
    if accent:
        from .tags import TAGS
        pri = sorted(profile.priors(accent, accents).items(), key=lambda kv: -kv[1][0] * TAGS[kv[0]].weight)
        print("\n根据你的背景，你可能要特别注意（读得越多，判断越准）：")
        for tag, (p, note) in pri[:4]:
            print(f"  • {TAGS[tag].name}：{note}")
    print(f"\n画像会保存在 {profile.PROFILE_PATH}")


def _ensure_setup():
    s = profile.load_settings()
    if s is None and sys.stdin.isatty():
        cmd_setup(argparse.Namespace(accent=None, target=None))
        print()
        s = profile.load_settings()
    return s


def cmd_listen(args):
    from . import audio
    import threading
    _ensure_models()
    from .feedback import Session
    settings = _ensure_setup()
    voice = profile.espeak_voice(settings)
    con = db.connect()
    session = Session()
    session.interactive = True
    playing = threading.Event()

    def keys():
        # Enter replays the last comparison; "s" + Enter the whole sentence.
        # The analysis loop has its own database connection; this thread opens one.
        kcon = db.connect()
        for line in sys.stdin:
            playing.set()
            try:
                replay(session, kcon, whole=line.strip().lower() == "s")
            except Exception as e:
                print(f"{YEL}  播放失败：{e}{END}")
            finally:
                time.sleep(0.3)      # let the room go quiet before listening again
                playing.clear()

    if sys.stdin.isatty():
        threading.Thread(target=keys, daemon=True).start()
    fixed = open(args.text_file).read() if args.text_file else None
    print("正在校准环境噪音，请安静 1 秒……")
    print("开始朗读屏幕上的任何英文内容。Ctrl+C 退出。\n")
    try:
        for utt in audio.utterances(muted=playing.is_set):
            if fixed is not None:
                screen = fixed
            else:
                from .screen import screen_text
                screen = screen_text()
            try:
                analyze(utt, screen, con, args.verbose, voice, session, settings)
            except Exception as e:  # one bad sentence must not end the session
                import traceback
                print(f"{YEL}  这句分析出错，已跳过：{type(e).__name__}: {e}{END}")
                if args.verbose:
                    traceback.print_exc()
    except KeyboardInterrupt:
        md = profile.write(con, settings)
        print("\n\n" + session_summary(session) + "\n\n" + md)
        print(f"{GRAY}已更新 {profile.PROFILE_PATH}{END}")


def cmd_check(args):
    from . import audio
    _ensure_models()
    con = db.connect() if args.save else None
    screen = args.text
    if args.screen:
        from .screen import screen_text
        screen = screen_text()
    settings = profile.load_settings()
    voice = profile.espeak_voice(settings)
    analyze(audio.load_wav(args.audio), screen, con, verbose=args.verbose, voice=voice, settings=settings)
    if con is not None:
        profile.write(con, profile.load_settings())


def _ensure_models():
    from . import models
    if models.missing():
        print("第一次使用，需要先下载语音模型。")
        try:
            models.download()
        except RuntimeError as e:
            sys.exit(f"{RED}{e}{END}")


def cmd_download(args):
    from . import models
    try:
        models.download()
    except RuntimeError as e:
        sys.exit(f"{RED}{e}{END}")


def cmd_doctor(args):
    """Check everything needed to run, and say how to fix what isn't."""
    import platform
    import subprocess
    from . import models
    ok_all = True

    def row(ok, what, fix=""):
        nonlocal ok_all
        ok_all &= bool(ok)
        print(f"  {GRN + '✓' if ok else RED + '✗'}{END} {what}" + (f"\n      {YEL}{fix}{END}" if not ok and fix else ""))

    print("检查运行环境：")
    row(platform.system() == "Darwin" and platform.machine() == "arm64", "Apple 芯片的 Mac",
        "目前只支持 Apple 芯片（M1 及以后）的 Mac")
    miss = models.missing()
    row(not miss, f"语音模型（{models.MODELS_DIR}）", "运行 coach download")
    try:
        from . import phonemes
        row(phonemes.reference_phones(["test"]) == [["t", "ɛ", "s", "t"]], "标准发音引擎（espeak-ng）")
    except Exception as e:
        row(False, "标准发音引擎（espeak-ng）", f"出错：{e}")
    voices = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    row("Samantha" in voices, "系统英语语音 Samantha（标准读音播放）",
        "系统设置 → 辅助功能 → 朗读内容 → 系统语音 → 管理语音，下载 English (US) Samantha")
    try:
        import Quartz
        row(bool(Quartz.CGPreflightScreenCaptureAccess()), "屏幕录制权限（读取屏幕上的英文）",
            "系统设置 → 隐私与安全性 → 屏幕与系统音频录制，打开你所用的终端，然后重启终端")
    except Exception as e:
        row(False, "屏幕录制权限", f"无法检查：{e}")
    try:
        import numpy as np
        import sounddevice as sd
        rec = sd.rec(int(0.4 * 16000), samplerate=16000, channels=1, dtype="float32")
        sd.wait()
        row(float(np.abs(rec).max()) > 0, "麦克风",
            "系统设置 → 隐私与安全性 → 麦克风，打开你所用的终端，然后重启终端")
    except Exception as e:
        row(False, "麦克风", f"无法打开：{e}")
    if profile.load_settings() is None:
        print(f"  {GRAY}·{END} 个人设置：还没设置，第一次运行 coach listen 时会问你 3 个问题")
    else:
        print(f"  {GRN}✓{END} 个人设置（母语、地区、目标口音）")
    print(f"\n{GRN}一切就绪，运行 coach listen 开始。{END}" if ok_all else "\n按上面的提示处理后，再运行 coach doctor 检查。")


def cmd_play(args):
    """List recent problem words, or play one: yours vs standard."""
    from . import playback
    con = db.connect()
    voice = profile.espeak_voice(profile.load_settings())
    rows = con.execute("""
        SELECT i.utterance_id, i.word_idx, i.word, i.message, u.sentence FROM issue i
        JOIN utterance u ON u.id = i.utterance_id
        WHERE i.word_idx IS NOT NULL ORDER BY i.ts DESC LIMIT 15""").fetchall()
    if not rows:
        print("还没有可以播放的问题词。")
        return
    if args.n is None:
        for k, (uid, wi, w, msg, sent) in enumerate(rows, 1):
            has = "▶" if os.path.exists(playback.clip_path(uid)) else " "
            print(f"  {k:>2}. {has} {w:<12} {msg}　{GRAY}{sent[:50]}{END}")
        print(f"\n{GRAY}coach play 编号　播放：你读的 → 标准 → 标准慢速{END}")
        return
    if not 1 <= args.n <= len(rows):
        sys.exit(f"编号 1–{len(rows)}")
    uid, wi, w, msg, _ = rows[args.n - 1]
    mine = playback.word_audio_from_db(con, uid, wi)
    if mine is None:
        print(f"{YEL}这条没有保存录音，只播放标准读音{END}")
    print(f"▶ {w}：{msg}")
    playback.play_sequence([mine, playback.tts(w, voice), playback.tts(w, voice, slow=True)])


def cmd_profile(args):
    print(profile.write(db.connect(), profile.load_settings()))


def main(argv=None):
    # Models are loaded from local folders; never let libraries phone home.
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    p = argparse.ArgumentParser(prog="coach")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("setup", help="设置口音背景和目标口音")
    s.add_argument("--accent", help="跳过提问，直接指定（如 zh-hunan）")
    s.add_argument("--target", choices=["us", "uk"])
    s.set_defaults(fn=cmd_setup)

    a = sub.add_parser("listen", help="一直监听麦克风，对照屏幕文字纠音")
    a.add_argument("--text-file", help="用这个文件代替屏幕文字（调试用）")
    a.add_argument("-v", "--verbose", action="store_true", help="显示音标对比")
    a.set_defaults(fn=cmd_listen)

    c = sub.add_parser("check", help="分析一个录音文件")
    c.add_argument("audio")
    c.add_argument("--text", help="参照文本")
    c.add_argument("--screen", action="store_true", help="用当前屏幕文字作参照")
    c.add_argument("--save", action="store_true", help="记入历史")
    c.add_argument("-v", "--verbose", action="store_true", help="显示音标和每个音的分数")
    c.set_defaults(fn=cmd_check)

    dl = sub.add_parser("download", help="下载语音模型（约 1.7 GB，可断点续传）")
    dl.set_defaults(fn=cmd_download)

    dr = sub.add_parser("doctor", help="检查安装、模型和系统权限")
    dr.set_defaults(fn=cmd_doctor)

    pl = sub.add_parser("play", help="回放最近的问题词：你读的 vs 标准")
    pl.add_argument("n", nargs="?", type=int, help="编号（不填则列出）")
    pl.set_defaults(fn=cmd_play)

    r = sub.add_parser("profile", aliases=["report"], help="查看并更新个人发音画像")
    r.set_defaults(fn=cmd_profile)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
