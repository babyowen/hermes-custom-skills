---
name: claude-code-update-watch
description: "盯 Claude Code 官方更新给周报+升级建议。触发词：claude code 更新/cc 更新/cc 周报/claude code 要不要升级/官方 release notes"
version: 1.0.0
author: Hermes Agent
metadata:
  hermes:
    tags: [claude-code, release-watch, upgrade, weekly, devops]
    related_skills: [hermes-update-watch, hermes-maintenance]
---

# Claude Code 更新周报 + 升级建议

## 概述

每周核对 **Claude Code**（npm 包 `@anthropic-ai/claude-code` / GitHub `anthropics/claude-code`）的发布动态，输出一份「本周更新了什么 + 哪些重要 + 值不值得升」的周报。

数据源只有官方两处：**npm registry**（权威版本表 + 每版发布时间 + 三个发布通道）与 **GitHub Releases**（逐版本 changelog 正文，失败时回退 raw CHANGELOG.md）。全部由脚本采集，人工不碰原始 API。

**两条铁律**
1. **只给建议和现成命令，绝不代跑升级**（不许 `claude update` / `npm i -g` / 改自动更新开关）。用户点头后才动手。
2. **报告里任何数字只能来自脚本 JSON**（版本数、条目数、天数、间隔）；不许自行推算或脑补。

## 何时用

- cron **每周六 10:30（BJT）** 自动触发（与 Hermes 周报 10:00 错峰）
- 用户说："claude code 更新了什么" / "cc 最近改了啥" / "claude code 要不要升级" / "看下官方 release notes"

## 核心流程

### ① 采集（脚本是唯一数据源，别自己 curl）

```bash
python3 ~/.hermes/skills/claude-code-update-watch/scripts/fetch_claude_code_updates.py --days 7 --json
```

- **cron 模式**：脚本 JSON 已作为 context 注入 prompt，直接读，不要再跑一次（GitHub 未认证限流 60 次/小时）
- **交互模式**：跑上面这条命令；加 `--no-state` 可调试（不写状态）
- 脚本自己维护 `~/.hermes/cache/claude-code-update-watch/state.json`（已报过的版本），无需手工处理
- 退出码非 0 / `_run_failed` → 报告里只写 **⚠️ 采集失败 + 原因**，不编内容
- **跨机场景**（本机没装 Claude Code，想对比自己笔电的版本）：把版本号写进 `~/.hermes/cache/claude-code-update-watch/local_version.txt`，或用 `--local-version 2.1.270`

### ② 判读 JSON

| 字段 | 含义 |
|:---|:---|
| `channel.latest / stable / next` | 三个发布通道的版本号（`latest`=最新发布、`stable`=更保守可能落后、`next`=预发布通道） |
| `local` | 本机（或覆盖文件）检测到的版本；`source=not_detected` 表示没装/没检测到 |
| `behind_latest` / `pending_versions[]` / `pending[]` | 本机落后多少个版本 + 待升版本的要点（要用它的 `counts` 判重要性） |
| `released_in_window[]` | **周报主体**：窗口内每个版本 → `counts`（breaking/security/feature/change/fix/other）、`breaking[]`、`security[]`、`features[]`、`changes[]`、`fixes[]`、`bullet_total`、`bullets_omitted`、`importance_score`、`changelog_source`、`url` |
| `top_versions_by_importance[]` | 脚本按 `importance_score`（破坏性×3 + 安全×2 + 影响面 + 新功能）排序的前 5，用于挑"本周重点" |
| `cadence` | 近 7 天/30 天版本数、中位发版间隔天数 —— 判断"该不该追版本"的依据 |
| `impact_for_local[]` | 命中「MCP/hook/子代理/权限/模型/限额/成本/npm/安装/IDE」等关键词的条目 |
| `state.new_versions_since_last_report[]` | 上次报过之后新增的版本（防重复）；`first_run=true` 时要额外给「盘点」 |
| `errors[]` | 某个源失败时会出现在这里（部分可用仍算成功） |

**数字纪律**：`bullet_total` 是**截断后**的条目数，被省略的数量在 `bullets_omitted`；严禁把"要点 60 条"写成"修复了 60 个 bug"。节奏类结论只能引用 `cadence`。

### ③ 出报告（决策优先，≤40 行）

```
🤖 Claude Code 更新周报 | YYYY-MM-DD（周六）

**结论：<值得升 / 可暂缓 / 先别升>** — 一句话理由
通道：latest=vX（M/D）｜stable=vY｜本机：vZ（或"未检测到安装"）
节奏：近 7 天 N 个版本，近 30 天 M 个，中位间隔 ~D 天

━━━ 本周更新（按重要度）━━━
- `v2.1.284`（9/28）重要度 86｜安全 6｜新功能 8｜修复 37
  - 值得注意：…（1-2 条，要具体）
  - ⚠️ 需注意：…（`breaking[]` 有内容时必写；无则省略）
- （其余版本各一行，只写它独有的重点）

━━━ 🔧 升级建议 ━━━
- 建议版本 + 一条命令：`npm i -g @anthropic-ai/claude-code@latest`（或用内置 `claude update`）
- 若在 stable 通道：写清 stable=x / latest=y，让他自己选通道
- 回滚：`npm i -g @anthropic-ai/claude-code@<旧版本>`
- 升完要重启 claude 会话（`/exit` 后重开）才吃到新版本

━━━ 其他 ━━━
- 一句"为什么这个建议"的依据（引用 JSON 里的 counts / cadence）

完整 changelog：<links.releases>
```

- 飞书格式：`**粗体**` + emoji 小标题、`-` 列表、`[链接](url)`、`━━━` 分隔线；**禁** Markdown 表格与 `#` 标题
- `state.first_run=true` 时，额外加一段「本机/安装盘点」：本机版本、落后多少、要不要一次性补齐

### ④ "值不值得更新"三档口径（Claude Code 专用）

| 档 | 判据（引用 JSON 字段） |
|:---|:---|
| **值得升** | `counts.security>0` 且涉及凭据/权限/sandbox；或修了你实际踩过的坑（断言失败、流中断、"Prompt is too long"、恢复会话丢消息）；或模型/限额/成本有实质变化（如新默认模型、1M 上下文、计价） |
| **可暂缓** | 条目集中在 IDE/终端 UI/遥测/企业托管设置（managed settings、Claude apps gateway、OTel）这类与个人终端无关的方向 |
| **先别升** | `counts.breaking>0`（设置项被移除/改名、需要迁移配置）；或该版本刚刚发布（<24h）且改动面很大——先等一个补丁版 |

**默认基线**：Claude Code 中位发版间隔约 1 天（用 `cadence.median_gap_days_last30d` 佐证），**不必每版都追**。除非命中"值得升"，否则给命令 + "你想升的时候跑一下"就行，不要制造紧迫感。

### ⑤ 通道语义（别把用户说成"落后"）

- 用户装的是 npm 默认 `latest` 通道 → 直接比 `channel.latest`
- 若 `local.version` 低于 `channel.latest` 但等于 `channel.stable` → 用户**在 stable 通道**，写"你在稳定通道（stable=x，latest=y，差 N 个版本）"，不要写"你落后了"
- `next` 是预发布，**不要在报告里推荐**，只在用户问起时说明

## Pitfalls

| # | ❌ 坑 | ✅ 正确做法 |
|:-:|:---|:---|
| 1 | 认错包/认错仓 | 只认 npm scoped 包 `@anthropic-ai/claude-code` + 官方 repo `anthropics/claude-code`；`claude-code-cli`、`@anthropic/claude-code`、各类镜像站一律不算 |
| 2 | 三个通道混着用 | `latest` / `stable` / `next` 语义不同，报告里必须点名用户在哪条通道（`channel.*`） |
| 3 | release body 为空就写"本周无内容" | 脚本已回退 CHANGELOG.md，`changelog_source` 会标明；两源都空才写"只有版本号" |
| 4 | 本机没装却编一个版本 | `local.source=not_detected` 时直接写"本机未检测到安装，以下只报官方动态" |
| 5 | 把 `## Unreleased` 段当已发布 | 脚本只取 npm 版本表里的真实版本，天然规避；人工核对时也别引 Unreleased |
| 6 | 拿文档站当独立信源 | `docs.claude.com/en/release-notes/claude-code` 实际是 GitHub 页面镜像，引用时指向 `links.releases` / `links.changelog` |
| 7 | 把截断的条目数当全量 | `bullet_total` 是截断后数量，`bullets_omitted` 是被省略数；不许加总成"本周 N 个修复" |
| 8 | 自己再 curl 一遍 npm/GitHub | 脚本已打这两个源；重复请求会吃 GitHub 未认证限流（60/h），失败时报告会缺 changelog |
| 9 | 代跑升级 | **禁止**。只输出命令与回滚方式 |
| 10 | 拿 `importance_score` 当结论 | 它只是排序用的启发式（破坏性×3+安全×2+影响面+新功能），最终判断要读条目内容 |

## References

| 文件 | 内容 |
|:---|:---|
| `references/sources.md` | 官方端点、字段细节、通道语义、真伪识别、限流与回退链、本机版本探测顺序、实测量 |
