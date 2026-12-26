# GitHub 主页统计

## 主页自动更新一览

| 主页内容 | 更新来源 | 触发方式 |
| --- | --- | --- |
| WakaTime 累计时长、Profile Views | WakaTime 和 Komarev 的动态徽章 | 图片服务按请求返回，受服务和 GitHub 图片缓存影响 |
| WakaTime 周报 | `Waka Readme.yml` | 每天北京时间 02:30 计划运行，只替换 README 的 waka 标记区 |
| 贡献蛇 | `snake.yml` | 每日及推送到 main 时，发布到 output 分支 |
| 3D 贡献图 | `profile-3d.yml` | 每 6 小时生成并给原图加循环播放 |
| 最近 Star、关注者 | `stars.yml`、`metrics.yml` | 分别每 15 分钟、每天计划运行 |
| Codeforces 最高评级 | `codeforces.yml` | 每天用官方 API 查询，数字未变时无需新提交 |
| GitHub 四张统计卡 | github-stats-extended、streak-stats、stats-cards | 由各服务读取 GitHub 数据并管理缓存 |
| Codex 本机用量、账号活动 | Windows 的 `SakuraLoveForever-ProfileStats` | 每小时分别采集和发布 |
| Codex 套餐时间线、账号活动 | Windows 的 `SakuraLoveForever-CodexActivity` | 每天北京时间 00:00 汇总，失败后每 10 分钟重试，最多 3 次 |

GitHub Actions 按 UTC 调度，实际启动可能延后。排查时先看最近一次运行及各步骤的结果，再看发布的文件内容。没有数据变化时任务可以成功而不产生提交。首页的手记和社交入口是固定文案与个人链接。AI 区只展示 Codex 用量和日志观测到的套餐，不采集或公开剩余额度。

## 使用现成项目

- [Tokscale](https://github.com/junhoyeo/tokscale)：固定使用 4.20.0 原生解析器统计 Codex 与 DeepSeek Harness 的 token/会话活跃时长。assets/ai-usage.png 直接由 wrapped --clients 命令生成，未另做图表设计。
- [Shields.io](https://shields.io/badges/endpoint-badge)：读取 data/badges/*.json，采用现成徽章样式展示各工具累计 token 和会话活跃时长。额外的输入、输出、缓存分项端点也已生成，可直接引用。
- [lowlighter/metrics](https://github.com/lowlighter/metrics) 生成最近 Star 与关注者墙。主页不展示独立的多年贡献日历和语言明细图。

Token 解析、会话计时继续复用固定版本 Tokscale 与现有 DSH 采集器，不重新实现。`scripts/profile_stats.py` 负责采集编排、校验和历史下降保护；新增的本机 Codex 总览仅从已公开汇总绘制，不读取私人对话。Tokscale 原生年度图保留原样。

## 架构与离线维护

```text
本机日志 → Tokscale / 现有 DSH 采集器 → profile_stats.py
                                         ├─ data/ai-usage.json（既有公开汇总）
                                         ├─ data/badges/*.json（Shields）
                                         └─ profile_render.overview → assets/codex-overview.svg
Codex 账号接口 → codex_activity.py → profile_render.account_activity → 三张账号活动 SVG
本机套餐事件 → codex_plans.py → 套餐时间线 SVG（本机状态不公开）
```

- `profile_io.py`：时区、非负整数校验、原子文本写入与时长格式，共用基础能力，不依赖任何采集器。
- `profile_render.py`：纯数据到 SVG 的视图层。无网络、日志扫描、文件写入或系统时钟依赖；使用设计系统中的静态深色卡面和可访问标题说明。
- `profile_stats.py`、`codex_activity.py`、`codex_plans.py`：保留现有命令入口，分别负责独立来源的读取、校验和落盘；不把多个来源相加。
- `sync-profile.ps1` 只发布各采集器明确列出的产物。每小时刷新本机 Codex 徽章、总览和账号活动三图，完整扫描成功时也刷新原生年度 PNG。每天刷新账号活动与套餐时间线。单个来源失败会恢复其调用前产物，仍发布另一来源的成功结果，并返回失败供后续重试。

`assets/codex-overview.svg` 的大数字是本机 Codex 日志累计 Token 和会话活跃时长；右侧柱图取快照日期向前 **30 个北京时间自然日**，包含快照当日，不等同于 30 个有记录的日期。缺少日期以零绘制，悬停柱查看日期及准确数值。Token 含缓存，与账号接口、DSH、Bailian 及 OpenAI API 徽章口径不同，不合并。空历史如实显示零值；旧快照不会伪装成今天的数据。

只改样式或检查已有本机快照时，无需登录、联网或扫描日志：

```powershell
python scripts/profile_stats.py render
python -m unittest discover -s tests -v
```

`render` 仅重生成保存快照对应的徽章及本机总览，不读取账号或套餐数据。CI 在 Python 3.14 下执行测试与离线重渲染，并检查 `data/badges` 和 `assets/codex-overview.svg` 一致；CI 没有写权限。账号三图由每小时及每日任务采集时渲染，未额外公开账号原始快照。运行环境无新增依赖，现有 CLI、GitHub 原生 Markdown 和 Python 标准库继续复用；自绘仅限缺失的本机总览及已有账号图的统一排版。

开发目录和定时任务的发布副本彼此独立。任务在采集前同步远端 main，若发布脚本本身更新，会重新加载脚本。修改本地工作区不会直接改变定时任务。

## 历史覆盖范围

首次扫描遗漏了 DeepSeek 桌面端的独立目录，现已补充给 Tokscale 的 scanner.extraScanPaths.dsh：

- Codex 默认读取用户目录下的 `.codex/sessions` 和 `.codex/archived_sessions`。已发布的历史从 **2026-08-20** 开始，本机可重新扫描到的日期随日志保留情况变化。
- PackyCode：自动补扫同一用户的 .codex-packy/sessions、.codex-packy/archived_sessions，以及当前 CODEX_HOME 下存在的会话目录。token 与会话活跃时长合并到 Codex 统计，定时任务不依赖 PackyCode 启动器的环境变量；重复日志交给 Tokscale 去重。
- DeepSeek Harness CLI：.dsh/sessions。
- DeepSeek Harness 桌面端：%APPDATA%/dsh-desktop/harness/sessions，并探测 %APPDATA%/@deepseek-ai/dsh-desktop/harness/sessions。合并后现存可统计记录从 **2026-09-10** 开始。

以上只是这台电脑现存日志的数据覆盖范围，**不是实际开始使用日期，也不是完整账号使用量**。用户记得 5、6 月已开始使用，但目前在当前用户日志、Codex 索引数据库、已检查的桌面数据目录和候选旧目录中未找到当时的可用记录。找到旧用户目录或备份后，可以交给 Tokscale 补扫；不能用记忆推算缺失的小时数或 token。

扫描配置隔离在 %LOCALAPPDATA%/SakuraLoveForever/usage-config/settings.json，不修改其他 Tokscale 安装的配置。Tokscale 自行处理重复目录、归档日志、DSH zstd 压缩日志和分叉历史。

## 统计口径

- 日期固定为 Asia/Shanghai，每次重新扫描全量可用历史，包含累计量与按天汇总。
- Tokscale 的非缓存输入、缓存读取、缓存写入、非推理输出、推理 token 是五个可相加的分桶。输入徽章包含缓存，输出徽章包含推理；缓存是输入的子集，不能再加到总量。
- 活跃时长按会话累计，默认排除超过 3 分钟的空闲间隔。并行会话可能重叠，因此它不是人工工作小时数，也不能与 WakaTime 时间直接相加。
- 原生 Wrapped 的 Cost 是按模型定价推算的 API 等价费用，可能有未覆盖的模型或价目差异，**不是实际账单或订阅扣费**。年度图展示当前年份，徽章与 JSON 包含全部可用历史。
- data/ai-usage.json 只保存按工具、日期汇总的数值，不包含提示词、回复、目录、会话 ID 或凭证。原生 Wrapped 会显示模型名称。Tokscale 临时 JSON 导出在读取后删除；不调用 login、submit 或订阅额度接口。
- 手动采集默认严格检查历史，历史 Token 或每日活跃时长下降时保留旧结果。定时任务的日志缺失处理见下文。只有人工核对过的修正才使用 `--allow-decrease`。
- WakaTime 的编辑器统计保留，旧 Code Time、AI Code Time 和周 AI 区块已禁用，避免与本地工具统计混淆。
- PackyCode 的独立 Codex 配置也启用了 codex-cli-wakatime 插件，共用 ~/.wakatime.cfg 的账号。WakaTime 记录为 Codex 的 AI Coding 活动；本仓库的 Codex token/时间徽章由上述本地日志扫描生成，不能用 WakaTime 插件是否安装来判断徽章是否包含 PackyCode。

## 手动更新

需要 Python 3.14+、Node.js/npm 和 Git（套餐日志扫描使用 Python 3.14 内置 `compression.zstd`）。薄适配脚本仅使用 Python 标准库；无需 Bun、数据库、Vercel 或另一个公开统计账号。

```powershell
python scripts/profile_stats.py collect
python scripts/profile_stats.py collect --codex-only
python -m unittest discover -s tests -v
```

仅更新 Shields 数据与本机总览：python scripts/profile_stats.py render。迁移用户目录时可用 collect --home C:/old-user-home；其他历史目录可加入上述隔离配置中的 scanner.extraScanPaths.codex 或 scanner.extraScanPaths.dsh，保留原配置并重新运行。直接导入已保存的固定版本导出可用 collect --import-dir <目录>，目录内需要 codex.json、dsh.json；离线模式更新 JSON/徽章/本机总览，原生年度 PNG 需要本机日志。

## OpenAI API 项目 Token 徽章

OpenAI API 徽章单独统计一个项目最近 **30 个完整 UTC 日**的模型生成用量，截止于 UTC 今日 00:00（北京时间 08:00），不含当前 UTC 日。口径为官方 [Usage API](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/completions) 返回的输入加输出 Token，其中输入已经包含缓存读写；Embedding 等其他端点、ChatGPT/Codex 订阅和账单金额不计入。用 [OpenAI Usage](https://platform.openai.com/usage) 核对时，选同一个项目、日期范围和模型生成用量。

需要 [组织 Admin API Key](https://platform.openai.com/settings/organization/admin-keys)（普通项目模型密钥不适用）和 [项目 ID](https://platform.openai.com/settings/organization/projects)。在仓库根目录打开临时 PowerShell 窗口，通过掩码输入配置并手动采集：

```powershell
$admin = Read-Host 'OpenAI organization Admin API key' -AsSecureString
$env:OPENAI_ADMIN_KEY = ([pscredential]::new('OpenAI', $admin)).GetNetworkCredential().Password
$env:OPENAI_PROJECT_ID = Read-Host 'OpenAI project ID (proj_...)'
try {
    python scripts/collect_openai_usage.py
} finally {
    Remove-Item Env:OPENAI_ADMIN_KEY, Env:OPENAI_PROJECT_ID -ErrorAction SilentlyContinue
    $admin.Dispose()
}
```

脚本只发送用量 GET 请求，不发起模型调用。首次成功之前，徽章显示「未同步」；鉴权、网络、分页或数据校验失败时保留旧结果。成功后更新 `data/openai-usage.json`（时间范围与汇总计数）和 `data/badges/openai-tokens.json`（Shields 徽章）。密钥、项目 ID 和原始 API 响应不写入公开文件。发布主页时只提交汇总产物及必要的代码/文档，不提交密钥；本采集独立于原有同步任务。

## 持续自动同步

Windows 任务计划程序每小时执行 `collect --codex-only --retain-codex-history` 和账号活动采集。日期按 Asia/Shanghai 计算。电脑开机且用户登录时运行，错过的执行在恢复后补跑。DeepSeek Harness 与百炼沿用已发布汇总。发布前后同步远端更新，推送失败时保留本地提交，下次重试。

### Codex 本机日志不完整时

定时任务先核对已发布的 Tokscale 版本、时区、快照日期、每日分项和时长。日志轮转或部分历史无法读取后，保留原有整日记录。只有上一次快照日及之后、各分项和时长均未下降的有效新数据可以更新。按日期替换或新增，不将同一天的新旧总数相加。空扫描、来源不符或冲突数据不能覆盖已有总览。

在 `tools.codex.history_retention` 中，`retained_dates` 记录沿用旧值的受影响日期，`latest_complete_snapshot_at` 标明会话数和并发峰值对应的最后完整快照。缺少完整日志时保留原年度 PNG。已进入历史保留模式且最近有效日没有变化时，重复执行不推进时间戳。完整记录恢复并通过校验后，自动恢复全量统计。已丢失且从未成功发布的用量无法从汇总中还原。

```powershell
# 安装或更新每小时任务（普通用户权限，隐藏运行）。
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/sync-profile.ps1 -InstallTask -Publish

# 手动立即同步并发布。
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/sync-profile.ps1 -Publish

# 移除本机同步任务。
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/sync-profile.ps1 -RemoveTask
```

任务名 SakuraLoveForever-ProfileStats，日志 %LOCALAPPDATA%/SakuraLoveForever/profile-sync.log。本机两个同步任务均从专用检出目录 `%LOCALAPPDATA%/SakuraLoveForever/publisher` 启动，安装任务时在此目录执行上述命令。发布需要该目录处于干净的 main 分支和有效 Git 凭证。日常开发使用项目原目录，定时任务在专用目录采集和发布。采集失败保留旧图，推送失败保留本地提交以便下次重试。恢复后按每小时计划执行。

定时任务通过 `wscript.exe //B` 启动 `scripts/sync-profile-background.vbs`，从进程创建时隐藏 PowerShell；统计 CLI 子进程也使用 Windows 无窗口标志。后台不显示命令行窗口或托盘图标，错误仍保留在上述日志，任务计划程序保留失败退出码。已有任务需重新安装，或只将现有任务的操作更新为此入口；使用每小时触发器并保留原来的登录权限。

需要手动静默运行时可执行：

```powershell
wscript.exe //B //Nologo scripts/sync-profile-background.vbs -Publish
```

GitHub 的 Profile statistics checks 工作流运行测试并检查徽章数据一致性。GitHub 托管 runner 无法读取电脑日志，AI 用量由上述本机任务采集。README 的 Shields/GitHub 图片有缓存，新提交不会保证立刻出现在页面。

## Codex Profile Token 活动

主页的每日、每周和累计图使用 [Codex App Server 的账号用量接口](https://learn.chatgpt.com/docs/app-server#7-token-usage-chatgpt)。每天沿用接口提供的日期，每周从周一开始，累计折线相加图表窗口内的记录。累计图也会单独展示账号累计总量（若接口提供）。公开仓库仅保存三张汇总 SVG。点击每日图可打开原图，悬停格子显示接口返回的日期和按日用量。

本机任务 `SakuraLoveForever-CodexActivity` 每天北京时间 **00:00** 运行，在电脑开机并登录 Windows 后补跑错过的执行。使用本机 `codex` CLI 已登录的 ChatGPT 账号、网络和 Git 凭证，要求干净的 `main` 工作区。读取失败时保留已发布图表，日志位于 `%LOCALAPPDATA%/SakuraLoveForever/codex-activity-sync.log`。这个每日任务继续独立刷新账号三图及套餐时间线；每小时任务也刷新账号三图，但不刷新套餐时间线。

该午夜任务也运行 `scripts/codex_plans.py`，更新徽章下方的 `assets/codex-plan-timeline.svg`。时间线读取默认 `~/.codex/sessions` 与 `~/.codex/archived_sessions` 中的普通和 `.jsonl.zst` 日志，仅采纳 Codex 配额事件里的 `plus`、`prolite`、`pro`，分别展示为 Plus、Pro 100、Pro 200。扫描使用 Python **3.14+** 的标准库 `compression.zstd`，逐帧读取压缩历史。

日期按北京时间汇总。同套餐连续观测合成一个范围，跨度内可以包含无活动日。同一天观测到多个套餐时共享该日期的线段，不同套餐之间的空白日期显示为灰色虚线。图表表达本机日志中观测到的套餐范围，订阅生效和到期日期以账单为准。

日期和套餐代号保留在本机 `%LOCALAPPDATA%/SakuraLoveForever/codex-plan-observations.json`，后续扫描合并这些观测，保留已轮转日志的日期。公开仓库只提交时间线 SVG。扫描和账号 Token 图分别执行，某项失败时仍发布另一项的成功结果，并返回失败状态供任务计划程序重试。

手动回填可运行 `python scripts/codex_plans.py`。测试或迁移时可指定 `--home <Codex日志目录>`、`--state <本地观测JSON>` 和 `--root <输出仓库>`。

```powershell
# 安装或更新每天 00:00 同步任务。
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/sync-profile.ps1 -CodexActivity -InstallTask -Publish

# 手动同步并发布。
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/sync-profile.ps1 -CodexActivity -Publish

# 移除每天 00:00 同步任务。
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/sync-profile.ps1 -CodexActivity -RemoveTask
```

## 验证

回归测试覆盖缓存/推理不重复计数、私有字段不进入汇总、无效导出不覆盖旧统计，以及 token/时间历史下降保护。首次接入已用 ccusage@20.0.26 独立校验 Codex 截至 **2026-10-07** 的历史：两者均为 **1,955,133,139 token**，差值为 0。当前日持续有新调用，不同采集时刻的当日总量可能不同。

Tokscale 和 ccusage 均为 MIT 项目。本仓库没有复制修改它们的展示代码，原生图保留 Tokscale 标识。

## 2026-10-21 更新修复

- Tokscale 从 4.18.0 升到固定的 4.20.0：实测旧版扫描漏掉压缩的 Codex rollout，新版能读取现存 .jsonl.zst，未绕过历史下降保护。部分日志没有受支持的 usage 记录，CLI 会报告遗漏；这些 token 无法凭空补齐。
- 新增非缓存 token、缓存读取和采集时间徽章。时间徽章表示成功采集时间，不表示推送或浏览器缓存刷新时间。非缓存分项不含缓存读取/写入。
- 删除 Issues/PR 与 Reactions 展示，并停止总图中的这两个插件。
- 原先 README 的独立 Star SVG 最后提交于 2026-04-28，总图更新不会更新它；新增独立 stars.yml，每 15 分钟生成它。GitHub Actions 的 schedule 可能排队延迟，并非秒级实时。
- token 任务依赖此电脑开机、登录和 main 工作区干净；联网后下轮重试发布。GitHub 与 Shields 缓存会有额外延迟。
