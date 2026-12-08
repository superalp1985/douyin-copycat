"""凭据本地加解密。

Windows 用 DPAPI（CryptProtectData）加密，密文与当前 Windows 用户绑定：
同一台机器的其他用户、拷贝到别处都无法解密，也不需要额外密码。

非 Windows 或 DPAPI 不可用时回退为 XOR+base64 混淆，并在文件头标记 WEAK，
调用方必须向用户明示"这不是加密，只是避免明文可读"。

任何函数都不返回、不打印、不记录凭据明文。只对外提供 load/store/exists/clear。
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import os
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
CRED_DIR = Path(os.environ.get("DY_STUDIO_CRED_DIR") or (SKILL_ROOT / ".credentials"))
STATE_FILE = CRED_DIR / "douyin_state.bin"

DPAPI_MAGIC = b"DPAPIv1\n"
WEAK_MAGIC = b"WEAKv1\n"


class CredentialError(RuntimeError):
    """凭据不可用。消息中不得包含凭据内容。"""


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(protect: bool, data: bytes) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    buf_in = ctypes.create_string_buffer(data, len(data))
    blob_in = _Blob(len(data), ctypes.cast(buf_in, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()

    flags = 0x1  # CRYPTPROTECT_UI_FORBIDDEN
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(blob_in), None, None, None, None, flags, ctypes.byref(blob_out))
    if not ok:
        raise CredentialError(f"DPAPI 调用失败，错误码 {ctypes.get_last_error()}")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _weak_key() -> bytes:
    seed = f"{os.environ.get('USERNAME', '')}|{os.environ.get('COMPUTERNAME', '')}|douyin-copycat"
    return hashlib.sha256(seed.encode("utf-8")).digest()


def _weak_xor(data: bytes) -> bytes:
    key = _weak_key()
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


def _dpapi_available() -> bool:
    return sys.platform == "win32"


def store_state(state: dict) -> Path:
    """把 Playwright storage_state 落盘。返回文件路径，不返回内容。"""
    CRED_DIR.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if _dpapi_available():
        payload = DPAPI_MAGIC + _dpapi(True, raw)
    else:
        payload = WEAK_MAGIC + base64.b64encode(_weak_xor(raw))
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_bytes(payload)
    _harden(tmp)
    tmp.replace(STATE_FILE)
    _harden(STATE_FILE)
    return STATE_FILE


def load_state() -> dict:
    """读取并解密 storage_state。失败抛 CredentialError，不泄漏内容。"""
    if not STATE_FILE.exists():
        raise CredentialError(f"未找到凭据文件：{STATE_FILE}（先运行 dy_cli.py login）")
    payload = STATE_FILE.read_bytes()
    try:
        if payload.startswith(DPAPI_MAGIC):
            raw = _dpapi(False, payload[len(DPAPI_MAGIC):])
            mode = "DPAPI"
        elif payload.startswith(WEAK_MAGIC):
            raw = _weak_xor(base64.b64decode(payload[len(WEAK_MAGIC):]))
            mode = "WEAK"
        else:
            raise CredentialError("凭据文件格式无法识别，请重新运行 login")
        state = json.loads(raw.decode("utf-8"))
    except CredentialError:
        raise
    except Exception as exc:  # 解密失败通常是被拷到别的机器/别的用户下
        raise CredentialError(
            f"凭据解密失败（{type(exc).__name__}）。DPAPI 密文只能由生成它的 Windows 用户在本机解密，请重新 login。"
        ) from None
    if mode == "WEAK":
        print("[warn] 当前非 Windows 或 DPAPI 不可用，凭据为混淆存储，不构成加密。", file=sys.stderr)
    if not state.get("cookies"):
        raise CredentialError("凭据文件中没有 cookies，请重新 login")
    return state


def exists() -> bool:
    return STATE_FILE.exists()


def describe() -> str:
    """返回可安全展示的凭据状态描述，不含任何凭据内容。"""
    if not exists():
        return "未配置"
    payload_head = STATE_FILE.read_bytes()[:8]
    kind = "DPAPI 加密" if payload_head.startswith(DPAPI_MAGIC) else "弱混淆"
    size = STATE_FILE.stat().st_size
    return f"已配置（{kind}，{size} 字节，{STATE_FILE}）"


def clear() -> bool:
    if STATE_FILE.exists():
        STATE_FILE.unlink()
        return True
    return False


def _harden(path: Path) -> None:
    """尽量收紧文件权限：仅当前用户可读写。"""
    if sys.platform != "win32":
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return
    try:
        import subprocess

        user = os.environ.get("USERNAME", "")
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
            check=False,
            capture_output=True,
            timeout=15,
        )
    except Exception:
        pass


if __name__ == "__main__":
    print(describe())
