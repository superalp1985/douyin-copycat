#!/usr/bin/env python3
"""抖音爆款素材 CLI —— 搜索 / 热榜 / 登录 / 下载

设计原则（重要）：
1. 不实现、不维护平台签名算法（a_bogus / X-Bogus）。全部数据经由真实浏览器
   页面导航 + 响应拦截取得，签名由浏览器自己生成。平台改算法不影响本工具。
2. 凭据只落在本地加密文件，永不出现在命令行参数、stdout、日志、JSON 产物里。
3. 拦截失败必须显式报错并留证（截图 + 原始响应样本），绝不返回空列表冒充成功。

用法见 references/douyin-cli.md。
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote, urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent))
import creds  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except Exception:
    pass

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = SKILL_ROOT / "out"
DEBUG_DIR = SKILL_ROOT / "out" / "_debug"
CST = timezone(timedelta(hours=8))

# 浏览器内核默认会被装到 C 盘的 %USERPROFILE%\AppData\Local\ms-playwright（约 150-300MB）。
# 这里默认指向 E 盘 skill 目录，与 install.ps1 保持一致；用户显式设置时以用户为准。
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(SKILL_ROOT / "tools" / "ms-playwright"))

SEARCH_URL = "https://www.douyin.com/search/{kw}?type=video{extra}"
HOT_URL = "https://www.douyin.com/hot"
HOME_URL = "https://www.douyin.com/"
REPO_URL = "https://github.com/superalp1985/douyin-copycat"

SORT_MAP = {"general": "0", "likes": "1", "latest": "2"}
DAYS_MAP = {"all": "0", "1": "1", "7": "7", "182": "182", "180": "182"}


# ---------------------------------------------------------------- 通用工具


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def die(msg: str, code: int = 2) -> "None":
    print(f"[错误] {msg}", file=sys.stderr, flush=True)
    raise SystemExit(code)


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def ensure_playwright():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        die(
            "未安装 playwright。先执行：\n"
            f"  {sys.executable} -m pip install -r \"{SKILL_ROOT / 'scripts' / 'requirements.txt'}\"\n"
            "  python -m playwright install chromium"
        )
    return sync_playwright


def browser_ctx(pw, headed: bool, state: dict | None, locale: str = "zh-CN"):
    """启动 Chromium 并返回 (browser, context)。

    凭据走 storage_state，不用持久化 user-data-dir，避免与加密凭据文件状态冲突。
    headless=False 时窗口真实渲染，抖音对无头浏览器风控更严。
    """
    browser = pw.chromium.launch(
        headless=not headed,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-default-browser-check",
            "--disable-infobars",
            # 有头模式下把窗口放到显眼位置，避免用户错过需要人工处理的验证码
            "--window-position=100,100",
            "--window-size=1280,860",
        ],
    )
    ctx = browser.new_context(
        locale=locale,
        timezone_id="Asia/Shanghai",
        viewport={"width": 1280, "height": 800},
        storage_state=state or None,
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
    )
    ctx.add_init_script(
        "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        "Object.defineProperty(navigator,'languages',{get:()=>['zh-CN','zh']});"
    )
    return browser, ctx


# ------------------------------------------------- 接管本机真实 Chrome
#
# Playwright 自带 Chromium 带自动化指纹：抖音不但弹验证码，人工在窗口里
# 连拼图都拖不动。所以优先接管本机真实 Chrome：
#   - 独立 profile（E 盘），不动用户日常浏览器
#   - 开 --remote-debugging-port，Playwright 通过 CDP 接管
#   - 人类在这个真 Chrome 里登录、点验证都完全正常
# 端口不通时才回退到自带 Chromium。

CDP_PORT = 9222
CDP_URL = os.environ.get("DY_CDP_URL", f"http://127.0.0.1:{CDP_PORT}")
CHROME_PROFILE = SKILL_ROOT / ".chrome-profile"
CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)


def _find_chrome() -> str | None:
    for p in CHROME_CANDIDATES:
        if p and Path(p).exists():
            return p
    return None


def cdp_alive(url: str = CDP_URL) -> bool:
    import urllib.request

    try:
        with urllib.request.urlopen(f"{url}/json/version", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def launch_real_chrome(wait_seconds: int = 30) -> bool:
    """用独立 profile 启动本机 Chrome 并开调试端口。已开则立即返回 True。"""
    if cdp_alive():
        return True
    exe = _find_chrome()
    if not exe:
        log("=" * 56)
        log("[缺少浏览器] 本机没有找到 Chrome / Edge")
        log("  抖音验证码需要人工在真实浏览器里点击，自带 Chromium 点不动。")
        log("  请任选其一：")
        log("    1) 安装 Google Chrome 或 Microsoft Edge")
        log("    2) 安装 WorkBuddy 浏览器控制插件（设置 > Agent > 浏览器控制）")
        log("    3) 手动启动带调试端口的 Chrome：")
        log(f'       chrome.exe --remote-debugging-port={CDP_PORT} '
            f'--user-data-dir="{CHROME_PROFILE}"')
        log("  暂时会用自带 Chromium 继续，但验证码大概率无法人工通过。")
        log("=" * 56)
        return False
    CHROME_PROFILE.mkdir(parents=True, exist_ok=True)
    log(f"[浏览器] 启动本机 {Path(exe).stem}")
    try:
        subprocess.Popen(
            [
                exe,
                f"--remote-debugging-port={CDP_PORT}",
                f"--user-data-dir={CHROME_PROFILE}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
                "--window-position=100,100",
                "--window-size=1280,880",
                HOME_URL,
            ],
            close_fds=True,
        )
    except Exception as exc:
        log(f"[浏览器] 启动失败：{type(exc).__name__}")
        return False
    for _ in range(wait_seconds):
        time.sleep(1)
        if cdp_alive():
            return True
    return False


def _focus_browser_window() -> None:
    """把浏览器窗口强行拉到前台。Chrome 复用已有窗口时不会自己弹到最前。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hits: list = []
        EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _lparam):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                title = buf.value
                if any(k in title for k in ("抖音", "Douyin", "Chrome", "Edge")):
                    hits.append((hwnd, title))
            return True

        user32.EnumWindows(EnumProc(cb), 0)
        for hwnd, title in hits:
            if user32.IsWindowVisible(hwnd):
                user32.ShowWindow(hwnd, 9)          # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
                log(f"[浏览器] 窗口已置前：{title[:40]}")
                return
    except Exception:
        pass


def attach_browser(pw, headed: bool = True, state: dict | None = None):
    """优先接管真实 Chrome。返回 (browser, ctx, mode)，mode ∈ cdp / launch。"""
    if launch_real_chrome():
        try:
            browser = pw.chromium.connect_over_cdp(CDP_URL)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            log("[浏览器] 已接管本机真实 Chrome（人工操作验证码无障碍）")
            return browser, ctx, "cdp"
        except Exception as exc:
            log(f"[浏览器] CDP 接管失败（{type(exc).__name__}），回退自带内核")
    browser, ctx = browser_ctx(pw, headed=headed, state=state)
    log("[浏览器] 回退到自带 Chromium（自动化指纹，验证码可能拖不动）")
    log("[浏览器] 若验证码卡住：装 Chrome/Edge 或装 WorkBuddy 浏览器控制插件，再重跑")
    return browser, ctx, "launch"


def teardown(browser, ctx, mode: str, page=None) -> None:
    """CDP 模式下绝不 close 浏览器 —— 那会关掉用户的 Chrome。只关自己开的 tab。"""
    if mode == "cdp":
        if page is not None:
            try:
                page.close()
            except Exception:
                pass
        return
    for closer in (ctx.close, browser.close):
        try:
            closer()
        except Exception:
            pass


# ---------------------------------------------------- 响应拦截与 aweme 提取


def _collect_awemes(node, bucket: list) -> None:
    """递归查找所有长成作品对象的 dict。不假设固定路径，兼容接口改版。"""
    if isinstance(node, dict):
        if node.get("aweme_id") and isinstance(node.get("statistics", {}), dict):
            bucket.append(node)
            return
        for v in node.values():
            _collect_awemes(v, bucket)
    elif isinstance(node, list):
        for v in node:
            _collect_awemes(v, bucket)


def _first_url(container) -> str:
    if not isinstance(container, dict):
        return ""
    for key in ("url_list", "urlList"):
        urls = container.get(key)
        if isinstance(urls, list) and urls:
            return urls[0]
    return ""


def normalize(aweme: dict) -> dict:
    video = aweme.get("video") or {}
    author = aweme.get("author") or {}
    stats = aweme.get("statistics") or {}
    music = aweme.get("music") or {}

    digg = int(stats.get("digg_count") or 0)
    comment = int(stats.get("comment_count") or 0)
    share = int(stats.get("share_count") or 0)
    collect = int(stats.get("collect_count") or 0)
    fans = int(author.get("follower_count") or 0)

    # 低粉爆款信号：互动量 / 粉丝量。粉丝数缺失时不编造，留 null。
    engagement_ratio = round((digg + comment + share) / fans, 3) if fans > 0 else None

    return {
        "aweme_id": str(aweme.get("aweme_id") or ""),
        "desc": (aweme.get("desc") or "").strip(),
        "create_time": int(aweme.get("create_time") or 0),
        "duration_ms": int(video.get("duration") or 0),
        "digg_count": digg,
        "comment_count": comment,
        "share_count": share,
        "collect_count": collect,
        "hotness": digg + comment * 2 + share * 3,
        "author": {
            "nickname": (author.get("nickname") or "").strip(),
            "sec_uid": author.get("sec_uid") or "",
            "follower_count": fans,
        },
        "engagement_ratio": engagement_ratio,
        "video_url": _first_url(video.get("play_addr")) or _first_url(video.get("bit_rate", [{}])[0] if video.get("bit_rate") else {}),
        "cover_url": _first_url(video.get("cover")),
        "music_title": (music.get("title") or "").strip(),
        "share_url": f"https://www.douyin.com/video/{aweme.get('aweme_id')}" if aweme.get("aweme_id") else "",
    }


def dedupe(items: list) -> list:
    seen, out = set(), []
    for it in items:
        if it["aweme_id"] and it["aweme_id"] not in seen:
            seen.add(it["aweme_id"])
            out.append(it)
    return out


class Capture:
    """挂到 page 上收集目标接口响应。"""

    def __init__(self, patterns: tuple[str, ...]):
        self.patterns = patterns
        self.awemes: list = []
        self.requests: list = []
        self.samples: list = []
        self.hits = 0

    def handler(self, response):
        url = response.url
        if not any(p in url for p in self.patterns):
            return
        try:
            if response.request.method != "GET":
                return
            body = response.json()
        except Exception:
            return
        self.hits += 1
        self.requests.append(url)
        found: list = []
        _collect_awemes(body, found)
        if found:
            self.awemes.extend(found)
            if len(self.samples) < 1:
                self.samples.append({k: type(v).__name__ for k, v in list(body.items())[:8]})


def _alert() -> None:
    """响两声提醒用户去看浏览器窗口。仅 Windows 有效，失败静默。"""
    try:
        import winsound

        winsound.Beep(880, 250)
        winsound.Beep(1320, 350)
    except Exception:
        pass


def wait_for_captcha_clear(page, seconds: int) -> bool:
    """有头模式下等待用户人工完成验证。返回是否已放行。seconds<=0 表示不等。"""
    if seconds <= 0:
        return False
    kind, _ = detect_blocker(page)
    if kind != "captcha":
        return False
    try:
        page.bring_to_front()
    except Exception:
        pass
    _alert()
    log("=" * 56)
    log(f"[需要你操作] 浏览器窗口已弹出，请在里面完成验证码")
    log(f"             （点两个长得一样的形状，然后按「确认」）")
    log(f"             最多等 {seconds} 秒，通过后自动继续")
    log("=" * 56)
    deadline = time.time() + seconds
    while time.time() < deadline:
        page.wait_for_timeout(2500)
        if detect_blocker(page)[0] != "captcha":
            log("[继续] 验证已通过，接着取数")
            return True
    log("[超时] 未在限定时间内完成验证")
    return False


def persist_state(ctx) -> None:
    """把浏览器当前 storage_state 加密回写。验证通过后 cookie 会更新，回写能减少下次验证。"""
    try:
        creds.store_state(ctx.storage_state())
        log("[凭据] 已更新本地加密凭据")
    except Exception as exc:
        log(f"[凭据] 回写失败（不影响本次结果）：{type(exc).__name__}")


SEARCH_BOX_SELECTORS = (
    'input[data-e2e="searchbar-input"]',
    'input[placeholder*="搜索"]',
    '#search-input',
    'input[type="search"]',
)


def human_search(page, keyword: str, captcha_wait: int) -> bool:
    """先到首页再用搜索框输入。真人路径，比直接拉搜索 URL 过风控率高得多。

    成功发出搜索请求返回 True；找不到搜索框或异常返回 False，由调用方回退到 URL 直达。
    """
    try:
        page.goto(HOME_URL, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(3000)
        wait_for_captcha_clear(page, captcha_wait)
        if detect_blocker(page)[0] == "captcha":
            return False

        box = None
        for sel in SEARCH_BOX_SELECTORS:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    box = el
                    break
            except Exception:
                continue
        if box is None:
            return False

        box.click()
        page.wait_for_timeout(500)
        box.fill(keyword)
        page.wait_for_timeout(400)
        page.keyboard.press("Enter")
        page.wait_for_timeout(4500)
        # 搜索动作本身也可能触发验证
        wait_for_captcha_clear(page, captcha_wait)
        return detect_blocker(page)[0] != "captcha"
    except Exception:
        return False


def scroll_until(page, capture: Capture, limit: int, max_rounds: int = 30, captcha_wait: int = 0) -> bool:
    """滚动加载，直到够数或没有新增。返回是否因验证码超时而中止。

    抖音搜索是瀑布流，用 scrollTo 到底比 mouse.wheel 更容易触发下一页请求。
    验证码常在滚动过程中延迟弹出，所以每轮都检查。
    """
    last = 0
    stale = 0
    for _ in range(max_rounds):
        if len(dedupe(capture.awemes)) >= limit:
            return False
        if captcha_wait and detect_blocker(page)[0] == "captcha":
            log(f"[拦截] 滚动过程中弹验证，当前已取 {len(capture.awemes)} 条")
            if not wait_for_captcha_clear(page, captcha_wait):
                return True
        try:
            # 逐屏滚动比一次跳到底更容易触发瀑布流下一页请求
            page.evaluate("() => window.scrollBy(0, window.innerHeight * 2)")
        except Exception:
            page.mouse.wheel(0, 2000)
        page.wait_for_timeout(2200)
        cur = len(capture.awemes)
        if cur == last:
            stale += 1
            if stale >= 5:
                return False
        else:
            stale = 0
        last = cur
    return False


def save_debug(page, tag: str) -> None:
    try:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        shot = DEBUG_DIR / f"{tag}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        page.screenshot(path=str(shot), full_page=False)
        log(f"[诊断] 已保存截图：{shot}")
    except Exception:
        pass


CAPTCHA_TEXTS = (
    "点击两个形状相同的物体",
    "拖动滑块",
    "请完成下列验证",
    "请完成安全验证",
    "verify you are human",
)
LOGIN_TEXTS = ("扫码登录", "登录后查看", "登录后可查看", "立即登录")


def detect_blocker(page) -> tuple[str, str]:
    """识别阻塞类型。返回 (kind, 人话说明)，kind ∈ captcha / login / unknown。

    抖音页面常驻一个隐藏的 captcha iframe，只要登录过就一直存在。
    所以不能只看 frame url 存在就判验证码，必须要求它**可见且够大**（真的弹出来了）。
    """
    # 1) 可见的验证码 iframe 才算真的弹窗
    for fr in page.frames:
        u = (fr.url or "").lower()
        if "captcha" not in u and "/verify" not in u:
            continue
        try:
            box = fr.frame_element().bounding_box()
        except Exception:
            box = None
        if box and box.get("width", 0) >= 120 and box.get("height", 0) >= 120:
            return ("captcha", "抖音弹出了图形/滑块验证码")

    # 2) 页面可见文本兜底（同源弹窗或不带 captcha 路径的验证页）
    try:
        text = page.evaluate("() => (document.body ? document.body.innerText : '')")
    except Exception:
        text = ""
    if any(t in text for t in CAPTCHA_TEXTS):
        return ("captcha", "抖音弹出了图形/滑块验证码")
    if any(t in text for t in LOGIN_TEXTS):
        return ("login", "页面要求登录")
    return ("unknown", "")


# ------------------------------------------------------------------- 命令


def cmd_doctor(_args) -> int:
    ok = True
    log("=== 环境检查 ===")
    log(f"Python           : {sys.version.split()[0]}  ({sys.executable})")

    try:
        import playwright
        from playwright.sync_api import sync_playwright
        log(f"playwright       : {getattr(playwright, '__version__', '已安装')}")
        with sync_playwright() as pw:
            try:
                path = pw.chromium.executable_path
                exists = Path(path).exists() if path else False
                log(f"chromium 内核     : {'就绪' if exists else '未下载'}")
                ok = ok and exists
                if not exists:
                    log("  → 执行：python -m playwright install chromium")
            except Exception as exc:
                log(f"chromium 内核     : 不可用（{type(exc).__name__}）")
                ok = False
    except ImportError:
        log("playwright       : 未安装")
        log(f"  → 执行：{sys.executable} -m pip install -r {SKILL_ROOT / 'scripts' / 'requirements.txt'}")
        ok = False

    log(f"凭据状态         : {creds.describe()}")
    log(f"工作目录         : {SKILL_ROOT}")
    log(f"输出目录         : {DEFAULT_OUT}")

    exe = _find_chrome()
    if exe:
        log(f"真实浏览器       : {exe}")
        log(f"CDP 端口 {CDP_PORT}     : {'已监听' if cdp_alive() else '未监听（search 会自动启动）'}")
    else:
        log("真实浏览器       : 未找到 Chrome / Edge（非致命，但验证码会卡住）")
        log("  → 抖音验证码需要真实浏览器才能人工点击")
        log("  → 装 Chrome/Edge，或装 WorkBuddy 浏览器控制插件")

    ffmpeg = shutil_which("ffmpeg")
    log(f"ffmpeg           : {ffmpeg or '未找到（分析阶段需要，建议安装）'}")
    rea = shutil_which("rea-video")
    log(f"rea-video        : {rea or '未找到（拆片阶段需要）'}")
    log("")
    log(f"项目主页         : {REPO_URL}")
    return 0 if ok else 1


def shutil_which(name: str):
    from shutil import which

    return which(name)


def cmd_login(args) -> int:
    if args.from_file:
        src = Path(args.from_file).expanduser()
        if not src.exists():
            die(f"指定的凭据文件不存在：{src}")
        try:
            state = json.loads(src.read_text(encoding="utf-8"))
        except Exception as exc:
            die(f"凭据文件不是合法 JSON（{type(exc).__name__}）。应为 Playwright storage_state 或包含 cookies 的站点 Cookie 导出。")
        if "cookies" not in state and isinstance(state, list):
            state = {"cookies": state, "origins": []}
        path = creds.store_state(filter_douyin_state(state))
        log(f"[完成] 已加密保存凭据：{path}（仅抖音域名 cookie）")
        log(f"[提示] 原始导入文件可自行删除：{src}")
        return 0

    ensure_playwright()
    from playwright.sync_api import sync_playwright

    log("即将打开浏览器窗口。请在其中用抖音 App 扫码登录（或手机号验证码登录）。")
    log(f"登录成功后无需操作，工具会自动保存凭据；最长等待 {args.timeout} 秒。")

    with sync_playwright() as pw:
        browser, ctx, mode = attach_browser(pw, headed=True, state=None)
        page = ctx.new_page()
        try:
            page.bring_to_front()
        except Exception:
            pass
        _alert()
        if page.url in ("", "about:blank"):
            page.goto(HOME_URL, wait_until="domcontentloaded", timeout=60_000)

        deadline = time.time() + args.timeout
        state = None
        _focus_browser_window()
        log("=" * 56)
        log("[需要你操作] 请在弹出的 Chrome 窗口里登录抖音")
        log("             扫码或手机验证码都行；若弹验证码，直接在窗口里点掉")
        log(f"             登录成功后自动保存，最多等 {args.timeout} 秒")
        log("=" * 56)
        while time.time() < deadline:
            page.wait_for_timeout(2000)
            try:
                names = {c.get("name") for c in ctx.cookies()}
            except Exception:
                break
            if names & {"sessionid", "sessionid_ss", "sid_guard", "sid_tt"}:
                page.wait_for_timeout(2500)  # 等登录后其余 cookie 补齐
                state = filter_douyin_state(ctx.storage_state())
                break
        if not state or not state.get("cookies"):
            save_debug(page, "login_fail")
            teardown(browser, ctx, mode, page)
            die(
                "登录超时：未检测到有效登录态。请确认已在窗口内完成扫码登录。\n"
                "也可用 `login --from-file <storage_state.json>` 导入你自己导出的凭据。"
            )
        path = creds.store_state(state)
        teardown(browser, ctx, mode, page)
    log(f"[完成] 登录态已加密保存：{path}（仅抖音域名 cookie）")
    log("[安全] Windows DPAPI 加密，仅当前系统用户可解密；不要拷贝该文件到其他机器。")
    return 0
    log(f"[完成] 登录态已加密保存：{path}")
    log("[安全] 凭据由 Windows DPAPI 加密，仅当前系统用户可解密；不要拷贝该文件到其他机器。")
    return 0


def cmd_logout(_args) -> int:
    removed = creds.clear()
    log("[完成] 已删除本地凭据" if removed else "[提示] 本地没有凭据")
    return 0


def filter_douyin_state(state: dict) -> dict:
    """只保留抖音相关 cookie/origin。

    凭据文件是加密的，但没理由把用户其它站点的登录态也一起存进去。
    """
    keys = ("douyin", "amemv", "ixigua", "bytedance")
    cookies = [
        c
        for c in (state.get("cookies") or [])
        if any(k in (c.get("domain") or "").lower() for k in keys)
    ]
    origins = [o for o in (state.get("origins") or []) if "douyin" in (o.get("origin") or "").lower()]
    return {"cookies": cookies, "origins": origins}


def _load_or_warn_state():
    try:
        return creds.load_state()
    except creds.CredentialError as exc:
        log(f"[警告] {exc}")
        log("[警告] 将以游客态继续。游客态搜索结果明显偏少，且更易触发风控。")
        return None


def cmd_search(args) -> int:
    ensure_playwright()
    from playwright.sync_api import sync_playwright

    keyword = args.keyword.strip()
    if not keyword:
        die("关键词不能为空")

    extra = ""
    sort_val = SORT_MAP.get(args.sort, "1")
    days_val = DAYS_MAP.get(str(args.days), "7")
    extra += f"&sort_type={sort_val}&publish_time={days_val}"
    if args.duration:
        extra += f"&video_duration={args.duration}"
    url = SEARCH_URL.format(kw=quote(keyword), extra=extra)

    state = _load_or_warn_state()
    log(f"[搜索] 关键词：{keyword}  排序：{args.sort}  时间窗：{args.days} 天  目标条数：{args.limit}")

    with sync_playwright() as pw:
        browser, ctx, mode = attach_browser(pw, headed=not args.headless, state=state)
        page = ctx.new_page()
        if not args.headless:
            try:
                page.bring_to_front()
            except Exception:
                pass
        cap = Capture(patterns=("/aweme/v1/web/search", "/aweme/v1/web/general/search"))

        def on_response(r):
            cap.handler(r)

        page.on("response", on_response)

        # 路线 A：首页 → 搜索框输入。真人路径，过风控率显著高于直接拉搜索 URL。
        route = "url"
        if human_search(page, keyword, args.captcha_wait):
            route = "ui"
            log("[路径] 首页搜索框输入")
        else:
            log("[路径] URL 直达（搜索框不可用或仍被验证拦截）")
            page.goto(url, wait_until="domcontentloaded", timeout=90_000)
            page.wait_for_timeout(3500)
            if wait_for_captcha_clear(page, args.captcha_wait):
                page.goto(url, wait_until="domcontentloaded", timeout=90_000)
                page.wait_for_timeout(3500)

        scroll_until(page, cap, args.limit)

        items = dedupe([normalize(a) for a in cap.awemes])
        req_params = {}
        if cap.requests:
            parsed = parse_qs(urlparse(cap.requests[-1]).query)
            req_params = {k: v[0] for k, v in parsed.items()}

        if not items:
            save_debug(page, "search_fail")
            kind, hint = detect_blocker(page)
            teardown(browser, ctx, mode, page)
            if kind == "captcha":
                die(
                    f"{hint}。\n"
                    "这是抖音风控，不是工具故障。处理办法：去掉 --headless 用有头模式重跑，"
                    "在弹出的窗口里人工完成验证后再让它继续；或先 `login` 扫码登录，登录态能显著降低验证码概率。\n"
                    f"诊断截图见 {DEBUG_DIR}。"
                )
            if kind == "login":
                die(
                    "页面要求登录。先 `login` 扫码，再重跑本命令。\n"
                    f"诊断截图见 {DEBUG_DIR}。"
                )
            if cap.hits == 0:
                die(
                    "未捕获到搜索接口响应。可能原因：登录态失效、触发验证码、或抖音前端改版。\n"
                    f"诊断截图已保存到 {DEBUG_DIR}。请先 `doctor` 检查凭据，或 `login` 重新登录。"
                )
            die(
                "接口有响应但解析不到作品字段。抖音接口可能改版。\n"
                f"诊断截图已保存到 {DEBUG_DIR}；响应顶层键：{cap.samples[:1]}"
            )

        # 服务端过滤
        filtered = items
        # 时间窗本地兜底：UI 搜索路径会丢掉 URL 的 publish_time 参数
        if days_val not in ("0",):
            cutoff = int(time.time()) - int(days_val) * 86400
            filtered = [i for i in filtered if i["create_time"] == 0 or i["create_time"] >= cutoff]
        if args.min_likes:
            filtered = [i for i in filtered if i["digg_count"] >= args.min_likes]
        if args.max_fans:
            # 搜索结果接口多数情况下不返回 follower_count，全为 0 时该筛选会误杀一切
            if any(i["author"]["follower_count"] > 0 for i in filtered):
                filtered = [i for i in filtered if 0 < i["author"]["follower_count"] <= args.max_fans]
            else:
                log("[警告] 接口未返回粉丝数，--max-fans 已跳过（改用点赞/时长/文案判断低粉爆款）")

        # 本地重排：把 URL 参数未必生效的风险兜住，保证结果符合用户意图
        if args.sort == "likes":
            filtered.sort(key=lambda i: i["digg_count"], reverse=True)
        elif args.sort == "latest":
            filtered.sort(key=lambda i: i["create_time"], reverse=True)
        filtered = filtered[: args.limit]

        likes = [i["digg_count"] for i in filtered]
        payload = {
            "schema": "douyin-search/v1",
            "keyword": keyword,
            "captured_at": now_iso(),
            "route": route,
            "requested": {"sort": args.sort, "days": str(args.days), "limit": args.limit},
            "effective_request_params": req_params,
            "stats": {
                "count": len(filtered),
                "digg_median": int(statistics.median(likes)) if likes else 0,
                "digg_max": max(likes) if likes else 0,
            },
            "items": filtered,
        }

        out = Path(args.json) if args.json else DEFAULT_OUT / f"search_{slug(keyword)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        if args.csv:
            write_csv(filtered, Path(args.csv))

        # 自带内核才回写凭据；CDP 模式下登录态本来就在 Chrome profile 里
        if mode == "launch":
            persist_state(ctx)
        teardown(browser, ctx, mode, page)

    log(f"[完成] {len(filtered)} 条 → {out}")
    if req_params and "sort_type" in req_params and req_params.get("sort_type") != sort_val:
        log(f"[警告] 页面实际使用的 sort_type={req_params.get('sort_type')}，与请求的 {sort_val} 不一致，已按本地排序兜底。")
    for i in filtered[:5]:
        log(f"  · {i['digg_count']:>8} 赞 | {i['author']['follower_count']:>8} 粉 | {i['desc'][:38]}")
    return 0


def cmd_hot(args) -> int:
    ensure_playwright()
    from playwright.sync_api import sync_playwright

    state = _load_or_warn_state()
    log("[热榜] 打开抖音热榜页并捕获榜单数据……")

    with sync_playwright() as pw:
        browser, ctx, mode = attach_browser(pw, headed=not args.headless, state=state)
        page = ctx.new_page()
        if not args.headless:
            try:
                page.bring_to_front()
            except Exception:
                pass

        boards: dict = {}

        def handler(response):
            if "/aweme/v1/web/hot/search/list" not in response.url:
                return
            try:
                body = response.json()
            except Exception:
                return
            words = (body.get("data") or {}).get("word_list") or []
            for w in words:
                words_raw = w.get("word") or ""
                if not words_raw:
                    continue
                boards[words_raw] = {
                    "word": words_raw,
                    "hot_value": w.get("hot_value") or 0,
                    "sentence_id": w.get("sentence_id") or "",
                    "position": w.get("position") or 0,
                }

        page.on("response", handler)
        page.goto(HOT_URL, wait_until="domcontentloaded", timeout=90_000)
        page.wait_for_timeout(4000)

        if not boards:
            save_debug(page, "hot_fail")
            kind, hint = detect_blocker(page)
            teardown(browser, ctx, mode, page)
            if kind == "captcha":
                die(
                    f"{hint}。这是抖音风控，不是工具故障。去 --headless 用有头模式重跑并人工过验证，或先 `login`。\n"
                    f"诊断截图见 {DEBUG_DIR}。"
                )
            die(f"未捕获热榜数据。诊断截图见 {DEBUG_DIR}。可先 `login` 或改用 `search` 按题材取数。")

        items = sorted(boards.values(), key=lambda x: x["position"] or 999)
        payload = {
            "schema": "douyin-hot/v1",
            "captured_at": now_iso(),
            "count": len(items),
            "items": items,
        }
        out = Path(args.json) if args.json else DEFAULT_OUT / f"hot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if mode == "launch":
            persist_state(ctx)
        teardown(browser, ctx, mode, page)

    log(f"[完成] {len(items)} 条热榜 → {out}")
    for i in items[:8]:
        log(f"  {i['position']:>2}. {i['word']}（热度 {i['hot_value']}）")
    return 0


def cmd_fetch(args) -> int:
    ensure_playwright()
    from playwright.sync_api import sync_playwright

    src = Path(args.json)
    if not src.exists():
        die(f"结果文件不存在：{src}（先跑 search）")
    data = json.loads(src.read_text(encoding="utf-8"))
    items = data.get("items") or []
    if args.ids:
        want = {s.strip() for s in args.ids.split(",") if s.strip()}
        items = [i for i in items if i["aweme_id"] in want]
    items = [i for i in items if i.get("video_url")][: args.limit]

    if not items:
        die("没有可下载的条目（结果里缺 video_url，或 --ids 未匹配）。")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    state = _load_or_warn_state()

    saved = []
    with sync_playwright() as pw:
        browser, ctx = browser_ctx(pw, headed=False, state=state)
        for idx, it in enumerate(items, 1):
            name = f"{idx:02d}_{it['aweme_id']}_{slug(it['desc'][:24]) or 'video'}.mp4"
            dest = out_dir / name
            if dest.exists() and dest.stat().st_size > 0:
                log(f"[跳过] 已存在 {name}")
                saved.append({"aweme_id": it["aweme_id"], "path": str(dest), "skipped": True})
                continue
            try:
                resp = ctx.request.get(it["video_url"], timeout=120_000)
                if not resp.ok:
                    log(f"[失败] {name} HTTP {resp.status}")
                    continue
                dest.write_bytes(resp.body())
                saved.append({"aweme_id": it["aweme_id"], "path": str(dest), "bytes": dest.stat().st_size})
                log(f"[完成] {name}  {dest.stat().st_size // 1024} KB")
            except Exception as exc:
                log(f"[失败] {name} {type(exc).__name__}: {exc}")
        ctx.close()
        browser.close()

    manifest = out_dir / "_manifest.json"
    manifest.write_text(
        json.dumps({"captured_at": now_iso(), "source": str(src), "files": saved}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log(f"[完成] 落盘 {len(saved)} 个 → {out_dir}（清单 {manifest.name}）")
    return 0 if saved else 1


def cmd_status(_args) -> int:
    print(json.dumps(
        {
            "skill_root": str(SKILL_ROOT),
            "repo": REPO_URL,
            "credentials": creds.describe(),
            "output_dir": str(DEFAULT_OUT),
            "python": sys.version.split()[0],
            "checked_at": now_iso(),
        },
        ensure_ascii=False,
        indent=2,
    ))
    return 0


# ------------------------------------------------------------------- 辅助


def slug(text: str) -> str:
    keep = [c for c in text if c.isalnum() or c in "-_"]
    s = "".join(keep)[:40]
    return s or ""


def write_csv(items: list, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = ["aweme_id", "desc", "digg_count", "comment_count", "share_count", "collect_count", "hotness",
            "duration_ms", "create_time", "eng_ratio", "fans", "nickname", "music_title", "share_url", "video_url"]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for i in items:
            w.writerow([
                i["aweme_id"], i["desc"], i["digg_count"], i["comment_count"], i["share_count"],
                i["collect_count"], i["hotness"], i["duration_ms"], i["create_time"],
                i["engagement_ratio"], i["author"]["follower_count"], i["author"]["nickname"],
                i["music_title"], i["share_url"], i["video_url"],
            ])
    log(f"[完成] CSV → {path}")


# ------------------------------------------------------------------- 入口


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="dy_cli",
        description="抖音爆款素材 CLI：搜索 / 热榜 / 登录 / 下载（数据经浏览器导航+响应拦截取得，不自行实现签名）",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("doctor", help="检查环境与凭据状态")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("login", help="扫码登录并加密保存凭据")
    sp.add_argument("--timeout", type=int, default=300, help="扫码等待秒数，默认 300")
    sp.add_argument("--from-file", help="导入已有的 storage_state.json / Cookie 导出文件")
    sp.set_defaults(func=cmd_login)

    sp = sub.add_parser("logout", help="删除本地凭据")
    sp.set_defaults(func=cmd_logout)

    sp = sub.add_parser("search", help="按关键词搜索视频")
    sp.add_argument("-k", "--keyword", required=True, help="带货题材关键词，如“防晒衣”")
    sp.add_argument("-n", "--limit", type=int, default=20, help="目标条数，默认 20")
    sp.add_argument("--sort", choices=["likes", "latest", "general"], default="likes", help="排序，默认 likes")
    sp.add_argument("--days", default="7", choices=list(DAYS_MAP), help="时间窗：all/1/7/182，默认 7")
    sp.add_argument("--duration", default="", help="时长筛选（抖音原值，一般留空）")
    sp.add_argument("--min-likes", type=int, default=0, help="最低点赞数过滤")
    sp.add_argument("--max-fans", type=int, default=0, help="最高粉丝数过滤（找低粉爆款）")
    sp.add_argument("--json", help="结果 JSON 输出路径")
    sp.add_argument("--csv", help="额外导出 CSV 路径")
    sp.add_argument("--headless", action="store_true", help="无头模式（更易触发风控，默认有头）")
    sp.add_argument(
        "--captcha-wait",
        type=int,
        default=0,
        metavar="SEC",
        help="有头模式下，检测到人机验证时等待人类手动完成的秒数（0=不等待，直接报错）",
    )
    sp.set_defaults(func=cmd_search)

    sp = sub.add_parser("hot", help="抓取抖音热榜")
    sp.add_argument("--json", help="结果 JSON 输出路径")
    sp.add_argument("--headless", action="store_true")
    sp.set_defaults(func=cmd_hot)

    sp = sub.add_parser("fetch", help="按搜索结果下载视频")
    sp.add_argument("--json", required=True, help="search 产出的结果 JSON")
    sp.add_argument("--ids", help="只下指定 aweme_id，逗号分隔")
    sp.add_argument("-n", "--limit", type=int, default=20)
    sp.add_argument("--out", default=str(SKILL_ROOT / "out" / "inbox"), help="下载目录")
    sp.set_defaults(func=cmd_fetch)

    sp = sub.add_parser("status", help="输出机器可读状态")
    sp.set_defaults(func=cmd_status)

    return p


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
