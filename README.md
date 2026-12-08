<p align="center">
  <img src="assets/hero.webp" alt="douyin-copycat" width="100%">
</p>

<h1 align="center">douyin-copycat</h1>

<p align="center">
  抖音带货爆款取数 → 逐镜拆解 → 纯 AI 生成重制
</p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-22d3ee?style=flat-square" alt="MIT">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/playwright-CDP%20%2B%20real%20Chrome-e8384f?style=flat-square" alt="Playwright">
  <img src="https://img.shields.io/badge/output-pure%20AI%20generated-a78bfa?style=flat-square" alt="Pure AI">
</p>

---

给它一个带货题材关键词。它会自己搜抖音热门样本、挑出可复制的结构、逐镜拆完，然后重建成一条**完全由生成模型产出**的原创带货短片。

结构可以学，素材不能用。原片的画面、音轨、台词、音乐、出镜者、品牌标识，一律不进成片。

<p align="center">
  <img src="assets/pipeline.svg" alt="pipeline" width="100%">
</p>

## 它解决什么问题

想仿一条爆款带货片，通常卡在三件事：

1. **找不到样本** —— 手动刷抖音、看点赞、判断能不能复制，全靠手感。
2. **拆不明白** —— 看完只知道"挺好"，说不出它几个镜头、每镜几秒、谁在说话、运镜怎么走。
3. **做不出来** —— 一上手就想混剪原片，最后既不合规也做不精。

这个项目把三段全接起来：**CLI 取数 → rea-video 拆解 → 纯生成式重建**。

## 两个关键设计

### 一、不实现抖音签名算法

抖音网页接口需要 `a_bogus` / `X-Bogus` 签名。绝大多数下载器的做法是自己逆向这套算法，平台一改版就集体失效。

这里的做法反过来：**用浏览器打开真实页面，让浏览器自己签**，然后拦截 `/aweme/v1/web/*` 的响应。签名算法怎么变都不影响工具，这是它比签名库更耐改版的根本原因。

### 二、接管真实 Chrome，不用自带 Chromium

这一点踩了很久才想明白。Playwright 自带的 Chromium 带自动化指纹，抖音会对它连弹验证码（点选 + 滑块拼图），而且**滑块在窗口里人工都拖不动**——人坐在电脑前也过不去，这不是操作问题。

改成接管本机真实 Chrome 之后：

- 独立 profile 放在项目目录，不碰你日常浏览器
- `--remote-debugging-port` + CDP 接管，窗口启动时强制置前
- 登录、点验证码一切正常
- **登录一次之后，实测连续多次搜索全程零验证**

## 安装

需要 Python 3.10+，以及本机有 Chrome 或 Edge。

```bash
git clone https://github.com/superalp1985/douyin-copycat.git
cd douyin-copycat

python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r scripts/requirements.txt      # Windows
# source .venv/bin/activate && pip install -r scripts/requirements.txt    # macOS / Linux

# 浏览器内核装到项目目录，不占系统盘
PLAYWRIGHT_BROWSERS_PATH="$PWD/tools/ms-playwright" \
  ./.venv/Scripts/python.exe -m playwright install chromium

./.venv/Scripts/python.exe scripts/dy_cli.py doctor
```

Windows 一键：`powershell -ExecutionPolicy Bypass -File scripts/install.ps1`

## 快速开始

**1. 登录一次**（CLI 会拉起真实 Chrome 并把窗口置前，扫码即可，全程不碰账号密码）

```bash
./.venv/Scripts/python.exe scripts/dy_cli.py login
```

凭据用 **Windows DPAPI 加密**落盘，绑定当前系统用户，磁盘上搜不到明文。只保存抖音域名的 cookie，不带其它站点登录态。

**2. 搜题材**

```bash
./.venv/Scripts/python.exe scripts/dy_cli.py search \
  -k "筋膜枪" -n 20 --sort likes --days all \
  --json out/search.json --csv out/search.csv
```

**3. 交给 agent**

> 用 douyin-copycat 做一条「筋膜枪」的带货视频，参考 `out/search.json` 里点赞最高的那条，竖屏 30 秒

之后它会按 `references/workflow.md` 走完全程。

## CLI 命令

| 命令 | 作用 |
|---|---|
| `doctor` | 环境自检：Python / playwright / 内核 / 真实浏览器 / 凭据 / ffmpeg / rea-video |
| `login` | 拉起真实 Chrome，等人工扫码，DPAPI 加密存凭据 |
| `logout` | 删除本地凭据 |
| `search` | 按关键词搜视频，支持排序、时间窗、点赞/粉丝过滤 |
| `hot` | 抓抖音热榜（判断题材是否在榜） |
| `fetch` | 按搜索结果下载参考片 |
| `status` | 输出机器可读状态 JSON |

`search` 主要参数：

| 参数 | 说明 | 默认 |
|---|---|---|
| `-k/--keyword` | 带货题材关键词，必填 | — |
| `-n/--limit` | 目标条数 | 20 |
| `--sort` | `likes` / `latest` / `general` | `likes` |
| `--days` | `all` / `1` / `7` / `182` | `7` |
| `--min-likes` | 最低点赞过滤 | 0 |
| `--max-fans` | 最高粉丝过滤（接口无粉丝数时自动跳过并警告） | 0 |
| `--captcha-wait` | 检测到验证时等人工处理的秒数 | 0 |

## 输出格式

```json
{
  "schema": "douyin-search/v1",
  "keyword": "筋膜枪",
  "route": "ui",
  "effective_request_params": {"sort_type": "1", "publish_time": "0"},
  "stats": {"count": 9, "digg_median": 8089, "digg_max": 98376},
  "items": [
    {
      "aweme_id": "7xxxxxxxxxxxxxx",
      "desc": "这些地方不能用筋膜枪……",
      "duration_ms": 32000,
      "digg_count": 98376,
      "comment_count": 4200,
      "share_count": 1800,
      "hotness": 108200,
      "engagement_ratio": null,
      "author": {"nickname": "...", "follower_count": 0},
      "video_url": "https://...",
      "share_url": "https://www.douyin.com/video/7xxx"
    }
  ]
}
```

`hotness = digg + comment×2 + share×3`。`engagement_ratio` 在粉丝数缺失时是 `null`，不编造。

## 纯生成式边界

硬约束，详见 `references/pure-generation-policy.md`：

| 允许 | 禁止 |
|---|---|
| 文生 / 图生 / 视频参考生成 | 原片画面复用、抽帧贴片、画中画 |
| 模型原生音频（对白 / 音乐 / 音效） | 原片音轨、BGM、音效 |
| 参考图作生成输入 | 实拍插入、屏幕录制 |
| 生成片段拼接 | 代码渲染、模板动画、静态图硬切 |
| 烧字幕、调色、混音 | 贴纸、素材库音乐 |

判定标准只有一条：**把成片拆到帧级和音轨级，能不能找到任何一帧、任何一秒不是模型生成的？** 能，就不合规。

## 人机分工

不追求全自动。这四处交给人：

| 人 | agent |
|---|---|
| 扫码登录（**仅首次**） | 拉 Chrome、置前、检测登录态、加密存凭据 |
| 批准付费生成预算 | 列段数与预估费用 |
| 确认选哪条参考片 | 出 1 主 2 备 + 理由 |
| 最终定稿能不能发 | 自检 `PASS` / `FAIL` 交明细 |

其余全自动：排序、下载、拆解、脚本、生成、22 帧续接、质检、字幕、拼接、打包。

## 已知限制（实测）

| 限制 | 原因 | 对策 |
|---|---|---|
| 单次搜索约 9 条 | 当前账号权重的接口配额，滚动不触发第 2 页 | 选片够用，做榜单统计不够 |
| `follower_count` 多为 0 | 搜索接口不返回粉丝数 | `--max-fans` 自动跳过并警告，改用点赞/时长判断 |
| 召回集偏综合排序 | 搜索框路径会丢 `sort_type` | 拿到后本地按点赞重排，输出有序但召回偏综合 |

失败时不会返回空数组冒充成功：会在 `out/_debug/` 存截图，并区分「缺浏览器 / 人机验证 / 要求登录 / 未捕获响应 / 解析不到字段」五种情形分别报错。

## 目录结构

```text
douyin-copycat/
├── SKILL.md                          # agent 入口
├── references/
│   ├── workflow.md                   # 10 阶段完整流程
│   ├── douyin-cli.md                 # CLI 接入参数、凭据、schema、诊断
│   ├── pure-generation-policy.md     # 纯生成式允许/禁止清单
│   ├── handoff-points.md             # 人工交接点
│   ├── camera-and-dialogue-prompting.md
│   └── video-model-routing.md
├── scripts/
│   ├── dy_cli.py                     # search / hot / login / fetch / doctor
│   ├── creds.py                      # DPAPI 凭据加解密
│   ├── requirements.txt
│   └── install.ps1
└── assets/
    ├── hero.webp
    ├── poster.webp
    └── pipeline.svg
```

## 一图看懂

<p align="center">
  <img src="assets/poster.webp" alt="douyin-copycat：把爆款带货片拆成可复制流水线" width="380">
</p>

## 致谢

分镜与对白方法论改编自 `viral-video-remix`；逐镜拆解依赖 [rea-video](https://github.com/JuneYaooo/rea-video)。

## License

[MIT](LICENSE)
