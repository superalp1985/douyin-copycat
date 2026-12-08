# 抖音 CLI 接入参数与凭据

本文件是 `scripts/dy_cli.py` 的完整接入说明。目标：让 agent 在不接触任何明文凭据的前提下，稳定拿到带货赛道的热门视频素材与结构化指标。

## 1. 技术路线选择（为什么不用现成下载器）

调研结论（2026-12 核对）：

| 路线 | 搜索热门 | 凭据要求 | 风险 |
|---|---|---|---|
| 抖音开放平台 `dy_open_api/v2/search/video/` | 支持 | 应用 client_key + access-token，需申请「视频垂搜」权限 | 个人基本拿不到；配额低；只能看到授权账号维度数据 |
| `f2`（Johnserf-Seed） | **不支持关键词搜索**，只有 one/post/like/collection/mix/live | cookie | pip 版本停在 2024 年底，`--auto-cookie` 受 Chromium V20 加密影响 |
| `TikTokDownloader`（JoeanAmier / DouK） | 支持搜索 + 热榜 | settings.json 写 cookie | 搜索只在交互式 TUI 暴露，Web API 路径未文档化，需 `/docs` 自省 |
| **本 CLI（浏览器导航 + 响应拦截）** | 支持 | 一次性扫码登录 | 依赖 Playwright；页面大改版时拦截规则需更新 |

本 CLI 的核心取舍：**不实现、不维护 `a_bogus` / `X-Bogus` 签名算法**。所有数据都来自「真实 Chromium 打开抖音页面 → 页面自己生成签名 → 拦截 `aweme/v1/web/*` 响应」。平台换签名算法不影响本工具，这是它比第三方下载器更耐改版的原因。

代价：必须真跑浏览器，单次搜索约 15–40 秒；有头模式更稳（无头更易触发滑块）。

## 2. 安装

**用 skill 自带的 E 盘 venv，不要往系统 Python 里装。** 这样 playwright 包和浏览器内核都不占 C 盘，也不污染 WorkBuddy 自带的解释器。

一键：

```powershell
powershell -ExecutionPolicy Bypass -File E:/skills/douyin-copycat/scripts/install.ps1
```

手动等价步骤：

```bash
cd E:/skills/douyin-copycat
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r scripts/requirements.txt
PLAYWRIGHT_BROWSERS_PATH="E:/skills/douyin-copycat/tools/ms-playwright" \
  ./.venv/Scripts/python.exe -m playwright install chromium
./.venv/Scripts/python.exe scripts/dy_cli.py doctor
```

后续所有命令都用 `.venv/Scripts/python.exe`：

```bash
cd E:/skills/douyin-copycat/scripts
../.venv/Scripts/python.exe dy_cli.py doctor
```

**浏览器内核位置**：Playwright 默认装到 `C:\Users\<用户>\AppData\Local\ms-playwright`（150–300MB）。`dy_cli.py` 启动时自动把 `PLAYWRIGHT_BROWSERS_PATH` 指向 `tools/ms-playwright`（E 盘）。安装与运行必须用同一路径，否则 `doctor` 报「chromium 内核未下载」。

`doctor` 四项（python / playwright / chromium 内核 / 凭据）都就绪后才往下走。ffmpeg 与 rea-video 缺失不阻塞取数，但阶段 4 拆解前必须补齐。

## 3. 凭据接入（不明文）

### 3.1 安全模型

- 凭据落在 `.credentials/douyin_state.bin`，**Windows DPAPI（CryptProtectData）加密**。
- 密文与当前 Windows 用户 SID 绑定：换用户、换机器都解不开，也不需要额外设密码。
- 文件权限被 `icacls` 收窄到仅当前用户。
- 凭据**永不出现在**：命令行参数、stdout、日志、结果 JSON、任务包、截图。
- 非 Windows 环境回退为 XOR+base64 混淆，并在 stderr 明确警告「不构成加密」。

### 3.2 方式 A：扫码登录（推荐）

```bash
../.venv/Scripts/python.exe dy_cli.py login --timeout 300
```

会弹出一个真实 Chromium 窗口，用抖音 App 扫码（或手机号验证码）登录。工具检测到 `sessionid` 类会话 cookie 后自动加密落盘并关闭窗口。**全程不需要把账号密码告诉 agent。**

### 3.3 方式 B：导入已有凭据文件

如果浏览器里已经登录，用户可自行导出后交给工具，agent 只传路径：

```bash
../.venv/Scripts/python.exe dy_cli.py login --from-file "D:/path/to/storage_state.json"
```

接受两种形态：
- Playwright `storage_state.json`（含 `cookies` + `origins`）
- 纯 cookies 数组（工具会自动包成 storage_state）

导入成功后加密落盘，原始文件由用户自行删除。**不要把这个文件放进项目目录或提交到 git。**

### 3.4 凭据操作

```bash
../.venv/Scripts/python.exe dy_cli.py status     # 机器可读状态，不含凭据内容
../.venv/Scripts/python.exe dy_cli.py logout     # 删除本地凭据
```

### 3.5 Cookie 过期

现象：`search` 报「未捕获到搜索接口响应」或结果条数异常少。

处理：`login` 重新扫码。抖音网页 cookie 通常数天到数周失效一次，取决于登录设备数与风控。

### 3.6 浏览器：接管本机真实 Chrome

**不要用 Playwright 自带 Chromium 跑抖音。** 实测（2026-12-08）：自带内核带自动化指纹，抖音会连续弹验证码（点选 + 滑块），而且滑块在窗口里人工拖不动——人坐在电脑前也过不去。

所以 CLI 优先接管本机真实 Chrome：

| 项 | 值 |
|---|---|
| 独立 profile | `E:/skills/douyin-copycat/.chrome-profile`（不碰用户日常浏览器） |
| 接管方式 | `--remote-debugging-port=9222` + Playwright `connect_over_cdp` |
| 启动时机 | 首次自动启动；已在运行则直接接上，不重复开窗 |
| 窗口处理 | 启动后 `SetForegroundWindow` 置前，避免人错过 |
| 覆盖端口 | 环境变量 `DY_CDP_URL`，默认 `http://127.0.0.1:9222` |

真实 Chrome 里人工登录、点验证码一切正常。**实测：登录一次之后，搜索不再弹任何验证，全自动跑通。**

找不到 Chrome / Edge 时，CLI 会明确打印缺失项并给出三条解决路径（装 Chrome、装 WorkBuddy 浏览器控制插件、手动开调试端口），然后回退到自带 Chromium 继续——但会再警告一次「验证码大概率无法人工通过」。

CDP 模式下绝不 `close()` 浏览器（那会关掉用户的 Chrome），只关闭自己开的 tab。登录态靠 Chrome profile 持久化，不需要每次导出 cookie。

### 3.7 已知限制（实测）

| 限制 | 原因 | 影响与对策 |
|---|---|---|
| 单次搜索约 9 条 | 当前账号权重下的接口配额，滚动不触发第 2 页 | 选片够用（能挑出几条爆款）；做榜单/统计不够，需换更高权重账号 |
| `follower_count` 多为 0 | 搜索接口不返回粉丝数 | `--max-fans` 会自动检测并跳过，打警告；改用点赞绝对值、时长、文案质量判断低粉爆款 |
| 召回集是综合排序 | 首页搜索框路径会丢 URL 的 `sort_type` | 工具拿到后**本地按点赞重排**，保证输出有序；但召回仍偏综合。要严格「最多点赞」用 URL 直达路径，代价是结果更少 |

## 4. 命令参考

### `search` —— 按带货题材搜热门视频

```bash
../.venv/Scripts/python.exe dy_cli.py search -k "防晒衣" -n 30 --sort likes --days 7 \
  --min-likes 50000 --max-fans 100000 \
  --json out/search_fangshaiyi.json --csv out/search_fangshaiyi.csv
```

| 参数 | 说明 | 默认 |
|---|---|---|
| `-k/--keyword` | 带货题材关键词，必填。中文直接传，不要转义 | — |
| `-n/--limit` | 目标条数 | 20 |
| `--sort` | `likes`（最多点赞）/ `latest`（最新）/ `general`（综合） | `likes` |
| `--days` | 时间窗 `all` / `1` / `7` / `182` | `7` |
| `--min-likes` | 最低点赞过滤 | 0 |
| `--max-fans` | 最高粉丝过滤 —— 找「低粉爆款」。**注意**：接口多数不返回粉丝数，此时会自动跳过并警告 | 0 |
| `--headless` | 无头模式，更快但更易被风控 | 关闭 |
| `--captcha-wait SEC` | 检测到验证码时等人类手动完成的秒数，`0` 直接报错 | 0 |
| `--json` / `--csv` | 输出路径 | 自动命名 |

**选片建议**：带货选题优先看「结构可复制」的片子——小号跑出大流量的结构比千万大号更值得学。理想情况用 `--min-likes 20000 --max-fans 50000` 筛，但**粉丝数常常拿不到**（见 3.7），此时改用点赞绝对值 + 视频时长 + 文案质量人工判断，不要因为筛选器失效就交空结果。

排序说明：URL 参数未必被前端完全采纳，因此工具在拿到数据后会**再本地排一次序**，并对比 `effective_request_params.sort_type`，不一致时打警告。这样保证结果符合你的意图，而不是静默错序。

### `hot` —— 抖音热榜

```bash
../.venv/Scripts/python.exe dy_cli.py hot --json out/hot.json
```

拿到 `word` / `hot_value` / `position`。用途：判断某题材当前是否在热榜上、有没有可蹭的话题词。热榜是**话题词**，不是视频，找到话题词后仍要用 `search` 拿具体片子。

### `fetch` —— 下载参考视频

```bash
../.venv/Scripts/python.exe dy_cli.py fetch --json out/search_fangshaiyi.json -n 5 \
  --out E:/skills/douyin-copycat/out/inbox
```

| 参数 | 说明 |
|---|---|
| `--json` | `search` 产出的结果文件，必填 |
| `--ids` | 只下指定 `aweme_id`，逗号分隔 |
| `-n/--limit` | 下载条数 |
| `--out` | 落盘目录 |

产出 `{序号}_{aweme_id}_{文案片段}.mp4` 与 `_manifest.json`。已存在文件自动跳过。下载走浏览器上下文请求，继承登录 cookie，不需要额外鉴权。

### `doctor` / `status`

`doctor` 给人看：Python / playwright / chromium 内核 / 凭据 / ffmpeg / rea-video。
`status` 给 agent 读：结构化 JSON，可直接解析。

## 5. 输出 schema

`douyin-search/v1`：

```json
{
  "schema": "douyin-search/v1",
  "keyword": "防晒衣",
  "captured_at": "2026-12-08T11:40:00+08:00",
  "requested": {"sort": "likes", "days": "7", "limit": 30},
  "effective_request_params": {"sort_type": "1", "publish_time": "7"},
  "stats": {"count": 30, "digg_median": 82000, "digg_max": 940000},
  "items": [
    {
      "aweme_id": "7xxxxxxxxxxxxxx",
      "desc": "文案原样",
      "create_time": 1764800000,
      "duration_ms": 32000,
      "digg_count": 320000,
      "comment_count": 12000,
      "share_count": 8800,
      "collect_count": 21000,
      "hotness": 372400,
      "engagement_ratio": 6.8,
      "author": {"nickname": "xx", "sec_uid": "...", "follower_count": 47000},
      "video_url": "https://...",
      "cover_url": "https://...",
      "music_title": "原声",
      "share_url": "https://www.douyin.com/video/7xxx"
    }
  ]
}
```

字段约定：

- `hotness = digg + comment*2 + share*3`，用于跨条比较热度。
- `engagement_ratio = (digg+comment+share) / follower_count`，**粉丝数缺失时为 `null`，不编造**。大于 1 通常已是爆款级互动。实测中该字段经常是 `null`，因为搜索接口不给 `follower_count`。
- `video_url` 为网页播放地址，`fetch` 直接可用。有时为空（图文笔记或接口未给 play_addr），`fetch` 会跳过并提示。
- 所有数值原样来自接口，不做估算、不补值。

## 6. 失败诊断

工具失败时不会返回空数组冒充成功，会：

1. 在 `out/_debug/` 存一张当时页面截图；
2. stderr 明确区分失败类型：

| 报错 | 含义 | 谁来处理 | 怎么办 |
|---|---|---|---|
| `缺少浏览器 … 未找到 Chrome / Edge` | 没有真实浏览器可接管 | **人类** | 装 Chrome/Edge，或装 WorkBuddy 浏览器控制插件，然后重跑 |
| `抖音弹出了人机验证` | 触发图形/滑块验证码 | **人类** | 用真实 Chrome（默认就是）直接在窗口里点掉；加 `--captcha-wait 180` 让它等着 |
| `页面要求登录` | 未登录 / 登录态失效 | **人类** | 跑 `login` 扫码（一次性，之后免验证） |
| `未捕获到搜索接口响应`（hits=0） | 接口没被触发：登录态失效、验证码拦在前面、或前端改版 | agent 先判类型，需要登录时交人 | `doctor` → `login` → 重跑；仍有问题看截图 |
| `接口有响应但解析不到作品字段` | 接口字段结构变了 | agent | 报告给用户，**不要硬造字段** |

**验证码只在该出现的时候出现**：真实 Chrome + 已登录的前提下，实测搜索全程不弹验证。如果反复弹，八成是登在自带 Chromium 上跑，或 cookie 已过期。

**是否要全自动？不要。** 验证码、登录这类需要人的环节就交给人——agent 报清状态、给出具体操作、等回话，不做自动破解、不连刷重试。见 [handoff-points.md](handoff-points.md)。

遇到滑块或点选验证时，用有头模式（默认）重跑，人工在窗口里过掉。过完后登录态会一并保存，后续一段时间不再弹。

## 7. 合规边界（硬性）

- 只对**公开可见**内容取数，不尝试获取私密账号、付费内容、非公开数据。
- 请求频率保持人类节奏：单次搜索一轮，不并发轰炸，不做全站爬取。
- 下载的参考视频**只用于结构分析与节奏参照**。成片必须是纯生成内容，原片画面、音轨、字幕不得进入成片（见 `pure-generation-policy.md`）。
- 原片的台词、音乐、出镜者、品牌标识不得复用。结构可学，表达不可抄。
- 平台风控是客观存在的：被限流或验证时停下来处理，不要靠换 IP、换账号硬绕。
