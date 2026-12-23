# pronunciation-coach 读屏纠音教练

[English](README.md) | **简体中文**

**在 Mac 上读屏幕上的任何英文，它知道你在读哪一句，并逐个音告诉你哪里要改。**

大多数纠音 App 要你读它准备的句子。这个工具不一样：你本来在读什么就读什么，文章、论文、邮件、PDF 里的书都行。它从屏幕上拿到文字，在旁边听着，用大白话（而不是音标）给你反馈，还会慢慢记住你的口音习惯。

全部在你的 Mac 本地运行，录音和屏幕内容都不会离开你的电脑。

> **状态：早期原型。** 整个流程已经能跑通，但目前主要是用合成语音调试的。真人朗读时可能会有误报，欢迎[提交反馈](../../issues)。

## 效果

```
▶ I like to read a novel at night   64 分
  ✗ like — l 读成了 n，听起来像 “nike”
     👉 舌尖顶住上门牙后面，让声音从舌头两边出来，不要走鼻子
     🔍 自检：捏住鼻子说，还能出声就对了
  ✗ novel — n 读成了 l，听起来像 “lovel”
     👉 这是鼻音：舌尖顶住上门牙后面，声音从鼻子出来
  ⏎ 回车：对比播放　s⏎：整句对比
```

照着提示重读一遍，它会显示前后对比：

```
▶ I like to read a novel at night   96 分
  ↻ 重读这句（第 2 次，上次是刚才）
  like   “nike”   ●●○○○  32  →  ✓  ●●●●●  98   ✓ 改好了
  novel  “lovel”  ●○○○○  25  →  ✓  ●●●●●  92   ✓ 改好了
  整句   ██████░░░░  64  →  ██████████  96   +32
```

## 功能

- **读什么都行**：在本地截屏、识别屏幕上的文字，再找出你刚读的那一句，不需要固定的课程内容。
- **逐音纠正**：能识别 n/l、th、v/w、f/h、r/l、前后鼻音、长短元音、词尾吞音、词尾多加“额”等问题，每个音都有 0–100 分。
- **读错词也能发现**：发音很标准，但读成了另一个词（sank 读成 sink、books 读成 book、漏读 to），它也能发现。它会用声学证据核实，不会只听语音识别的一面之词。
- **一听就懂的提示**：告诉你读得“听起来像什么”，给一个能马上照着做的动作，再加一个自检方法（比如“捏住鼻子说，还能出声就是 l”）。每句最多讲 2 个问题，最重要的先讲。
- **懂你的口音**：选好母语和家乡，它会先按这个背景的常见问题做预判，比如湖南、四川 n/l 不分，粤语区词尾吞音，日语 r/l 不分，然后用你真实的朗读数据不断修正。
- **重读看得见进步**：重读一句或者只重读一个词，都会逐词显示前后对比。
- **听得出差别**：按回车依次播放：你读的 → 标准读音 → 标准慢速。重读之后还会加上你上一次的读音。
- **看得懂的画像**：`~/.pronunciation-coach/profile.md` 里写着你当前的重点问题、已经改好的、对比词练习，以及你用弱读的比例（地道程度）。
- **可选美音或英音**。

## 安装

需要 Apple 芯片（M1 及以后）的 Mac。一条命令装好，不需要 Homebrew，也不需要管理员密码：

```sh
curl -fsSL https://raw.githubusercontent.com/NowOrNeverDG/pronunciation-coach/main/install.sh | sh
```

安装脚本会：

1. 需要的话安装 [uv](https://github.com/astral-sh/uv)，然后安装 `coach` 命令。它自带一个独立的 Python，不影响系统里的其他程序。
2. 下载语音模型（约 1.7 GB，只需下载一次）。下载中断后重新运行会从断点继续。连不上 huggingface.co 时自动改用 hf-mirror.com，pypi.org 太慢时自动改用国内镜像。
3. 运行 `coach doctor`，检查模型、麦克风和屏幕录制权限。

第一次使用时，macOS 会请求为你的终端开启**麦克风**和**屏幕录制**权限，请允许。

卸载：`uv tool uninstall pronunciation-coach && rm -rf ~/.pronunciation-coach`

## 使用

```sh
coach listen        # 开始：打开任意英文内容朗读即可，Ctrl+C 结束并显示小结
coach profile       # 查看你的发音画像
coach play          # 列出最近的问题词；coach play 3 回放第 3 个
coach setup         # 修改母语、地区、美音/英音
coach doctor        # 检查安装和权限
```

`coach listen` 运行时：

| 按键 | 作用 |
|---|---|
| 回车 | 播放问题词：你读的 → 标准 → 标准慢速 |
| s 加回车 | 播放整句：你读的 → 标准 |
| Ctrl+C | 结束练习，显示本次小结和更新后的画像 |

其他用法：

```sh
coach listen -v                         # 同时显示音标和每个音的分数
coach listen --text-file article.txt    # 用文本文件代替屏幕文字
coach check recording.m4a --text "I like to read a novel at night."
```

## 原理

```
麦克风 → 按停顿切句 → Whisper 粗识别（只用来定位句子）
屏幕   → 截图 + macOS 本地识字 → 模糊匹配 → 你正在读的那一句
参照句 → espeak-ng → 标准音素
录音   → wav2vec2 音素模型 → 你实际发出的音素
       → CTC 强制对齐 → 每个音的 0–100 分和时间点
比对   → 口音问题、读错/漏读的词 → 按你的画像排序后给出反馈
```

它用两个独立的信号互相印证，两个都成立才算错：

- 自由识别认为某个音读错了，**并且**强制对齐给这个音的分数也低
- 疑似读成了另一个词时：语音识别听到的词和屏幕上的不同，**并且**录音按那个词打分明显比按屏幕上的词更吻合

所有数据都在 `~/.pronunciation-coach/` 里：设置、朗读历史（SQLite）、录音片段和画像。不想保存录音的话，在 `settings.json` 里设 `"save_audio": false`。

## 贡献你家乡的口音

各种口音的常见问题放在 [`coach/accents/`](coach/accents/) 里，每种背景一个 TOML 小文件：

```toml
id = "zh-hunan"
name = "湖南"
parent = "zh"            # 继承“中文通用”的问题
language = "中文"

[[pattern]]
tag = "n_l"              # 问题类型，见 coach/tags.py
prior = 0.40             # 遇到这个音时大约多大比例会出错
note = "湘方言多数地区 n/l 不分：night ↔ light，no ↔ low"
```

现在的数值都是初步估计。如果你很了解某种口音，比如你的家乡话、你的学生，非常欢迎提 Pull Request：新增一个文件，或者修正已有的数值。

## 局限

- 目前只支持 Apple 芯片的 Mac，需要在终端里使用。原生菜单栏 App 在计划中。
- 主要是用合成语音调试的，真人朗读的准确率还在验证中。
- 每句话大约有 2–3 秒的延迟。
- 多栏排版时，屏幕文字的识别顺序可能会乱。
- 连读时有些差别从声音上根本听不出来，比如 “walk to” 和 “walked to”，母语者自己也分不清。

## 路线图

- 英文界面
- 连读、重音、节奏、语调的反馈
- 私教式的进步总结
- 原生 macOS App（Core ML），然后是 iPhone/iPad（拍照读纸质书）和安卓

完整的产品说明见 [`docs/PRD.md`](docs/PRD.md)。

## 开发

```sh
git clone https://github.com/NowOrNeverDG/pronunciation-coach.git
cd pronunciation-coach
uv venv -p 3.12 && uv pip install -e .
.venv/bin/coach download
.venv/bin/python tests/test_scoring.py && .venv/bin/python tests/test_wordcheck.py
```

## 许可证

Copyright (C) 2026 NowOrNeverDG

本程序是自由软件：你可以在自由软件基金会发布的 GNU Affero 通用公共许可证（AGPL）第 3 版或（由你选择）任何更新版本的条款下重新分发和/或修改它。详见 [LICENSE](LICENSE)。

如需在 AGPL 之外的商业授权，请联系作者。
