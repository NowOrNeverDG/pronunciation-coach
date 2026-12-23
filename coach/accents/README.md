# 口音知识库 / Accent knowledge base

每个文件描述一种口音背景下的**常见问题**和**初始可能性**（prior，0–1，表示每次遇到这个音时大概多大比例会出错）。
用户首次使用时选择背景，系统用这些值做预判，再用真实朗读数据不断修正。

One file per accent background. `prior` = rough share of opportunities where a
speaker with this background makes the mistake. They are starting guesses only;
each user's real data overrides them quickly. **Contributions welcome** — add
your hometown's accent, or correct the numbers with your experience.

```toml
id = "zh-hunan"          # file name without .toml
name = "湖南"             # shown in setup
parent = "zh"            # inherits the parent's patterns; own entries override
language = "中文"          # setup groups files by this

[[pattern]]
tag = "n_l"              # one of coach/tags.py
prior = 0.40
note = "为什么会这样，以及典型例子"
```

All numbers here are first estimates and have not been calibrated on real speakers yet.
