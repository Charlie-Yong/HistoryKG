# HistoryKG 仓库协作规则

`Charlie-Yong/HistoryKG` 是代码与文档的唯一 Git 真源。v13 基线与开发入口见 [README](README.md)。

## 开发与 PR

1. 从最新 `main` 切出主题分支，例如 `git checkout -b feat/topic`。
2. 暂存改动，运行以下本地检查，再用 Conventional Commit 提交。

   ```sh
   .venv/bin/python -m pytest -q
   .venv/bin/python -m ruff check historykg app tests tools/check_public_privacy.py
   .venv/bin/python tools/check_public_privacy.py --staged --roster ../local/member-privacy-roster.json --require-roster
   ```

3. 推主题分支并开 PR，写清改动、本地检查与文档同步情况。
4. `collector` 和 `governance` 都通过、审阅讨论都解决后，经用户确认 Squash Merge。

在仓库根目录运行 `git config core.hooksPath .githooks`，启用禁止在本地 `main` 提交的 hook。

遵循最小改动原则，不做过度防御冗余。

## 公开仓隐私红线

- Git 只跟踪公开、脱敏资料。六人真实姓名、学号、互评、API Key、GitHub Token、本机绝对路径、私有评测与完整上游 clone 严禁入仓。
- `local/` 与 `submission/` 在仓库外。六人名单只供扫描器读取，名单内容严禁输出到日志。
