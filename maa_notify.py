#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MAA 运行状态监控。

默认只读 MAA 的日志/任务配置/进程状态；只有显式开启自动启停、
自动重启或手动执行 restart-maa 时才会操作 MAA。判定完成后通过
飞书自定义机器人 Webhook 推送卡片。

兼容 Python 3.9+，只使用标准库。
"""

from __future__ import annotations

import argparse
import base64
import copy
import ctypes
import ctypes.util
import gzip
import hashlib
import hmac
import json
import logging
import logging.handlers
import os
import plistlib
import random
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

APP_NAME = "MaaNotify"
PROJECT_NAMES = {"maa": "MAA", "maaend": "终末地"}
APP_SUPPORT = Path.home() / "Library" / "Application Support" / APP_NAME
LOG_DIR = Path.home() / "Library" / "Logs" / APP_NAME
STATE_PATH = APP_SUPPORT / "state.json"
HISTORY_PATH = APP_SUPPORT / "runs.jsonl"
LOG_PATH = LOG_DIR / "maa-notify.log"
DEFAULT_CONFIG_PATH = Path(__file__).resolve().with_name("config.json")

MAA_BUNDLE_ID = "com.hguandl.MeoAsstMac"
MAA_CONTAINER = Path.home() / "Library" / "Containers" / MAA_BUNDLE_ID / "Data"
MAA_DEBUG = MAA_CONTAINER / "Library" / "Application Support" / "debug"
MAA_GUI_LOG = MAA_DEBUG / "gui.log"
MAA_ASST_LOG = MAA_DEBUG / "asst.log"
MAA_ASST_BAK = MAA_DEBUG / "asst.bak.log"
MAA_INTERFACE_DIR = MAA_DEBUG / "interface"
MAA_DAILY_PLIST = (
    MAA_CONTAINER / "Library" / "Application Support" / "DailyTasks" / "Default.plist"
)
MAA_APP_PATH = Path("/Applications/MAA.app")
MAAEND_APP_PATH = Path("/Applications/MaaEnd.app")
MXU_DATA_DIR = Path.home() / "Library" / "Application Support" / "MXU"
MAAEND_PLAYCOVER_GAME = (
    Path.home()
    / "Library/Containers/io.playcover.PlayCover/Applications/com.hypergryph.endfield.app"
)
MAA_NOTIFY_APP = Path.home() / "Applications" / "MaaNotify.app"
PLAYCOVER_LAUNCHER = MAA_NOTIFY_APP / "Contents/MacOS/PlayCoverLauncher"
MAAEND_UPDATE_CACHE = MXU_DATA_DIR / "cache"
MAAEND_UPDATE_DMG_RE = re.compile(
    r"^MaaEnd-macos-(?:aarch64|arm64|universal)-v?(\d+(?:\.\d+)*)\.dmg$"
)

# ---------------------------------------------------------------------------
# FIXME(maaend-upstream): 临时兜底，上游修复后整段删除
#
# 实测 MaaEnd 的 CloseGamePlayCover 任务只做界面操作，不会真正结束 PlayCover
# 里的游戏进程；日志显示“关闭游戏”完成时游戏仍在运行。
# 这里在上游任务“成功”后二次确认进程，如果还活着就强制结束。
#
# 删除步骤（上游 PR 合并后）：
#   1. 把 MAAEND_UPSTREAM_CLOSE_GAME_BROKEN 改为 False；
#   2. 删除 MaaEndWatcher._maybe_close_game / _game_pids / _terminate_game
#      以及 _finalize 中的调用；
#   3. 删除 config 的 maaend.close_game_fallback / game_process_pattern；
#   4. 删除 docs/maaend-upstream-workarounds.md 与 README 里的临时说明。
# ---------------------------------------------------------------------------
MAAEND_UPSTREAM_CLOSE_GAME_BROKEN = True

TASK_LABEL_BY_KEY: Dict[str, str] = {
    "startup": "开始唤醒",
    "recruit": "自动公招",
    "infrast": "基建换班",
    "fight": "刷理智",
    "mall": "收取信用及购物",
    "award": "领取奖励",
    "switchTheme": "更换主题",
    "closedown": "关闭游戏",
    "copilot": "自动抄作业",
    "roguelike": "集成战略",
    "reclamation": "生息演算",
    "custom": "自定义",
}

# gui.log 里可能出现中文名，也可能出现 MaaCore 的英文 taskchain 名。
TASK_KEY_BY_ALIAS: Dict[str, str] = {
    "StartUp": "startup",
    "开始唤醒": "startup",
    "Recruit": "recruit",
    "自动公招": "recruit",
    "Infrast": "infrast",
    "基建换班": "infrast",
    "Fight": "fight",
    "刷理智": "fight",
    "Mall": "mall",
    "收取信用及购物": "mall",
    "领取信用及购物": "mall",
    "Award": "award",
    "领取奖励": "award",
    "SwitchTheme": "switchTheme",
    "更换主题": "switchTheme",
    "CloseDown": "closedown",
    "关闭游戏": "closedown",
    "Copilot": "copilot",
    "自动抄作业": "copilot",
    "Roguelike": "roguelike",
    "集成战略": "roguelike",
    "Reclamation": "reclamation",
    "生息演算": "reclamation",
    "Custom": "custom",
    "自定义": "custom",
}

STATUS_META: Dict[str, Tuple[str, str, str]] = {
    "success": ("✅", "运行成功", "green"),
    "partial": ("⚠️", "部分任务未完成", "orange"),
    "failed": ("❌", "运行失败", "red"),
    "cancelled": ("🛑", "已取消", "grey"),
    "timeout": ("⏳", "运行超时", "red"),
    "missed": ("❓", "未检测到运行", "grey"),
}

REASON_PATTERNS: List[Tuple[str, str]] = [
    ("StageResource", "关卡识别失败"),
    ("UnsupportedLevel", "关卡不支持"),
    ("connectFailed", "连接模拟器失败"),
    ("appendTaskFailed", "任务添加失败"),
    ("截图失败", "截图失败"),
    ("识别错误", "图像识别错误"),
    ("战斗出错", "战斗出错"),
    ("掉落识别错误", "掉落识别错误"),
    ("TLS", "网络/TLS 错误"),
    ("Timeout", "连接超时"),
]

STAGE_CLOSED_REASON = "关卡今日未开放"
STAGE_CLOSED_HINT = (
    "可在 MAA「理智作战 → 高级设置」里启用「备选关卡」，"
    "或按开放日设置「周计划」。"
)
UNKNOWN_REASON = "未识别到具体原因（详见日志）"
NO_BATTLE_REASON = "未实际作战"

DEFAULT_CONFIG: Dict[str, Any] = {
    "projects": ["maa"],
    "feishu": {
        # 兼容旧配置；新配置请使用 notify。
        "webhook": "",
        "secret": "",
        "keyword": "MAA",
        "notify_on_success": True,
        "notify_on_partial": True,
        "notify_on_missed": True,
        "notify_on_update": True,
    },
    "notify": {
        "provider": "feishu",
        "webhook": "",
        "secret": "",
        "keyword": "MAA",
        "headers": {},
        "body_template": "",
        "notify_on_success": True,
        "notify_on_partial": True,
        "notify_on_missed": True,
        "notify_on_update": True,
    },
    "maa": {
        "app_path": str(MAA_APP_PATH),
        "gui_log": str(MAA_GUI_LOG),
        "asst_log": str(MAA_ASST_LOG),
        "asst_bak_log": str(MAA_ASST_BAK),
        "interface_dir": str(MAA_INTERFACE_DIR),
        "daily_tasks_plist": str(MAA_DAILY_PLIST),
        "schedule_domain": MAA_BUNDLE_ID,
        "schedule_key": "MAAScheduledDailyTaskTimer",
        "schedule_plist": "",
        "schedule_times": [],
        "fallback_times": ["07:02", "19:01"],
        "random_launch": False,
    },
    "maaend": {
        "app_path": str(MAAEND_APP_PATH),
        "mxu_data_dir": str(MXU_DATA_DIR),
        "config_file": "",
        "interface_file": "",
        "locale": "zh_cn",
        "instance": "",
        "log_dir": "",
        "start_mode": "launch",
        "direct_trigger_delay_seconds": 65,
        "prelaunch_game": True,
        "game_prelaunch_seconds": 300,
        "playcover_port": 1718,
        "playcover_launcher": str(PLAYCOVER_LAUNCHER),
        "game_bundle_id": "com.hypergryph.endfield",
        "close_game_fallback": True,
        "game_process_pattern": str(MAAEND_PLAYCOVER_GAME),
        "schedule_times": [],
        "fallback_times": [],
        "random_launch": False,
        "include_closedown": True,
        "auto_install_update": False,
        "update_relaunch": True,
        "update_cache_dir": str(MAAEND_UPDATE_CACHE),
        "update_check_seconds": 600,
    },
    "policy": {
        "grace_minutes": 30,
        "idle_timeout_minutes": 15,
        "hard_timeout_minutes": 180,
        "poll_seconds": 2,
        "notify_manual_runs": False,
        "optional_tasks": [],
        "include_closedown": False,
        "auto_start_maa": False,
        "auto_quit_maa": False,
        "auto_restart_maa_on_update": False,
        "auto_restart_delay_seconds": 120,
        "auto_start_lead_minutes": 5,
        "auto_quit_delay_seconds": 60,
        "wake_screen": True,
        "wake_lead_seconds": 60,
        "wake_prestart_seconds": 10,
        "keep_awake": True,
        "keep_awake_max_minutes": 240,
    },
    "runtime": {"dry_run": False},
}

GUI_RE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?:\s+[+-]\d{4})?\]\[([^\]]+)\](.*)$"
)
ASST_ERR_RE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\.\d{3}\]\[ERR\]\[[^\]]+\]\[[^\]]+\]\s*(.*)$"
)
SCREENSHOT_RE = re.compile(
    r"^(\d{4})\.(\d{2})\.(\d{2})-(\d{2})\.(\d{2})\.(\d{2})\.\d{3}_raw\.png$"
)

RESOURCE_UPDATE_RE = re.compile(r"发现新资源版本\s*[:：]\s*(?P<version>.+?)\s*$")
MAA_VERSION_RE = re.compile(r"\bVersion\s+(?P<version>v?\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.]+)?)\b")
APP_VERSION_RE = re.compile(r"v?\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.]+)?")
APP_UPDATE_HINTS = (
    "发现 MAA 新版本",
    "发现MAA新版本",
    "发现新版本",
    "MAA 有新版本",
    "MAA有新版本",
    "MAA 新版本",
    "MAA新版本",
    "MAA 已更新",
    "MAA已更新",
    "新版本 MAA",
    "新版本MAA",
    "MAA update available",
    "A new version of MAA",
)
APP_UPDATE_SKIP = (
    "资源",
    "PlayCover",
    "关卡",
    "模板",
    "干员",
    "皮肤",
    "活动",
    "数据",
    "素材",
)

log = logging.getLogger("maa-notify")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def expand_path(value: Any) -> Path:
    return Path(os.path.expanduser(str(value)))


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: Path) -> Dict[str, Any]:
    path = expand_path(path)
    if not path.exists():
        raise FileNotFoundError(
            "找不到配置文件 %s。请复制 config.example.json 为 config.json 并填写飞书 Webhook。" % path
        )
    raw = json.loads(path.read_text(encoding="utf-8"))
    # 旧配置迁移：feishu -> notify，保留旧用户的开关和密钥。
    if isinstance(raw, dict) and "notify" not in raw and isinstance(raw.get("feishu"), dict):
        legacy = raw["feishu"]
        raw["notify"] = {
            "provider": "feishu",
            "webhook": legacy.get("webhook", ""),
            "secret": legacy.get("secret", ""),
            "keyword": legacy.get("keyword", "MAA"),
            "notify_on_success": legacy.get("notify_on_success", True),
            "notify_on_partial": legacy.get("notify_on_partial", True),
            "notify_on_missed": legacy.get("notify_on_missed", True),
            "notify_on_update": legacy.get("notify_on_update", True),
        }
    return deep_merge(DEFAULT_CONFIG, raw)


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False),
        encoding="utf-8",
    )
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.strftime("%Y-%m-%dT%H:%M:%S") if dt else None


def parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def fmt_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "%ds" % seconds
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return "%dm%02ds" % (minutes, sec)
    hours, minutes = divmod(minutes, 60)
    return "%dh%02dm" % (hours, minutes)


def fmt_clock(dt: Optional[datetime]) -> str:
    return dt.strftime("%H:%M:%S") if dt else "--:--:--"


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    handlers: List[logging.Handler] = []
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            str(LOG_PATH), maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        handlers.append(fh)
    except OSError:
        pass
    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    handlers.append(sh)
    root = logging.getLogger()
    root.handlers[:] = handlers
    root.setLevel(level)


# ---------------------------------------------------------------------------
# 屏幕唤醒 / 防睡眠
# ---------------------------------------------------------------------------

CAFFEINATE_BIN = "/usr/bin/caffeinate"
CF_STRING_ENCODING_UTF8 = 0x08000100

_CG_LIB: Any = None
_CF_LIB: Any = None


def _load_framework(name: str) -> Any:
    path = ctypes.util.find_library(name)
    if not path:
        path = "/System/Library/Frameworks/%s.framework/%s" % (name, name)
    return ctypes.CDLL(path)


def _coregraphics() -> Any:
    global _CG_LIB
    if _CG_LIB is None:
        try:
            _CG_LIB = _load_framework("CoreGraphics")
        except Exception as exc:  # noqa: BLE001
            log.debug("加载 CoreGraphics 失败：%s", exc)
            _CG_LIB = False
    return _CG_LIB or None


def _corefoundation() -> Any:
    global _CF_LIB
    if _CF_LIB is None:
        try:
            _CF_LIB = _load_framework("CoreFoundation")
        except Exception as exc:  # noqa: BLE001
            log.debug("加载 CoreFoundation 失败：%s", exc)
            _CF_LIB = False
    return _CF_LIB or None


def display_asleep() -> Optional[bool]:
    """显示器是否处于睡眠。返回 None 表示当前环境无法判断。"""
    cg = _coregraphics()
    if cg is None:
        return None
    try:
        cg.CGMainDisplayID.restype = ctypes.c_uint32
        cg.CGDisplayIsAsleep.argtypes = [ctypes.c_uint32]
        cg.CGDisplayIsAsleep.restype = ctypes.c_bool
        return bool(cg.CGDisplayIsAsleep(cg.CGMainDisplayID()))
    except Exception as exc:  # noqa: BLE001
        log.debug("读取显示器状态失败：%s", exc)
        return None


def screen_locked() -> Optional[bool]:
    """当前会话是否锁屏。返回 None 表示无法判断（例如非图形会话）。"""
    cg = _coregraphics()
    cf = _corefoundation()
    if cg is None or cf is None:
        return None
    try:
        cg.CGSessionCopyCurrentDictionary.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFBooleanGetValue.restype = ctypes.c_bool
        cf.CFBooleanGetValue.argtypes = [ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]

        session = cg.CGSessionCopyCurrentDictionary()
        if not session:
            return None
        key = cf.CFStringCreateWithCString(
            None, b"CGSSessionScreenIsLocked", CF_STRING_ENCODING_UTF8
        )
        if not key:
            cf.CFRelease(session)
            return None
        value = cf.CFDictionaryGetValue(session, key)
        locked = bool(cf.CFBooleanGetValue(value)) if value else False
        cf.CFRelease(key)
        cf.CFRelease(session)
        return locked
    except Exception as exc:  # noqa: BLE001
        log.debug("读取锁屏状态失败：%s", exc)
        return None


def screen_state() -> Dict[str, Any]:
    asleep = display_asleep()
    locked = screen_locked()
    return {
        "display_asleep": asleep,
        "locked": locked,
        "awake": (asleep is False) if asleep is not None else None,
    }


def screen_state_text(state: Dict[str, Any]) -> str:
    if state.get("locked"):
        return "已锁定"
    if state.get("display_asleep") is True:
        return "显示器睡眠"
    if state.get("display_asleep") is False:
        return "已唤醒"
    return "未知"


def wake_display(timeout: int = 3) -> bool:
    """通过 caffeinate 声明用户活动，把显示器从睡眠中唤醒。

    注意：锁屏时只能唤醒到锁屏界面，程序无法输入密码解锁。
    """
    if not Path(CAFFEINATE_BIN).exists():
        log.warning("找不到 %s，无法唤醒显示器", CAFFEINATE_BIN)
        return False
    try:
        subprocess.run(
            [CAFFEINATE_BIN, "-u", "-t", str(max(1, int(timeout)))],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=max(5, int(timeout) + 5),
            check=False,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("唤醒显示器失败：%s", exc)
        return False
    time.sleep(0.5)
    asleep = display_asleep()
    if asleep is None:
        return True
    return not asleep


# ---------------------------------------------------------------------------
# MaaEnd 应用更新（macOS）
#
# MXU 只负责把新版 DMG 下载到 ~/Library/Application Support/MXU/cache；
# macOS 上无法原地替换签名过的 .app，官方做法是让用户手动拖进 /Applications。
# 这里补上“挂载 DMG → 备份旧包 → ditto 覆盖 → 重新启动”这一步。
# ---------------------------------------------------------------------------


def version_key(value: str) -> Tuple[int, ...]:
    """把 "v3.4.0" / "3.4.0-beta" 变成可比较的数字元组。"""
    return tuple(int(part) for part in re.findall(r"\d+", str(value or "")))


def maaend_app_version(app_path: Path) -> str:
    info = Path(app_path) / "Contents" / "Info.plist"
    try:
        data = plistlib.loads(info.read_bytes())
    except Exception:  # noqa: BLE001
        return ""
    return str(data.get("CFBundleShortVersionString") or "").strip().lstrip("vV")


def maaend_cached_updates(cache_dir: Path) -> List[Dict[str, Any]]:
    """列出 MXU 缓存里已下载的 MaaEnd DMG（按版本从旧到新）。"""
    items: List[Dict[str, Any]] = []
    for path in Path(cache_dir).expanduser().glob("MaaEnd-macos-*.dmg"):
        match = MAAEND_UPDATE_DMG_RE.match(path.name)
        if not match:
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        items.append({"path": path, "version": match.group(1), "mtime": mtime})
    items.sort(key=lambda item: (version_key(item["version"]), item["mtime"]))
    return items


def find_pending_maaend_update(cfg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """返回缓存里比已安装版本新的 DMG（没有则 None）。"""
    section = cfg.get("maaend") or {}
    app = expand_path(section.get("app_path") or MAAEND_APP_PATH)
    cache = expand_path(section.get("update_cache_dir") or MAAEND_UPDATE_CACHE)
    installed = maaend_app_version(app)
    for item in reversed(maaend_cached_updates(cache)):
        if version_key(item["version"]) > version_key(installed):
            pending = dict(item)
            pending.update({"app": app, "installed": installed, "cache_dir": cache})
            return pending
    return None


def _run_silent(cmd: List[str], timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )


def maaend_running() -> bool:
    try:
        return _run_silent(["/usr/bin/pgrep", "-x", "MaaEnd"], 5).returncode == 0
    except Exception:  # noqa: BLE001
        return False


def quit_maaend(wait_seconds: int = 15) -> bool:
    """先礼后兵地退出 MaaEnd（不碰游戏进程）。"""
    if not maaend_running():
        return True
    try:
        _run_silent(
            ["/usr/bin/osascript", "-e", 'tell application "MaaEnd" to quit'], 20
        )
    except Exception:  # noqa: BLE001
        pass
    deadline = time.time() + max(1, int(wait_seconds))
    while time.time() < deadline:
        if not maaend_running():
            return True
        time.sleep(0.5)
    try:
        _run_silent(["/usr/bin/pkill", "-x", "MaaEnd"], 5)
    except Exception:  # noqa: BLE001
        pass
    time.sleep(1)
    return not maaend_running()


def install_maaend_update(
    pending: Dict[str, Any],
    relaunch: bool = True,
    dry_run: bool = False,
    quit_app: bool = True,
) -> Dict[str, Any]:
    """用已下载的 DMG 覆盖 /Applications/MaaEnd.app。失败自动回滚。"""
    dmg = Path(pending["path"])
    app = Path(pending["app"])
    result: Dict[str, Any] = {
        "installed": False,
        "version": str(pending.get("version") or ""),
        "installed_before": str(pending.get("installed") or ""),
        "dmg": str(dmg),
        "app": str(app),
        "relaunched": False,
        "error": "",
    }
    if dry_run:
        result["error"] = "dry-run"
        return result
    if not dmg.is_file():
        result["error"] = "找不到更新包：%s" % dmg
        return result

    mount = ""
    backup = app.with_name(app.name + ".bak")
    moved = False
    try:
        proc = _run_silent(
            ["/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", str(dmg)],
            180,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                "挂载失败：%s" % (proc.stderr.strip() or proc.stdout.strip())
            )
        mount = proc.stdout.rstrip().splitlines()[-1].split("\t")[-1].strip()
        src = Path(mount) / "MaaEnd.app"
        if not src.is_dir():
            raise RuntimeError("DMG 内没有 MaaEnd.app")
        if quit_app and not quit_maaend():
            raise RuntimeError("MaaEnd 未能退出")
        if app.exists():
            if backup.exists():
                shutil.rmtree(backup)
            shutil.move(str(app), str(backup))
            moved = True
        proc = _run_silent(["/usr/bin/ditto", str(src), str(app)], 600)
        if proc.returncode != 0:
            raise RuntimeError(
                "复制失败：%s" % (proc.stderr.strip() or proc.stdout.strip())
            )
        _run_silent(["/usr/bin/xattr", "-dr", "com.apple.quarantine", str(app)], 60)
        result["installed"] = True
        result["version"] = maaend_app_version(app)
        if relaunch:
            _run_silent(["/usr/bin/open", str(app)], 30)
            result["relaunched"] = True
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
        if moved and backup.exists():
            try:
                # ditto 可能只复制了一半；回滚前先清掉残留，避免留下坏包。
                if app.exists():
                    shutil.rmtree(app)
                shutil.move(str(backup), str(app))
                result["error"] += "（已回滚）"
            except Exception:  # noqa: BLE001
                result["error"] += "（回滚失败）"
    finally:
        if mount:
            try:
                _run_silent(["/usr/bin/hdiutil", "detach", mount, "-quiet"], 60)
            except Exception:  # noqa: BLE001
                pass
    return result


def wake_window_for(
    schedule: List[Tuple[int, int]],
    now: datetime,
    lead_seconds: int = 60,
    grace_minutes: int = 30,
) -> Optional[Tuple[datetime, str]]:
    """返回当前应保持唤醒的时间窗（结束时间, slot key）。"""
    best: Optional[Tuple[datetime, str]] = None
    for day_offset in (-1, 0, 1):
        base = now + timedelta(days=day_offset)
        for hour, minute in schedule:
            slot = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
            start = slot - timedelta(seconds=max(0, int(lead_seconds)))
            end = slot + timedelta(minutes=max(0, int(grace_minutes)))
            if start <= now <= end:
                item = (end, slot.strftime("%Y-%m-%dT%H:%M"))
                if best is None or item[0] > best[0]:
                    best = item
    return best


class KeepAwake:
    """常驻 caffeinate，防止显示器与系统空闲睡眠。

    用 ``-w <pid>`` 绑定当前进程：watcher 异常退出时 assertion 也会自动释放。
    """

    def __init__(self) -> None:
        self.proc: Optional[subprocess.Popen] = None
        self.started_at: Optional[datetime] = None

    @property
    def active(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self) -> bool:
        if self.active:
            return True
        if not Path(CAFFEINATE_BIN).exists():
            log.warning("找不到 %s，无法保持唤醒", CAFFEINATE_BIN)
            return False
        try:
            self.proc = subprocess.Popen(
                [CAFFEINATE_BIN, "-dims", "-w", str(os.getpid())],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            log.warning("启动 caffeinate 失败：%s", exc)
            self.proc = None
            return False
        self.started_at = datetime.now()
        log.info("已开启防睡眠（caffeinate pid=%s）", self.proc.pid)
        return True

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        self.started_at = None
        if proc is None:
            return
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
            except Exception:  # noqa: BLE001
                pass
        log.info("已释放防睡眠")


# ---------------------------------------------------------------------------
# MAA 任务清单
# ---------------------------------------------------------------------------


@dataclass
class ExpectedTask:
    key: str
    base_label: str
    display: str
    detail: str = ""
    optional: bool = False


def _plist_element_to_obj(elem: ET.Element) -> Any:
    tag = elem.tag
    children = list(elem)
    if tag == "dict":
        out: Dict[str, Any] = {}
        for i in range(0, len(children), 2):
            if i + 1 >= len(children):
                break
            key_elem, value_elem = children[i], children[i + 1]
            out[key_elem.text or ""] = _plist_element_to_obj(value_elem)
        return out
    if tag == "array":
        return [_plist_element_to_obj(child) for child in children]
    if tag == "true":
        return True
    if tag == "false":
        return False
    if tag == "integer":
        try:
            return int((elem.text or "0").strip())
        except ValueError:
            return 0
    if tag == "real":
        try:
            return float((elem.text or "0").strip())
        except ValueError:
            return 0.0
    if tag == "date":
        # 这个 plist 里有 0000-12-30 这种日期，plistlib 会溢出；按字符串处理即可。
        return elem.text or ""
    if tag == "data":
        return elem.text or ""
    return elem.text or ""


def _bplist_length(data: bytes, pos: int, low: int) -> Tuple[int, int]:
    if low != 0xF:
        return low, pos
    marker = data[pos]
    pos += 1
    if marker >> 4 != 0x1:
        raise ValueError("invalid binary plist length marker")
    size = 1 << (marker & 0xF)
    return int.from_bytes(data[pos : pos + size], "big"), pos + size


def parse_binary_plist(data: bytes) -> Any:
    """解析 binary plist，忽略异常日期（MAA 里有 0000-12-30）。

    不用 plutil 子进程：launchd 下给 Python 授权后，子进程不一定继承权限。
    """
    if not data.startswith(b"bplist00") or len(data) < 40:
        raise ValueError("not a binary plist")
    trailer = data[-32:]
    offset_size = trailer[6]
    ref_size = trailer[7]
    num_objects = int.from_bytes(trailer[8:16], "big")
    top_object = int.from_bytes(trailer[16:24], "big")
    table_offset = int.from_bytes(trailer[24:32], "big")
    if offset_size == 0 or ref_size == 0:
        raise ValueError("invalid binary plist trailer")
    offsets = [
        int.from_bytes(
            data[
                table_offset + index * offset_size : table_offset
                + (index + 1) * offset_size
            ],
            "big",
        )
        for index in range(num_objects)
    ]
    cache: Dict[int, Any] = {}

    def read_ref(ref_pos: int) -> int:
        return int.from_bytes(data[ref_pos : ref_pos + ref_size], "big")

    def parse_object(index: int) -> Any:
        if index in cache:
            return cache[index]
        pos = offsets[index]
        marker = data[pos]
        pos += 1
        obj_type = marker >> 4
        low = marker & 0xF

        if obj_type == 0x0:
            value = {0x00: None, 0x08: False, 0x09: True}.get(low)
        elif obj_type == 0x1:
            size = 1 << low
            value = int.from_bytes(data[pos : pos + size], "big", signed=False)
        elif obj_type == 0x2:
            size = 1 << low
            if size == 4:
                value = struct.unpack(">f", data[pos : pos + 4])[0]
            elif size == 8:
                value = struct.unpack(">d", data[pos : pos + 8])[0]
            else:
                raise ValueError("invalid real size")
        elif obj_type == 0x3:
            # 日期对本工具无意义；直接返回占位字符串，避免 datetime 溢出。
            value = "DATE"
        elif obj_type == 0x4:
            length, pos = _bplist_length(data, pos, low)
            value = data[pos : pos + length]
        elif obj_type == 0x5:
            length, pos = _bplist_length(data, pos, low)
            value = data[pos : pos + length].decode("ascii", errors="replace")
        elif obj_type == 0x6:
            length, pos = _bplist_length(data, pos, low)
            value = data[pos : pos + 2 * length].decode("utf-16-be", errors="replace")
        elif obj_type == 0x8:
            value = int.from_bytes(data[pos : pos + low + 1], "big")
        elif obj_type in (0xA, 0xC):
            length, pos = _bplist_length(data, pos, low)
            refs = [read_ref(pos + i * ref_size) for i in range(length)]
            value = [parse_object(ref) for ref in refs]
        elif obj_type == 0xD:
            length, pos = _bplist_length(data, pos, low)
            key_refs = [read_ref(pos + i * ref_size) for i in range(length)]
            value_start = pos + length * ref_size
            value_refs = [
                read_ref(value_start + i * ref_size) for i in range(length)
            ]
            value = {
                parse_object(key): parse_object(val)
                for key, val in zip(key_refs, value_refs)
            }
        else:
            raise ValueError("unsupported binary plist type 0x%x" % obj_type)

        cache[index] = value
        return value

    return parse_object(top_object)


def read_plist(path: Path) -> Any:
    """读取 plist，二进制格式用内置解析器（绕开异常日期和 plutil 权限）。"""
    path = expand_path(path)
    if not path.exists():
        return None
    try:
        data = path.read_bytes()
    except OSError as exc:
        log.warning("读取 plist 失败 %s: %s", path, exc)
        return None
    try:
        return plistlib.loads(data)
    except Exception:
        pass
    try:
        return parse_binary_plist(data)
    except Exception as exc:  # noqa: BLE001
        log.warning("解析 plist 失败 %s: %s", path, exc)
        return None


def _task_detail(key: str, value: Any) -> str:
    if not isinstance(value, dict):
        return ""
    row = value.get("_0")
    if not isinstance(row, dict):
        for candidate in value.values():
            if isinstance(candidate, dict):
                row = candidate
                break
    if not isinstance(row, dict):
        return ""
    if key == "fight":
        stage = row.get("stage")
        return str(stage) if stage else ""
    if key == "switchTheme":
        themes = row.get("themes") or []
        if isinstance(themes, list) and themes:
            return "、".join(str(x) for x in themes[:2])
    return ""


def check_maa_access(cfg: Dict[str, Any]) -> Tuple[bool, str, str]:
    """检查能否读取 MAA 容器。launchd 下通常需要给 Python 授予完全磁盘访问权限。"""
    candidates = [
        expand_path(cfg["maa"]["gui_log"]),
        expand_path(cfg["maa"]["asst_log"]),
        expand_path(cfg["maa"]["daily_tasks_plist"]),
    ]
    for path in candidates:
        try:
            with path.open("rb") as fh:
                fh.read(1)
        except FileNotFoundError:
            continue
        except PermissionError as exc:
            return False, str(path), str(exc)
        except OSError as exc:
            return False, str(path), str(exc)
    return True, "", ""


def python_app_path() -> str:
    exe = str(Path(sys.executable).resolve())
    marker = "/Python.app/"
    if marker in exe:
        return exe.split(marker, 1)[0] + "/Python.app"
    for base in (sys.prefix, getattr(sys, "base_prefix", "")):
        if not base:
            continue
        candidate = Path(base) / "Resources" / "Python.app"
        if candidate.exists():
            return str(candidate)
    return sys.executable


def access_help_text() -> str:
    exe = sys.executable
    app = python_app_path()
    return (
        "launchd 无法读取 MAA 的 sandbox 容器（Operation not permitted）。\n"
        "请给 Python 授予一次“完全磁盘访问权限”：\n"
        "  1. 打开：系统设置 → 隐私与安全性 → 完全磁盘访问权限\n"
        "  2. 点 +，按 Cmd+Shift+G，选择 Python.app：\n"
        "     %s\n"
        "     （或选择 Python 可执行文件：%s）\n"
        "  3. 打开开关，然后执行：\n"
        "     launchctl kickstart -k gui/$(id -u)/com.jarvan.maa-notify\n"
        "  4. 用 doctor 验证：python3 maa_notify.py --config config.json doctor\n"
        % (app, exe)
    )


def load_expected_tasks(cfg: Dict[str, Any]) -> List[ExpectedTask]:
    obj = read_plist(expand_path(cfg["maa"]["daily_tasks_plist"]))
    if not isinstance(obj, list):
        log.warning("未能读取 MAA 每日任务清单，将只根据日志中的任务名判定")
        return []
    out: List[ExpectedTask] = []
    for item in obj:
        if not isinstance(item, dict) or not item.get("enabled"):
            continue
        task = item.get("task")
        if not isinstance(task, dict):
            continue
        for raw_key, value in task.items():
            key = raw_key if raw_key in TASK_LABEL_BY_KEY else str(raw_key)
            if key == "closedown" and not cfg["policy"].get("include_closedown", False):
                # 当前 GUI 版本不打印 CloseDown 的任务日志，默认不纳入完成率。
                continue
            base = TASK_LABEL_BY_KEY.get(key, str(raw_key))
            detail = _task_detail(key, value)
            display = base + ("（%s）" % detail if detail else "")
            out.append(
                ExpectedTask(key=key, base_label=base, display=display, detail=detail)
            )
    return out


def normalize_label(label: str) -> Tuple[str, str]:
    """返回 (base_key, base_label)。未知任务名保留原文。"""
    label = (label or "").strip()
    key = TASK_KEY_BY_ALIAS.get(label)
    if key:
        return key, TASK_LABEL_BY_KEY.get(key, label)
    return label, label


def _schedule_items_to_slots(items: Any) -> List[Tuple[int, int]]:
    slots: List[Tuple[int, int]] = []
    if not isinstance(items, list):
        return slots
    for item in items:
        if not isinstance(item, dict) or not item.get("isEnabled", True):
            continue
        try:
            slots.append((int(item["hour"]), int(item["minute"])))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(set(slots))


def parse_schedule_times(values: Any) -> List[Tuple[int, int]]:
    slots: List[Tuple[int, int]] = []
    if not isinstance(values, list):
        return slots
    for value in values:
        try:
            hour, minute = str(value).strip().split(":", 1)
            hour_i, minute_i = int(hour), int(minute)
            if 0 <= hour_i <= 23 and 0 <= minute_i <= 59:
                slots.append((hour_i, minute_i))
        except (ValueError, TypeError):
            continue
    return sorted(set(slots))


def read_schedule(cfg: Dict[str, Any]) -> List[Tuple[int, int]]:
    domain = cfg["maa"]["schedule_domain"]
    key = cfg["maa"]["schedule_key"]

    # 优先使用软件自己的定时数组；为空时再读 MAA。
    slots = parse_schedule_times(cfg["maa"].get("schedule_times") or [])
    if slots:
        return slots

    # 菜单栏 App 会把 MAA 的 Preferences plist 镜像到 feed，优先从那里读，
    # 避免 Python 子进程去碰受 TCC 保护的 MAA 容器。
    schedule_plist = str(cfg["maa"].get("schedule_plist") or "").strip()
    if schedule_plist:
        obj = read_plist(expand_path(schedule_plist))
        if isinstance(obj, dict):
            value = obj.get(key)
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except ValueError:
                    value = None
            slots = _schedule_items_to_slots(value)
            if slots:
                return slots

    try:
        proc = subprocess.run(
            ["/usr/bin/defaults", "read", domain, key],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            items = json.loads(proc.stdout)
            slots = _schedule_items_to_slots(items)
            if slots:
                return slots
    except Exception as exc:  # noqa: BLE001
        log.warning("读取 MAA 定时失败，使用 fallback_times：%s", exc)

    slots = []
    for item in cfg["maa"].get("fallback_times", []):
        try:
            hour, minute = str(item).split(":", 1)
            slots.append((int(hour), int(minute)))
        except ValueError:
            continue
    return sorted(set(slots))


RANDOM_LAUNCH_WINDOW_MINUTES = 30


def random_launch_enabled(cfg: Dict[str, Any], project: str) -> bool:
    """随机拉起开关。MaaEnd 的 monitor 模式不拉起应用，视为关闭。"""
    if project == "maaend":
        section = cfg.get("maaend") or {}
        mode = str(section.get("start_mode") or "launch")
        return bool(section.get("random_launch", False)) and mode in ("launch", "direct")
    return bool((cfg.get("maa") or {}).get("random_launch", False))


def random_launch_offset(day: str, project: str, hour: int, minute: int) -> int:
    """以日期+项目+时间点做种子：同一天同一时间点偏移稳定，重启不重掷。"""
    seed = "%s|%s|%02d:%02d" % (day, project, hour, minute)
    return random.Random(seed).randint(
        -RANDOM_LAUNCH_WINDOW_MINUTES, RANDOM_LAUNCH_WINDOW_MINUTES
    )


def apply_random_launch(
    base: List[Tuple[int, int]], day: str, project: str, enabled: bool
) -> List[Tuple[int, int]]:
    """对每个定时点独立施加 ±30 分钟偏移；跨午夜钳制到当天，排序去重。"""
    if not enabled or not base:
        return sorted(set(base))
    slots: List[Tuple[int, int]] = []
    for hour, minute in base:
        total = hour * 60 + minute + random_launch_offset(day, project, hour, minute)
        total = max(0, min(23 * 60 + 59, total))
        slots.append((total // 60, total % 60))
    return sorted(set(slots))


def maa_base_schedule(cfg: Dict[str, Any], state: Dict[str, Any]) -> List[Tuple[int, int]]:
    """MAA 的基准定时。

    开启随机后写入 MAA 的是随机值；如果定时来源是 MAA 自身（schedule_times
    为空），read_schedule 会把随机值读回来，必须以 state 里的基准快照为准，
    避免“随机值再随机”造成漂移。
    """
    configured = parse_schedule_times((cfg.get("maa") or {}).get("schedule_times") or [])
    if configured:
        return configured
    snapshot = parse_schedule_times(state.get("random_base_schedule") or [])
    if snapshot:
        return snapshot
    return read_schedule(cfg)


def effective_schedule_for(
    cfg: Dict[str, Any],
    project: str,
    state: Optional[Dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> List[Tuple[int, int]]:
    """当前生效的定时（CLI / 状态输出用）。

    MAA 与 MaaEnd launch 模式的实际触发时刻由目标应用里已存储的定时决定，
    因此生效定时跟随最近一次成功写入/同步的值；direct 模式由 Notify 自己
    触发，直接用当日随机值。
    """
    now = now or datetime.now()
    state = state or {}
    if project == "maaend":
        base = read_maaend_schedule(cfg)
    else:
        base = maa_base_schedule(cfg, state)
    enabled = random_launch_enabled(cfg, project)
    uses_stored = project == "maa" or (
        str((cfg.get("maaend") or {}).get("start_mode") or "launch") == "launch"
    )
    if uses_stored:
        key = "random_schedule_written" if project == "maa" else "random_schedule_synced"
        marker = state.get(key) or {}
        stored = parse_schedule_times(marker.get("slots") or [])
        if marker.get("enabled") and stored and not marker.get("dry_run"):
            return stored
    return apply_random_launch(base, now.strftime("%Y-%m-%d"), project, enabled)


def auto_start_due(
    now: datetime, schedule: List[Tuple[int, int]], lead_minutes: int
) -> Optional[Tuple[datetime, str]]:
    """在 slot 前 lead_minutes 的窗口内返回要启动 MAA 的 slot。"""
    for hour, minute in schedule:
        slot = datetime(now.year, now.month, now.day, hour, minute)
        start_at = slot - timedelta(minutes=max(0, int(lead_minutes)))
        if start_at <= now < slot:
            return slot, slot.strftime("%Y-%m-%dT%H:%M")
    return None


def maa_process_running(cfg: Dict[str, Any]) -> Optional[bool]:
    app_path = str(cfg["maa"].get("app_path") or MAA_APP_PATH)
    try:
        proc = subprocess.run(
            ["/usr/bin/pgrep", "-f", app_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        return proc.returncode == 0
    except Exception:  # noqa: BLE001
        return None


def maa_app_bundle_version(cfg: Dict[str, Any]) -> str:
    """读取 /Applications/MAA.app 的版本（更新落盘后可能与运行中的进程不同）。"""
    app_path = expand_path(cfg["maa"].get("app_path") or MAA_APP_PATH)
    try:
        data = plistlib.loads((app_path / "Contents" / "Info.plist").read_bytes())
    except Exception:  # noqa: BLE001
        return ""
    return _normalize_app_version(str(data.get("CFBundleShortVersionString") or ""))


def quit_maa_app(cfg: Dict[str, Any], wait_seconds: int = 15) -> Tuple[bool, str]:
    """先礼后兵地退出 MAA：AppleScript → 等待 → SIGTERM。

    返回 ``(ok, message)``。MAA 本来就没运行也算成功。
    """
    running = maa_process_running(cfg)
    if running is False:
        return True, "MAA 未在运行"
    app_path = str(cfg["maa"].get("app_path") or MAA_APP_PATH)
    script = 'tell application id "com.hguandl.MeoAsstMac" to quit'
    error = ""
    try:
        proc = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=20,
            text=True,
        )
        if proc.returncode != 0:
            error = (proc.stderr or "").strip()[:200]
    except Exception as exc:  # noqa: BLE001
        error = str(exc)

    if not error:
        deadline = time.time() + max(1, int(wait_seconds))
        while time.time() < deadline:
            if maa_process_running(cfg) is False:
                return True, "已退出 MAA"
            time.sleep(0.5)
        error = "AppleScript 已发送，但 %d 秒内未退出" % max(1, int(wait_seconds))

    # 兜底：SIGTERM。只在 AppleScript 失败或超时后使用。
    try:
        subprocess.run(
            ["/usr/bin/pkill", "-TERM", "-f", app_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except Exception as exc:  # noqa: BLE001
        error = "%s；SIGTERM 也失败：%s" % (error, exc)
    deadline = time.time() + 5
    while time.time() < deadline:
        if maa_process_running(cfg) is False:
            return True, "已发送 SIGTERM 并退出 MAA"
        time.sleep(0.5)
    return False, "MAA 未能退出：%s" % (error or "超时")


def open_maa_app(cfg: Dict[str, Any]) -> bool:
    app_path = str(cfg["maa"].get("app_path") or MAA_APP_PATH)
    try:
        proc = subprocess.run(
            ["/usr/bin/open", "-a", app_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("启动 MAA 异常：%s", exc)
        return False
    if proc.returncode == 0:
        log.info("已请求启动 MAA：%s", app_path)
        return True
    log.warning("启动 MAA 失败，open 返回 %s", proc.returncode)
    return False


def restart_maa(
    cfg: Dict[str, Any], dry_run: bool = False, wait_seconds: int = 15
) -> Dict[str, Any]:
    """重启 MAA，让 Sparkle 已下载/待安装的更新生效。

    只操作 MAA 本身，不碰游戏进程；调用方需要自行保证当前没有任务在跑。
    """
    app_path = str(cfg["maa"].get("app_path") or MAA_APP_PATH)
    running = maa_process_running(cfg)
    result: Dict[str, Any] = {
        "ok": False,
        "app": app_path,
        "was_running": running is True,
        "launched": False,
        "version_before": read_maa_version(cfg),
        "bundle_version": maa_app_bundle_version(cfg),
        "error": "",
    }
    if dry_run:
        result.update(ok=True, error="dry-run")
        return result

    if running is True:
        ok, message = quit_maa_app(cfg, wait_seconds=wait_seconds)
        if not ok:
            result["error"] = message
            return result

    if not open_maa_app(cfg):
        result["error"] = "无法重新启动 MAA"
        return result
    result["launched"] = True

    deadline = time.time() + 10
    while time.time() < deadline:
        if maa_process_running(cfg) is True:
            break
        time.sleep(0.3)
    result["ok"] = True
    return result


def current_maa_schedule(cfg: Dict[str, Any]) -> Any:
    domain = cfg["maa"]["schedule_domain"]
    key = cfg["maa"]["schedule_key"]
    try:
        proc = subprocess.run(
            ["/usr/bin/defaults", "read", domain, key],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if proc.returncode != 0:
            return None
        return json.loads(proc.stdout.strip())
    except Exception:  # noqa: BLE001
        return None


def write_maa_schedule(
    cfg: Dict[str, Any],
    slots: List[Tuple[int, int]],
    restart: bool = True,
    require_idle: bool = False,
) -> List[Dict[str, Any]]:
    """写入 MAA 的 MAAScheduledDailyTaskTimer。

    会先备份当前值；如果 MAA 正在运行，先退出，写入后再启动。
    这是控制 MAA 的操作，CLI/UI 必须让用户确认。
    require_idle=True 时（随机拉起自动写入）MAA 正在运行则直接拒绝，
    绝不退出 MAA，避免打断正在跑的任务。
    """
    slots = sorted(set((int(h), int(m)) for h, m in slots))
    if not slots:
        raise ValueError("定时列表不能为空")

    domain = cfg["maa"]["schedule_domain"]
    key = cfg["maa"]["schedule_key"]
    app_path = str(cfg["maa"].get("app_path") or MAA_APP_PATH)
    old_value = None
    try:
        old_value = subprocess.check_output(
            ["/usr/bin/defaults", "read", domain, key],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=8,
        ).strip()
    except Exception:  # noqa: BLE001
        old_value = None

    backup_path = APP_SUPPORT / "maa-schedule-backup.json"
    write_json_atomic(
        backup_path,
        {
            "domain": domain,
            "key": key,
            "value": old_value,
            "backed_up_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
    )

    was_running = maa_process_running(cfg) is True
    if require_idle and was_running:
        raise RuntimeError("MAA 正在运行，本次不写入定时")
    if was_running:
        quit_proc = subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                'tell application id "com.hguandl.MeoAsstMac" to quit',
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if quit_proc.returncode != 0:
            raise RuntimeError("无法退出 MAA，未修改定时：" + quit_proc.stderr[:160])
        deadline = time.time() + 10
        while time.time() < deadline:
            if maa_process_running(cfg) is False:
                break
            time.sleep(0.5)
        if maa_process_running(cfg) is not False:
            raise RuntimeError("MAA 未在 10 秒内退出，未修改定时")

    items = [
        {
            "hour": hour,
            "minute": minute,
            "isEnabled": True,
            "id": str(uuid.uuid4()).upper(),
        }
        for hour, minute in slots
    ]
    json_text = json.dumps(items, ensure_ascii=False, separators=(",", ":"))

    try:
        subprocess.run(
            ["/usr/bin/defaults", "write", domain, key, "-string", json_text],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        read_back = subprocess.check_output(
            ["/usr/bin/defaults", "read", domain, key],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=8,
        ).strip()
        parsed = json.loads(read_back)
        got = parse_schedule_times(
            [
                "%02d:%02d" % (int(item["hour"]), int(item["minute"]))
                for item in parsed
                if item.get("isEnabled", True)
            ]
        )
        if got != slots:
            raise RuntimeError("写入后校验失败：%s" % (got,))
    except Exception:
        # 尽量恢复旧值
        if old_value:
            try:
                subprocess.run(
                    ["/usr/bin/defaults", "write", domain, key, "-string", old_value],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
            except Exception:  # noqa: BLE001
                pass
        if was_running and restart:
            try:
                subprocess.run(
                    ["/usr/bin/open", "-a", app_path],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=15,
                )
            except Exception:  # noqa: BLE001
                pass
        raise

    if was_running and restart:
        subprocess.run(
            ["/usr/bin/open", "-a", app_path],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )

    log.info("已写入 MAA 定时：%s", ", ".join("%02d:%02d" % item for item in slots))
    return items


# ---------------------------------------------------------------------------
# 终末地（MaaEnd / MXU）
# ---------------------------------------------------------------------------


def maaend_paths(cfg: Dict[str, Any]) -> Dict[str, Path]:
    section = cfg.get("maaend") or {}
    app = expand_path(section.get("app_path") or MAAEND_APP_PATH)
    macos = app / "Contents" / "MacOS"
    data = expand_path(section.get("mxu_data_dir") or MXU_DATA_DIR)
    log_dir = expand_path(section["log_dir"]) if section.get("log_dir") else data / "debug"
    interface = (
        expand_path(section["interface_file"])
        if section.get("interface_file")
        else macos / "interface.json"
    )
    config_file = Path(section["config_file"]) if section.get("config_file") else Path()
    return {
        "app": app,
        "log_dir": log_dir,
        "interface": interface,
        "config_file": config_file,
        "mxu_config_dir": data / "config",
        "locale": macos / "locales" / "interface" / ("%s.json" % (section.get("locale") or "zh_cn")),
    }


def _strip_jsonc(text: str) -> str:
    """去掉 // 与 /* */ 注释，忽略字符串内部的斜杠（例如 URL）。"""
    out: List[str] = []
    index = 0
    length = len(text)
    in_string = False
    escaped = False
    while index < length:
        char = text[index]
        if in_string:
            out.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "/":
            while index < length and text[index] not in "\r\n":
                index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "*":
            index += 2
            while index + 1 < length and not (text[index] == "*" and text[index + 1] == "/"):
                index += 1
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def read_jsonc(path: Path) -> Any:
    """读取 MaaEnd 的 JSONC（允许注释和尾逗号）。"""
    raw = path.read_text(encoding="utf-8")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    text = re.sub(r",(\s*[}\]])", r"\1", _strip_jsonc(raw))
    return json.loads(text)


def discover_mxu_config(paths: Dict[str, Path], project_name: str = "") -> Optional[Path]:
    directory = paths["mxu_config_dir"]
    if not directory.exists():
        return None
    if project_name:
        exact = directory / ("mxu-%s.json" % project_name)
        if exact.exists():
            return exact
    candidates = sorted(directory.glob("mxu-*.json"))
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(data, dict) and data.get("instances"):
            return path
    return candidates[0] if candidates else None


def clean_task_label(text: str) -> str:
    """去掉标签开头的 emoji/符号，保留中文名。"""
    value = (text or "").strip()
    cleaned = re.sub(r"^[^\w\u4e00-\u9fff]+", "", value).strip()
    return cleaned or value


@dataclass
class MaaEndTask:
    name: str
    entry: str
    label: str
    group: str = ""


@dataclass
class MaaEndInstance:
    id: str
    name: str
    controller: str
    tasks: List[Dict[str, Any]] = field(default_factory=list)
    policies: List[Dict[str, Any]] = field(default_factory=list)


def terminate_playcover_game(cfg: Dict[str, Any]) -> bool:
    """用 NSRunningApplication.terminate 真正结束 PlayCover 游戏（MAA 同款语义）。"""
    section = cfg.get("maaend") or {}
    launcher = expand_path(section.get("playcover_launcher") or PLAYCOVER_LAUNCHER)
    bundle = str(section.get("game_bundle_id") or "com.hypergryph.endfield")
    if not launcher.exists():
        log.debug("PlayCover 启动器不存在，跳过原生关闭：%s", launcher)
        return False
    try:
        proc = subprocess.run(
            [str(launcher), "--terminate", bundle],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("原生关闭 PlayCover 异常：%s", exc)
        return False
    output = (proc.stdout or proc.stderr or "").strip()
    if output:
        log.info("PlayCover 关闭器：%s", output)
    return proc.returncode == 0


def playcover_port_open(port: int = 1718, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=0.8):
            return True
    except OSError:
        return False


def launch_playcover_game(
    cfg: Dict[str, Any], wait_seconds: float = 30.0
) -> bool:
    """用 NSWorkspace 启动 PlayCover 游戏（与 MAA Mac GUI 相同的能力）。"""
    section = cfg.get("maaend") or {}
    game = expand_path(section.get("game_app_path") or MAAEND_PLAYCOVER_GAME)
    launcher = expand_path(section.get("playcover_launcher") or PLAYCOVER_LAUNCHER)
    port = int(section.get("playcover_port") or 1718)
    if playcover_port_open(port):
        log.info("PlayCover 游戏已经在运行（端口 %s）", port)
        return True
    if not launcher.exists():
        log.warning("PlayCover 启动器不存在：%s", launcher)
        return False
    log.info("启动 PlayCover 游戏：%s", game)
    try:
        proc = subprocess.run(
            [str(launcher), str(game)],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("PlayCover 启动器异常：%s", exc)
        return False
    output = (proc.stdout or proc.stderr or "").strip()
    if output:
        log.info("PlayCover 启动器：%s", output)
    if proc.returncode != 0:
        log.warning("PlayCover 启动器返回 %s", proc.returncode)
        return False
    deadline = time.time() + max(1.0, wait_seconds)
    while time.time() < deadline:
        if playcover_port_open(port):
            log.info("PlayCover 游戏已就绪（端口 %s）", port)
            return True
        time.sleep(1.0)
    log.warning("PlayCover 游戏启动后端口 %s 仍不可用", port)
    return False


class MaaEndProject:
    """只读解析 MaaEnd 的 interface.json 与 MXU 实例配置。"""

    def __init__(self, cfg: Dict[str, Any]):
        self.cfg = cfg
        self.paths = maaend_paths(cfg)
        self.interface: Dict[str, Any] = {}
        self.locale: Dict[str, Any] = {}
        self.config: Dict[str, Any] = {}
        self.config_path: Optional[Path] = None
        self.tasks: List[MaaEndTask] = []
        self.by_name: Dict[str, MaaEndTask] = {}
        self.by_entry: Dict[str, MaaEndTask] = {}
        self.instances: List[MaaEndInstance] = []
        self._load_interface()
        self._load_config()

    def _load_interface(self) -> None:
        path = self.paths["interface"]
        if not path.exists():
            log.warning("找不到 MaaEnd interface.json：%s", path)
            return
        try:
            data = read_jsonc(path)
        except Exception as exc:  # noqa: BLE001
            log.warning("解析 interface.json 失败：%s", exc)
            return
        if not isinstance(data, dict):
            return
        self.interface = data
        locale_path = self.paths["locale"]
        if locale_path.exists():
            try:
                self.locale = json.loads(locale_path.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                log.debug("读取 locale 失败：%s", exc)

        tasks: List[Dict[str, Any]] = []
        raw_tasks = data.get("task")
        if isinstance(raw_tasks, list):
            tasks.extend(item for item in raw_tasks if isinstance(item, dict))
        for rel in data.get("import") or []:
            if not isinstance(rel, str):
                continue
            imported = path.parent / rel
            if not imported.exists():
                continue
            try:
                extra = read_jsonc(imported)
            except Exception as exc:  # noqa: BLE001
                log.debug("解析导入文件失败 %s：%s", imported, exc)
                continue
            if isinstance(extra, dict) and isinstance(extra.get("task"), list):
                tasks.extend(item for item in extra["task"] if isinstance(item, dict))

        for item in tasks:
            name = str(item.get("name") or "")
            if not name:
                continue
            entry = str(item.get("entry") or name)
            label = self._resolve_label(item.get("label"), name)
            self.tasks.append(
                MaaEndTask(
                    name=name,
                    entry=entry,
                    label=clean_task_label(label),
                    group=str(item.get("group") or ""),
                )
            )
        self.by_name = {item.name: item for item in self.tasks}
        for item in self.tasks:
            self.by_entry.setdefault(item.entry, item)

    def _resolve_label(self, raw: Any, name: str) -> str:
        text = str(raw or "")
        if text.startswith("$"):
            key = text[1:]
            value = self.locale.get(key)
            if isinstance(value, str) and value:
                return value
        if self.locale:
            value = self.locale.get("task.%s.label" % name)
            if isinstance(value, str) and value:
                return value
        return text or name

    def _load_config(self) -> None:
        path = self.paths["config_file"]
        if str(path) in ("", ".") or not path.exists():
            name = str(self.interface.get("name") or "")
            path = discover_mxu_config(self.paths, name) or Path("")
        if not path or not str(path):
            log.warning("找不到 MXU 配置（%s）", self.paths["mxu_config_dir"])
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            log.warning("解析 MXU 配置失败 %s：%s", path, exc)
            return
        if not isinstance(data, dict):
            return
        self.config_path = path
        self.config = data
        for item in data.get("instances") or []:
            if not isinstance(item, dict):
                continue
            self.instances.append(
                MaaEndInstance(
                    id=str(item.get("id") or ""),
                    name=str(item.get("name") or ""),
                    controller=str(item.get("controllerName") or ""),
                    tasks=[t for t in item.get("tasks") or [] if isinstance(t, dict)],
                    policies=[
                        x
                        for x in item.get("schedulePolicies") or []
                        if isinstance(x, dict)
                    ],
                )
            )

    def instance(self, wanted: str = "") -> Optional[MaaEndInstance]:
        wanted = (wanted or "").strip()
        if wanted:
            for item in self.instances:
                if item.name == wanted or item.id == wanted:
                    return item
            return None
        last = str(self.config.get("lastActiveInstanceId") or "")
        for item in self.instances:
            if item.id == last:
                return item
        return self.instances[0] if self.instances else None

    def effective_task_names(self, instance: MaaEndInstance) -> List[str]:
        names: List[str] = []
        for item in instance.tasks:
            name = str(item.get("taskName") or "")
            if not name or name.startswith("__MXU"):
                continue
            enabled = bool(item.get("enabled", True))
            by_controller = item.get("enabledByController") or {}
            if instance.controller and instance.controller in by_controller:
                enabled = bool(by_controller[instance.controller])
            if enabled:
                names.append(name)
        return names

    def task_for_name(self, name: str) -> Optional[MaaEndTask]:
        return self.by_name.get(name)

    def task_for_entry(self, entry: str) -> Optional[MaaEndTask]:
        return self.by_entry.get(entry)

    def label_for_entry(self, entry: str) -> str:
        task = self.by_entry.get(entry)
        return task.label if task else entry

    def expected_tasks(
        self, instance: MaaEndInstance, include_closedown: bool = True
    ) -> List[ExpectedTask]:
        out: List[ExpectedTask] = []
        for name in self.effective_task_names(instance):
            task = self.by_name.get(name)
            if task is None:
                # 配置里是旧名字/已删除任务：保留原名，避免直接丢掉。
                task = MaaEndTask(name=name, entry=name, label=name)
            if not include_closedown and task.entry.lower().startswith("closegame"):
                continue
            out.append(
                ExpectedTask(
                    key=task.entry,
                    base_label=task.label,
                    display=task.label,
                )
            )
        return out


@dataclass
class MaaEndEvent:
    ts: datetime
    kind: str
    data: Dict[str, Any] = field(default_factory=dict)


APP_LOG_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s+([A-Z]+)\s+\[([A-Za-z_]+)\]\s?(.*)$"
)
CORE_LOG_RE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\.(\d{3})\]\[([A-Z]+)\]"
)
ON_EVENT_RE = re.compile(r"\[msg=([A-Za-z.]+)\]\s*\[details=(\{.*\})\]\s*$")


def _parse_log_ts(text: str, millis: str = "0") -> Optional[datetime]:
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S") + timedelta(
            milliseconds=int(millis)
        )
    except ValueError:
        return None


def parse_maaend_app_line(line: str) -> Optional[MaaEndEvent]:
    """解析 MXU 应用日志（YYYY-MM-DD-N.log）。"""
    match = APP_LOG_RE.match(line)
    if not match:
        return None
    ts = _parse_log_ts(match.group(1))
    if ts is None:
        return None
    tag = match.group(3)
    message = match.group(4).strip()

    found = re.search(r"实例:\s*([^,]+?)\s*,\s*任务数:\s*(\d+)", message)
    if found:
        return MaaEndEvent(
            ts=ts,
            kind="run_start",
            data={"instance_id": found.group(1).strip(), "count": int(found.group(2))},
        )

    found = re.match(r"任务\[(\d+)\]:\s*entry=([A-Za-z0-9_]+)", message)
    if found:
        return MaaEndEvent(
            ts=ts,
            kind="task_spec",
            data={"index": int(found.group(1)), "entry": found.group(2)},
        )

    found = re.search(r"执行预任务[:：]\s*(.+)$", message)
    if found:
        return MaaEndEvent(
            ts=ts,
            kind="pretask_started",
            data={"source": found.group(1).strip()},
        )

    found = re.search(r"实例\s+(.+?):\s*开始执行任务,\s*数量:\s*(\d+)", message)
    if found:
        return MaaEndEvent(
            ts=ts,
            kind="run_started",
            data={"instance": found.group(1).strip(), "count": int(found.group(2))},
        )

    found = re.search(r"实例\s+(.+?):\s*任务启动失败:\s*(.*)", message)
    if found:
        return MaaEndEvent(
            ts=ts,
            kind="start_failed",
            data={"instance": found.group(1).strip(), "reason": found.group(2).strip()},
        )

    found = re.search(r"收到 state-changed.*kind:\s*([A-Za-z-]+)", message)
    if found:
        kind = found.group(1)
        if kind == "tasks-completed":
            return MaaEndEvent(ts=ts, kind="run_done", data={"source": "state-changed"})
        if kind in ("task-stopped", "task-error"):
            return MaaEndEvent(ts=ts, kind="run_stopped", data={"source": kind})

    found = re.search(r"停止任务,\s*实例:\s*(\S+)", message)
    if found:
        return MaaEndEvent(
            ts=ts, kind="run_stopped", data={"instance_id": found.group(1)}
        )
    found = re.search(r"\[task-stop#([^\]]+)\]\s*停止任务", message)
    if found:
        return MaaEndEvent(
            ts=ts, kind="run_stopped", data={"instance_id": found.group(1)}
        )

    found = re.search(r"更新检查完成:\s*最新版本=([^,]+?),\s*有更新=(true|false)", message)
    if found:
        return MaaEndEvent(
            ts=ts,
            kind="update",
            data={"version": found.group(1).strip(), "has_update": found.group(2) == "true"},
        )

    if "[调度器]" in message and "准时触发" in message:
        return MaaEndEvent(ts=ts, kind="schedule_trigger", data={"source": message})

    if tag == "App" and "任务启动异常" in message:
        return MaaEndEvent(ts=ts, kind="start_failed", data={"reason": "任务启动异常"})

    return None


def _spec_index(data: Dict[str, Any]) -> int:
    """task_spec 的任务序号；缺失时返回 -1（排序时放最后）。"""
    try:
        return int(data.get("index"))
    except (TypeError, ValueError):
        return -1


def parse_maaend_core_line(line: str) -> Optional[MaaEndEvent]:
    """解析 MaaFramework 核心日志（maafw.log）里的任务事件。"""
    match = CORE_LOG_RE.match(line)
    if not match:
        return None
    ts = _parse_log_ts(match.group(1), match.group(2))
    if ts is None:
        return None
    level = match.group(3)

    if "!!!OnEventNotify!!!" in line:
        event = ON_EVENT_RE.search(line)
        if not event:
            return None
        message, raw_details = event.group(1), event.group(2)
        if not message.startswith("Tasker.Task."):
            return None
        try:
            details = json.loads(raw_details)
        except json.JSONDecodeError:
            details = {}
        if not isinstance(details, dict):
            details = {}
        details.setdefault("task_id", 0)
        details.setdefault("entry", "")
        details.setdefault("reason", "")
        if message == "Tasker.Task.Starting":
            kind = "task_started"
        elif message == "Tasker.Task.Succeeded":
            kind = "task_completed"
        elif message == "Tasker.Task.Failed":
            kind = "task_failed"
        else:
            return None
        return MaaEndEvent(ts=ts, kind=kind, data=details)

    if level == "ERR":
        head, _, tail = line.partition("] ")
        text = line[len(head) + 2 :] if head else line
        text = re.sub(r"^\|\s*", "", text).strip()
        if text:
            return MaaEndEvent(ts=ts, kind="core_error", data={"message": text[:300]})
    return None


def read_maaend_schedule(cfg: Dict[str, Any]) -> List[Tuple[int, int]]:
    section = cfg.get("maaend") or {}
    slots = parse_schedule_times(section.get("schedule_times") or [])
    if slots:
        return slots
    return parse_schedule_times(section.get("fallback_times") or [])


def latest_maaend_log(directory: Path) -> Optional[Path]:
    if not directory.exists():
        return None
    best: Optional[Path] = None
    best_mtime = -1.0
    for path in directory.glob("*.log"):
        if not re.match(r"^\d{4}-\d{2}-\d{2}-\d+\.log$", path.name):
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime > best_mtime:
            best, best_mtime = path, mtime
    return best


def maaend_process_running(cfg: Dict[str, Any]) -> Optional[bool]:
    app_path = str((cfg.get("maaend") or {}).get("app_path") or MAAEND_APP_PATH)
    try:
        proc = subprocess.run(
            ["/usr/bin/pgrep", "-f", app_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        return proc.returncode == 0
    except Exception:  # noqa: BLE001
        return None


def _quit_maaend_app(cfg: Dict[str, Any]) -> bool:
    app_path = str((cfg.get("maaend") or {}).get("app_path") or MAAEND_APP_PATH)
    try:
        subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                'tell application id "com.maaend.app" to quit',
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
    except Exception:  # noqa: BLE001
        return False
    deadline = time.time() + 12
    while time.time() < deadline:
        if maaend_process_running(cfg) is False:
            return True
        time.sleep(0.5)
    return maaend_process_running(cfg) is False


def _open_maaend_app(cfg: Dict[str, Any]) -> bool:
    app_path = str((cfg.get("maaend") or {}).get("app_path") or MAAEND_APP_PATH)
    try:
        proc = subprocess.run(
            ["/usr/bin/open", "-a", app_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
        return proc.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def sync_maaend_schedule(
    cfg: Dict[str, Any],
    slots: List[Tuple[int, int]],
    instance_name: str = "",
    policy_name: str = "MaaNotify",
    restart: bool = False,
) -> Tuple[bool, str]:
    """把定时写入 MaaEnd 实例的 schedulePolicies（MXU 的应用内定时）。

    MaaEnd 正在运行时 MXU 会在退出/保存时覆盖配置文件，所以要求先退出。
    """
    if not slots:
        return False, "定时为空，无法同步。"
    project = MaaEndProject(cfg)
    config_path = project.config_path
    if config_path is None:
        return False, "找不到 MXU 配置（mxu-MaaEnd.json），请先运行一次 MaaEnd。"
    instance = project.instance(instance_name)
    if instance is None:
        names = "、".join(item.name for item in project.instances) or "（无）"
        return False, "找不到实例 %s；可用实例：%s" % (instance_name or "（默认）", names)
    relaunch = False
    running = maaend_process_running(cfg)
    if running:
        if not restart:
            return False, "MaaEnd 正在运行，请先退出 MaaEnd 再同步定时（否则会被覆盖）。"
        if not _quit_maaend_app(cfg):
            return False, "无法自动退出 MaaEnd，请手动退出后再同步。"
        relaunch = True

    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return False, "读取 MXU 配置失败：%s" % exc
    if not isinstance(data, dict):
        return False, "MXU 配置格式不正确。"

    target = None
    for item in data.get("instances") or []:
        if isinstance(item, dict) and str(item.get("id") or "") == instance.id:
            target = item
            break
    if target is None:
        return False, "MXU 配置里找不到实例 %s。" % instance.name

    times = ["%02d:%02d" % slot for slot in slots]
    policies = [
        item for item in target.get("schedulePolicies") or [] if isinstance(item, dict)
    ]
    policy = None
    for item in policies:
        if item.get("name") == policy_name or item.get("id") == "manotify":
            policy = item
            break
    if policy is None:
        policy = {"id": "manotify", "name": policy_name}
        policies.append(policy)
    policy.update(
        {
            "id": policy.get("id") or "manotify",
            "name": policy_name,
            "enabled": True,
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "times": times,
        }
    )
    target["schedulePolicies"] = policies

    try:
        backup = config_path.with_name(
            config_path.name + ".bak-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        )
        backup.write_bytes(config_path.read_bytes())
        mode = config_path.stat().st_mode
        write_json_atomic(config_path, data)
        os.chmod(config_path, mode)
    except OSError as exc:
        return False, "写入 MXU 配置失败：%s" % exc

    if relaunch:
        _open_maaend_app(cfg)
    message = "已写入实例「%s」的定时策略「%s」：%s（每天）。" % (
        instance.name,
        policy_name,
        ", ".join(times),
    )
    if relaunch:
        message += " 已重新打开 MaaEnd。"
    return True, message


def check_maaend_access(cfg: Dict[str, Any]) -> Tuple[bool, str, str]:
    paths = maaend_paths(cfg)
    log_dir = paths["log_dir"]
    if not log_dir.exists():
        return False, str(log_dir), "日志目录不存在（MaaEnd 可能还没有运行过）"
    try:
        next(log_dir.iterdir(), None)
    except PermissionError as exc:
        return False, str(log_dir), str(exc)
    except OSError as exc:
        return False, str(log_dir), str(exc)
    candidates = [paths["interface"]]
    config = paths["config_file"]
    if str(config) not in ("", ".") and config.exists():
        candidates.append(config)
    for path in candidates:
        if not path.exists():
            return False, str(path), "文件不存在"
        try:
            with path.open("rb") as fh:
                fh.read(1)
        except OSError as exc:
            return False, str(path), str(exc)
    return True, "", ""


# ---------------------------------------------------------------------------
# 日志解析
# ---------------------------------------------------------------------------


@dataclass
class GuiEvent:
    ts: datetime
    level: str
    message: str


def parse_gui_line(line: str) -> Optional[GuiEvent]:
    match = GUI_RE.match(line)
    if not match:
        return None
    try:
        ts = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return GuiEvent(ts=ts, level=match.group(2), message=match.group(3).strip())


def event_label(message: str, prefix: str) -> str:
    rest = message[len(prefix) :].strip()
    # "完成任务：刷理智 理智：1/208" 只取任务名
    return rest.split()[0] if rest else ""


def is_run_start_message(message: str) -> bool:
    """真正的运行开始信号；资源更新/连接准备都不能开启一场运行。"""
    return (
        message.startswith("开始任务：")
        or "StartTasksFailed:" in message
        or "连接失败" in message
        or "不支持此版本PlayCover" in message
    )


@dataclass
class UpdateEvent:
    """一条独立的更新提醒，不隶属于某次任务运行。"""

    kind: str  # resource / app
    version: str
    detail: str
    ts: datetime
    source: str
    project: str = "maa"
    # 只在 gui.log 明确提示“有新版本”时为 True：此时新版可能已下载，
    # 重启 MAA 才能应用；asst.log 里的版本变化说明新版本已经在跑了。
    requires_restart: bool = False

    @property
    def title(self) -> str:
        name = PROJECT_NAMES.get(self.project, "MAA")
        return "%s 资源更新" % name if self.kind == "resource" else "%s 版本更新" % name

    @property
    def key(self) -> str:
        if self.version:
            return "%s:%s" % (self.kind, self.version)
        # 没有版本号时按日志原文去重，避免同一行反复推送。
        digest = hashlib.sha1(self.source.encode("utf-8")).hexdigest()[:12]
        return "%s:%s" % (self.kind, digest)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "title": self.title,
            "version": self.version,
            "detail": self.detail,
            "time": self.ts.strftime("%Y-%m-%d %H:%M:%S"),
            "source": self.source,
            "project": self.project,
            "requires_restart": self.requires_restart,
        }


def _clean_version(value: str) -> str:
    return value.strip().strip("。；;，,").strip()


def _normalize_app_version(value: str) -> str:
    value = _clean_version(value)
    if value and not value.lower().startswith("v"):
        return "v" + value
    return value


def parse_update_event(event: GuiEvent) -> Optional[UpdateEvent]:
    """识别 gui.log 里的资源更新 / MAA 应用更新。

    只识别“确实有更新”的日志：
    - 资源：``发现新资源版本：...``
    - MAA：``发现新版本：v6.24.0``、``MAA 已更新至版本 ...``
    """
    message = event.message.strip()
    if not message:
        return None

    match = RESOURCE_UPDATE_RE.search(message)
    if match:
        version = _clean_version(match.group("version"))
        return UpdateEvent(
            kind="resource",
            version=version,
            detail="MAA 检测到可用的资源版本：%s" % (version or "未知"),
            ts=event.ts,
            source=message,
        )

    if any(term in message for term in APP_UPDATE_SKIP):
        return None
    if not any(hint.lower() in message.lower() for hint in APP_UPDATE_HINTS):
        return None

    match = APP_VERSION_RE.search(message)
    version = _normalize_app_version(match.group(0)) if match else ""
    if version:
        detail = "MAA 检测到新版本：%s" % version
    else:
        detail = "MAA 检测到版本更新"
    return UpdateEvent(
        kind="app",
        version=version,
        detail=detail,
        ts=event.ts,
        source=message,
        requires_restart=True,
    )


def read_maa_version(cfg: Dict[str, Any]) -> str:
    """从 asst.log 的 ``Version v6.23.2`` 行读取当前 MAA 版本。"""
    path = expand_path(cfg["maa"]["asst_log"])
    for line in reversed(read_tail_lines(path, max_bytes=2_000_000)):
        match = MAA_VERSION_RE.search(line)
        if match:
            return _normalize_app_version(match.group("version"))
    return ""


def read_all_lines(path: Path) -> List[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def read_tail_lines(path: Path, max_bytes: int = 8_000_000) -> List[str]:
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            data = fh.read()
        return data.decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []


TAIL_TS_RE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)?)(?:\s+[+-]\d{4})?\]"
)


def _tail_line_ts(line: str) -> Optional[datetime]:
    """从日志行开头的 [YYYY-MM-DD HH:MM:SS.mmm] 取时间；取不到返回 None。"""
    match = TAIL_TS_RE.match(line)
    if not match:
        return None
    raw = match.group(1)
    try:
        if "." in raw:
            return datetime.strptime(raw, "%Y-%m-%d %H:%M:%S.%f")
        return datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


class GuiTail:
    """增量读取日志，处理文件截断/轮转。

    保持一个只读 fd：日志轮转通常是先 rename 成 .bak 再 gzip，只靠 2 秒
    轮询 + 重新打开路径会丢掉 rename 前最后几条事件。fd 跟着旧 inode 走，
    轮转时先把旧文件剩余部分读完，再切到新文件（2026-12-13 maafw.log
    轮转丢过两个任务终态，导致报告误判超时）。
    """

    def __init__(self, path: Path):
        self.path = path
        self.offset = 0
        self.ident: Optional[Tuple[int, int]] = None
        self.partial = b""
        self.last_ts: Optional[datetime] = None
        self._fh: Optional[Any] = None
        # 截断时轮转备份可能还在压缩/写入，补读失败后保留现场，下个 tick 继续试
        self._pending: bool = False
        self._pending_backup: Optional[Path] = None
        self._pending_last_ts: Optional[datetime] = None
        self._last_backup_diag: Dict[str, Any] = {}

    def _close(self) -> None:
        fh, self._fh = self._fh, None
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass

    def __del__(self) -> None:
        try:
            self._close()
        except Exception:  # noqa: BLE001
            pass

    def seek_end(self) -> None:
        self._close()
        try:
            st = self.path.stat()
            fh = self.path.open("rb")
            fh.seek(st.st_size)
        except OSError:
            self.offset = 0
            self.ident = None
            self.partial = b""
            return
        self._fh = fh
        self.offset = st.st_size
        self.ident = (st.st_dev, st.st_ino)
        self.partial = b""
        self.last_ts = None
        self._pending = False
        self._pending_backup = None
        self._pending_last_ts = None

    def _read_fd(self) -> bytes:
        if self._fh is None:
            return b""
        try:
            self._fh.seek(self.offset)
            data = self._fh.read()
            self.offset = self._fh.tell()
        except OSError:
            return b""
        return data

    def read_new(self) -> List[str]:
        try:
            st = self.path.stat()
        except OSError:
            return []
        ident = (st.st_dev, st.st_ino)
        data = b""

        if self.ident != ident:
            if self._fh is not None:
                # 轮转：旧文件可能已被 rename 成 .bak（正在 gzip），fd 仍有效，
                # 先把我们上次读完之后的内容补回来。
                data += self._read_fd()
                self._close()
                self.partial = b""
                log.info("%s 发生轮转，已读完旧文件再切换", self.path.name)
            elif self.ident is not None:
                # watcher 重启后从 state 恢复的 ident 与当前不一致：
                # 旧 fd 不在，补读不了，只能从头读。
                self.partial = b""
                log.info("%s 已轮转，从头读取", self.path.name)
            self.ident = ident
            self.offset = 0
        elif st.st_size < self.offset:
            # 原地截断：MaaFramework 轮转时会先把旧内容压成 .bak.*.log.gz，
            # 再原地截断 live 文件；旧 fd 读不到被截掉的部分，只能从备份补读
            # 最后一段（2026-12-14 基质刷取完成事件就是这样丢的）。
            data += self._recover_backup()
            log.info("%s 发生截断，已从备份补读后从头读取", self.path.name)
            self._close()
            self.partial = b""
            self.offset = 0
        elif self._pending:
            # 上次截断时备份还没出现/还没写完（gzip 还在压缩），这次再试
            data += self._recover_backup()

        if self._fh is None:
            try:
                self._fh = self.path.open("rb")
                self._fh.seek(self.offset)
            except OSError:
                self._close()
                return []
            self.ident = ident

        data += self._read_fd()
        if not data:
            return []
        data = self.partial + data
        raw_lines = data.split(b"\n")
        self.partial = raw_lines.pop()
        lines = [item.decode("utf-8", errors="replace") for item in raw_lines]
        for line in lines:
            ts = _tail_line_ts(line)
            if ts is not None and (self.last_ts is None or ts > self.last_ts):
                self.last_ts = ts
        return lines

    def _find_backup(self) -> Optional[Path]:
        stem = self.path.name.split(".")[0]
        try:
            backups = [
                item
                for item in self.path.parent.glob(stem + ".bak.*")
                if item.is_file()
            ]
            if not backups:
                return None
            newest = max(backups, key=lambda item: item.stat().st_mtime)
        except OSError:
            return None
        # MaaFramework 先写 maafw.bak.<ts>.log.gz.<ts>.tmp，再改名成 .log.gz；
        # 最新的是 .tmp 说明这一轮的备份还没写完，先等改名（否则会读错文件/读到旧备份）。
        if newest.name.endswith(".tmp"):
            return None
        return newest

    _BACKUP_TAIL_LINES = 300

    def _read_backup(
        self, backup: Path, cutoff: Optional[datetime]
    ) -> Optional[List[str]]:
        """返回备份里 cutoff 之后的行，并兜底保留备份最后 300 行。

        文件还没写完/读失败返回 None（稍后重试）。尾部兜底是为了防止 cutoff
        算晚（last_ts 落在事件之后）时把轮转瞬间的完成事件漏掉；重复事件由
        MaaEndWatcher._seen_core 的 (task_id, kind) 去重。
        """
        recovered: List[str] = []
        tail: deque = deque(maxlen=self._BACKUP_TAIL_LINES)
        seen = set()
        last_ts: Optional[datetime] = None
        try:
            if backup.name.endswith(".gz"):
                handle = gzip.open(backup, "rt", encoding="utf-8", errors="replace")
            else:
                handle = backup.open("r", encoding="utf-8", errors="replace")
            with handle:
                for line in handle:
                    ts = _tail_line_ts(line)
                    if ts is None:
                        continue
                    last_ts = ts
                    text = line.rstrip("\n")
                    tail.append(text)
                    # 多线程写日志时行的时间戳存在交错；只丢 cutoff 之前 3 秒窗口
                    # 外的行，窗口内的行保留。
                    if cutoff is not None and ts < cutoff - timedelta(seconds=3):
                        continue
                    if text in seen:
                        continue
                    seen.add(text)
                    recovered.append(text)
                    if cutoff is None and len(recovered) > 500:
                        recovered.pop(0)
        except (OSError, EOFError) as exc:
            log.debug("备份 %s 尚未写完，稍后重试补读：%s", backup.name, exc)
            return None
        except Exception as exc:  # noqa: BLE001
            log.warning("从 %s 补读失败：%s", backup.name, exc)
            return None
        if last_ts is None:
            log.debug("备份 %s 没有带时间戳的行，稍后重试补读", backup.name)
            return None
        filtered = len(recovered)
        tail_added = 0
        for text in tail:
            if text in seen:
                continue
            seen.add(text)
            recovered.append(text)
            tail_added += 1
        self._last_backup_diag = {
            "backup": backup.name,
            "cutoff": cutoff,
            "last_ts": last_ts,
            "filtered": filtered,
            "tail_added": tail_added,
        }
        return recovered

    def _recover_backup(self) -> bytes:
        """截断时从最新的 .bak.* 补读 last_ts 之后的行。"""
        if self._pending:
            backup = self._pending_backup
            cutoff = self._pending_last_ts
            # 备份可能已经从 .tmp 改名成 .log.gz；找不到就重新选最新的
            if backup is None or not backup.exists():
                backup = self._find_backup()
        else:
            backup = self._find_backup()
            cutoff = self.last_ts
        if backup is None:
            # 备份还没出现或还在压缩（.tmp），保留 pending 下个 tick 再找
            self._pending = True
            self._pending_backup = None
            self._pending_last_ts = cutoff
            return b""
        recovered = self._read_backup(backup, cutoff)
        if recovered is None:
            self._pending = True
            self._pending_backup = backup
            self._pending_last_ts = cutoff
            return b""
        self._pending = False
        self._pending_backup = None
        self._pending_last_ts = None
        diag = self._last_backup_diag
        if not recovered:
            log.info(
                "%s 截断补读 0 行（backup=%s cutoff=%s 备份最后=%s）",
                self.path.name,
                backup.name,
                cutoff,
                diag.get("last_ts"),
            )
            return b""
        log.info(
            "%s 截断，从 %s 补读 %d 行（cutoff=%s 备份最后=%s，按 cutoff %d + 尾部兜底 %d）",
            self.path.name,
            backup.name,
            len(recovered),
            cutoff,
            diag.get("last_ts"),
            diag.get("filtered"),
            diag.get("tail_added"),
        )
        return ("\n".join(recovered) + "\n").encode("utf-8")


class ReasonFinder:
    def __init__(self, cfg: Dict[str, Any]):
        self.asst = expand_path(cfg["maa"]["asst_log"])
        self.asst_bak = expand_path(cfg["maa"]["asst_bak_log"])

    def find(self, ts: datetime, stage: str = "") -> str:
        candidates: List[Tuple[datetime, str]] = []
        stage_retries = 0
        stage_name = (stage or "").strip()
        window_start = ts - timedelta(seconds=45)
        for path in (self.asst, self.asst_bak):
            for line in read_tail_lines(path):
                match = ASST_ERR_RE.match(line)
                if match:
                    try:
                        line_ts = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        continue
                    delta = (ts - line_ts).total_seconds()
                    if -2 <= delta <= 30:
                        candidates.append((line_ts, match.group(2).strip()))
                    continue
                if (
                    not stage_name
                    or "to_be_recognized" not in line
                    or (stage_name + "@") not in line
                    or not line.startswith("[")
                ):
                    continue
                try:
                    line_ts = datetime.strptime(line[1:20], "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                if window_start <= line_ts <= ts:
                    stage_retries += 1

        reason = ""
        matched_pattern = False
        if candidates:
            candidates.sort(key=lambda item: item[0])
            raw = candidates[-1][1]
            reason = ""
            for needle, label in REASON_PATTERNS:
                if needle.lower() in raw.lower():
                    reason = label
                    matched_pattern = True
                    break
            if not reason:
                # 原始 [ERR] 多是 MAA 内部调试文本（OCR 失败、节点名等），
                # 不适合直接推给用户；日志仍在，可另行排查。
                log.info("MAA 失败原因未识别，原始错误：%s", raw[:200])
                reason = UNKNOWN_REASON

        # 关卡未开放时 MAA 不会打出专门的错误行：只会在关卡页反复尝试
        # 识别 PR-A-1@Stage / 滑动找 StagePR-A，重试耗尽后直接 TaskChainError。
        # 此时最后一条 [ERR] 很可能是上一个任务留下的药量识别错误，不能当原因。
        if stage_retries >= 5 and not matched_pattern:
            return STAGE_CLOSED_REASON
        return reason


def find_failure_screenshot(cfg: Dict[str, Any], ts: datetime) -> str:
    directory = expand_path(cfg["maa"]["interface_dir"])
    if not directory.exists():
        return ""
    best: Optional[Tuple[float, Path]] = None
    try:
        entries = list(directory.iterdir())
    except OSError:
        return ""
    for path in entries:
        if path.suffix.lower() != ".png":
            continue
        match = SCREENSHOT_RE.match(path.name)
        if not match:
            continue
        try:
            shot_ts = datetime.strptime(
                "%s-%s-%s %s:%s:%s" % match.groups()[:6], "%Y-%m-%d %H:%M:%S"
            )
        except ValueError:
            continue
        delta = (ts - shot_ts).total_seconds()
        if -2 <= delta <= 15:
            if best is None or abs(delta) < abs(best[0]):
                best = (delta, path)
    return str(best[1]) if best else ""


# ---------------------------------------------------------------------------
# 运行状态
# ---------------------------------------------------------------------------


@dataclass
class Attempt:
    start: datetime
    end: Optional[datetime] = None
    state: str = "running"  # running / completed / error
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "start": iso(self.start),
            "end": iso(self.end),
            "state": self.state,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Attempt":
        return cls(
            start=parse_iso(data.get("start")) or datetime.now(),
            end=parse_iso(data.get("end")),
            state=data.get("state", "running"),
            reason=data.get("reason", ""),
        )


@dataclass
class TaskState:
    key: str
    base_label: str
    display: str
    detail: str = ""
    expected: bool = True
    optional: bool = False
    state: str = "pending"  # pending / running / completed / error
    attempts: List[Attempt] = field(default_factory=list)
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    reason: str = ""
    skipped: bool = False  # 按执行周期跳过（0 秒完成）
    # 刷理智是否真的出现了“开始行动”。MAA 在理智不足时也会把 Fight
    # 任务标成完成（TaskChainCompleted），但整个任务一次战斗都没打。
    # 默认 True 兼容旧状态文件：没有这个字段的历史记录不做空跑判定。
    battle_started: bool = True

    @property
    def had_error(self) -> bool:
        return any(item.state == "error" for item in self.attempts)

    def begin(self, ts: datetime) -> None:
        self.state = "running"
        self.start = ts
        self.end = None
        self.reason = ""
        self.skipped = False
        self.battle_started = False
        self.attempts.append(Attempt(start=ts))

    def complete(self, ts: datetime) -> None:
        if not self.attempts:
            self.attempts.append(Attempt(start=self.start or ts))
        attempt = self.attempts[-1]
        attempt.end = ts
        attempt.state = "completed"
        self.state = "completed"
        self.end = ts

    def fail(self, ts: datetime, reason: str) -> None:
        if not self.attempts:
            self.attempts.append(Attempt(start=self.start or ts))
        attempt = self.attempts[-1]
        attempt.end = ts
        attempt.state = "error"
        attempt.reason = reason
        self.state = "error"
        self.end = ts
        self.reason = reason

    def interrupt(self, ts: datetime, reason: str = "任务被中断") -> None:
        if self.attempts:
            attempt = self.attempts[-1]
            attempt.end = ts
            attempt.state = "error"
            attempt.reason = reason
        self.state = "pending"
        self.end = ts
        self.reason = reason

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "base_label": self.base_label,
            "display": self.display,
            "detail": self.detail,
            "expected": self.expected,
            "optional": self.optional,
            "state": self.state,
            "attempts": [item.to_dict() for item in self.attempts],
            "start": iso(self.start),
            "end": iso(self.end),
            "reason": self.reason,
            "skipped": self.skipped,
            "battle_started": self.battle_started,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskState":
        return cls(
            key=data.get("key", ""),
            base_label=data.get("base_label", ""),
            display=data.get("display", ""),
            detail=data.get("detail", ""),
            expected=bool(data.get("expected", True)),
            optional=bool(data.get("optional", False)),
            state=data.get("state", "pending"),
            attempts=[Attempt.from_dict(item) for item in data.get("attempts", [])],
            start=parse_iso(data.get("start")),
            end=parse_iso(data.get("end")),
            reason=data.get("reason", ""),
            skipped=bool(data.get("skipped", False)),
            battle_started=bool(data.get("battle_started", True)),
        )


@dataclass
class Run:
    slot_key: str
    slot_time: datetime
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    status: str = "running"
    tasks: List[TaskState] = field(default_factory=list)
    connection_failed: bool = False
    start_failed_reason: str = ""
    stopped: bool = False
    all_done: bool = False
    late: bool = False
    timed_out: bool = False
    interrupted_reason: str = ""
    last_activity: Optional[datetime] = None
    end_pending_since: Optional[datetime] = None
    idle_suspect_since: Optional[datetime] = None
    failure_screenshot: str = ""
    failure_times: List[datetime] = field(default_factory=list)
    sanity_start: str = ""
    sanity_end: str = ""
    last_event_ts: Optional[datetime] = None

    @classmethod
    def create(
        cls,
        slot_key: str,
        slot_time: datetime,
        expected: List[ExpectedTask],
        optional_labels: Optional[List[str]] = None,
        late: bool = False,
    ) -> "Run":
        optional_labels = optional_labels or []
        tasks = []
        for item in expected:
            optional = (
                item.display in optional_labels
                or item.base_label in optional_labels
                or item.key in optional_labels
            )
            tasks.append(
                TaskState(
                    key=item.key,
                    base_label=item.base_label,
                    display=item.display,
                    detail=item.detail,
                    expected=True,
                    optional=optional,
                )
            )
        return cls(slot_key=slot_key, slot_time=slot_time, tasks=tasks, late=late)

    def _any_task_started(self) -> bool:
        return any(item.attempts for item in self.tasks)

    def _pick_task_for_start(self, base_label: str) -> TaskState:
        pending = [
            item
            for item in self.tasks
            if item.expected and item.base_label == base_label and item.state == "pending"
        ]
        if pending:
            return pending[0]

        candidates = [item for item in self.tasks if item.base_label == base_label]
        if len(candidates) == 1:
            return candidates[0]
        errored = [item for item in candidates if item.state == "error"]
        if errored:
            return errored[-1]

        # 不在配置里的任务（例如手动开了集成战略）也记录，便于排查。
        extra = TaskState(
            key=base_label,
            base_label=base_label,
            display=base_label,
            expected=False,
        )
        self.tasks.append(extra)
        return extra

    def _start_task(self, label: str, ts: datetime) -> None:
        _, base_label = normalize_label(label)
        task = self._pick_task_for_start(base_label)
        task.begin(ts)
        self.end_pending_since = None
        self.connection_failed = False
        self.start_failed_reason = ""

    def _complete_task(self, label: str, ts: datetime) -> None:
        _, base_label = normalize_label(label)
        running = [
            item
            for item in self.tasks
            if item.base_label == base_label and item.state == "running"
        ]
        if not running:
            # "完成任务：访问好友" 这类子任务，没有对应的顶层实例，忽略。
            return
        running.sort(key=lambda item: item.start or ts)
        task = running[0]
        task.complete(ts)
        if task.key == "fight" and not task.battle_started:
            # MAA 把“理智不足、没打一场就退出”也上报为 TaskChainCompleted。
            # 这种空完成不能算成功，否则报告的完成数会虚高。
            task.fail(ts, NO_BATTLE_REASON)

    def _error_task(self, label: str, ts: datetime, reason: str) -> None:
        _, base_label = normalize_label(label)
        running = [
            item
            for item in self.tasks
            if item.base_label == base_label and item.state == "running"
        ]
        if not running:
            return
        running.sort(key=lambda item: item.start or ts)
        running[0].fail(ts, reason or UNKNOWN_REASON)
        self.failure_times.append(ts)

    def _tasks_for_entry(self, entry: str) -> List["TaskState"]:
        return [item for item in self.tasks if item.key == entry]

    def begin_entry(self, entry: str, ts: datetime) -> None:
        """按 entry 开始任务（MaaFramework 事件用，不依赖中文标签）。"""
        pending = [
            item for item in self._tasks_for_entry(entry) if item.state == "pending"
        ]
        if pending:
            task = pending[0]
        else:
            running = [
                item for item in self._tasks_for_entry(entry) if item.state == "running"
            ]
            task = running[0] if running else None
            if task is None:
                task = TaskState(
                    key=entry,
                    base_label=entry,
                    display=entry,
                    expected=False,
                )
                self.tasks.append(task)
        task.begin(ts)
        self.end_pending_since = None
        self.connection_failed = False
        self.start_failed_reason = ""

    def complete_entry(self, entry: str, ts: datetime) -> None:
        running = [
            item for item in self._tasks_for_entry(entry) if item.state == "running"
        ]
        if not running:
            return
        running.sort(key=lambda item: item.start or ts)
        running[0].complete(ts)

    def fail_entry(self, entry: str, ts: datetime, reason: str = "") -> None:
        running = [
            item for item in self._tasks_for_entry(entry) if item.state == "running"
        ]
        if not running:
            return
        running.sort(key=lambda item: item.start or ts)
        running[0].fail(ts, reason or UNKNOWN_REASON)
        self.failure_times.append(ts)

    def all_expected_done(self) -> bool:
        expected = [item for item in self.tasks if item.expected]
        return bool(expected) and all(
            item.state in ("completed", "error") for item in expected
        )

    def handle_event(self, event: GuiEvent, reason_finder: Optional[ReasonFinder] = None) -> None:
        ts = event.ts
        message = event.message
        if self.start_time is None:
            self.start_time = ts
        self.last_activity = ts
        self.last_event_ts = ts

        sanity_match = re.search(r"理智：(\d+)/(\d+)", message)
        if sanity_match:
            sanity = "%s/%s" % (sanity_match.group(1), sanity_match.group(2))
            if not self.sanity_start:
                self.sanity_start = sanity
            self.sanity_end = sanity

        if message.startswith("正在连接") or message.startswith("正在运行中"):
            return
        if message.startswith("开始行动"):
            # “开始行动1~6次，-126理智 理智：135/208” 这类 info 行是
            # 真正进入战斗的信号；只给当前正在跑的刷理智任务打标。
            for item in reversed(self.tasks):
                if item.key == "fight" and item.state == "running":
                    item.battle_started = True
                    break
            return
        if message.startswith("开始任务："):
            self._start_task(event_label(message, "开始任务："), ts)
            return
        if message.startswith("完成任务："):
            self._complete_task(event_label(message, "完成任务："), ts)
            return
        if message.startswith("任务出错："):
            label = event_label(message, "任务出错：")
            stage = ""
            if reason_finder:
                _, base_label = normalize_label(label)
                running = [
                    item
                    for item in self.tasks
                    if item.base_label == base_label and item.state == "running"
                ]
                if running:
                    running.sort(key=lambda item: item.start or ts)
                    stage = running[0].detail
            reason = reason_finder.find(ts, stage) if reason_finder else ""
            self._error_task(label, ts, reason)
            return
        if message.startswith("任务已全部完成"):
            # 当前版本的 GUI 不一定会为 CloseDown 单独打印“开始任务/完成任务”，
            # 但出现“任务已全部完成”时核心已经执行了关闭游戏。
            for task in self.tasks:
                if task.expected and task.key == "closedown" and task.state == "pending":
                    task.begin(ts)
                    task.complete(ts)
            self.all_done = True
            self.end_time = ts
            self.end_pending_since = ts
            return
        if message.strip().startswith("已停止"):
            # “任务已全部完成”之后 GUI 也会补一行“已停止”，那只是收尾，不是取消。
            if not self.all_done:
                self.stopped = True
                self.end_time = ts
                self.end_pending_since = ts
            return
        if "连接失败" in message and not self._any_task_started():
            self.connection_failed = True
            self.start_failed_reason = "连接模拟器失败"
            self.end_time = ts
            self.end_pending_since = ts
            return
        if "StartTasksFailed:" in message:
            code = message.split("StartTasksFailed:", 1)[1].strip()
            self.connection_failed = True
            if "connect" in code.lower():
                self.start_failed_reason = "连接模拟器失败"
            else:
                self.start_failed_reason = "启动任务失败（%s）" % code
            self.end_time = ts
            self.end_pending_since = ts
            return
        if "不支持此版本PlayCover" in message:
            self.connection_failed = True
            self.start_failed_reason = "不支持此版本 PlayCover"
            self.end_time = ts
            self.end_pending_since = ts
            return

    def classify(self) -> str:
        expected = [item for item in self.tasks if item.expected]
        observed = [item for item in self.tasks if not item.expected]

        if self.interrupted_reason:
            return "failed"
        if self.connection_failed and not any(
            item.state == "completed" for item in expected
        ):
            return "failed"
        if self.stopped:
            # MXU_KILLPROC 会让 MaaEnd 自己退出；已经跑过任务时按实际结果收尾，
            # 只有完全没开始/没有结果才叫 cancelled。
            progressed = any(
                item.state in ("completed", "error") for item in expected
            )
            if not progressed:
                return "cancelled"
        if self.timed_out:
            return "timeout"

        pool = expected or observed
        completed = [item for item in pool if item.state == "completed"]
        failed = [
            item
            for item in pool
            if item.state == "error" and (not item.expected or not item.optional)
        ]
        not_run = [item for item in expected if item.state == "pending"]
        running = [item for item in pool if item.state == "running"]

        if failed or not_run or running:
            return "partial" if completed else "failed"
        if completed:
            return "success"
        return "failed"

    def counts(self) -> Dict[str, int]:
        expected = [item for item in self.tasks if item.expected]
        return {
            "total": len(expected),
            "completed": len([item for item in expected if item.state == "completed"]),
            "failed": len(
                [
                    item
                    for item in expected
                    if item.state == "error" and not item.optional
                ]
            ),
            "not_run": len([item for item in expected if item.state == "pending"]),
            "optional_failed": len(
                [
                    item
                    for item in expected
                    if item.state == "error" and item.optional
                ]
            ),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slot_key": self.slot_key,
            "slot_time": iso(self.slot_time),
            "start_time": iso(self.start_time),
            "end_time": iso(self.end_time),
            "status": self.status,
            "tasks": [item.to_dict() for item in self.tasks],
            "connection_failed": self.connection_failed,
            "start_failed_reason": self.start_failed_reason,
            "stopped": self.stopped,
            "all_done": self.all_done,
            "late": self.late,
            "timed_out": self.timed_out,
            "interrupted_reason": self.interrupted_reason,
            "last_activity": iso(self.last_activity),
            "end_pending_since": iso(self.end_pending_since),
            "idle_suspect_since": iso(self.idle_suspect_since),
            "failure_screenshot": self.failure_screenshot,
            "failure_times": [iso(item) for item in self.failure_times],
            "sanity_start": self.sanity_start,
            "sanity_end": self.sanity_end,
            "last_event_ts": iso(self.last_event_ts),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Run":
        return cls(
            slot_key=data.get("slot_key", ""),
            slot_time=parse_iso(data.get("slot_time")) or datetime.now(),
            start_time=parse_iso(data.get("start_time")),
            end_time=parse_iso(data.get("end_time")),
            status=data.get("status", "running"),
            tasks=[TaskState.from_dict(item) for item in data.get("tasks", [])],
            connection_failed=bool(data.get("connection_failed", False)),
            start_failed_reason=data.get("start_failed_reason", ""),
            stopped=bool(data.get("stopped", False)),
            all_done=bool(data.get("all_done", False)),
            late=bool(data.get("late", False)),
            timed_out=bool(data.get("timed_out", False)),
            interrupted_reason=data.get("interrupted_reason", ""),
            last_activity=parse_iso(data.get("last_activity")),
            end_pending_since=parse_iso(data.get("end_pending_since")),
            idle_suspect_since=parse_iso(data.get("idle_suspect_since")),
            failure_screenshot=data.get("failure_screenshot", ""),
            failure_times=[
                item
                for item in (parse_iso(x) for x in data.get("failure_times", []))
                if item is not None
            ],
            sanity_start=data.get("sanity_start", ""),
            sanity_end=data.get("sanity_end", ""),
            last_event_ts=parse_iso(data.get("last_event_ts")),
        )


def build_report(
    run: Run,
    cfg: Dict[str, Any],
    project: Optional[str] = None,
    instance: str = "",
) -> Dict[str, Any]:
    status = run.status if run.status != "running" else run.classify()
    counts = run.counts()
    start = run.start_time or run.slot_time
    end = run.end_time or run.last_activity or start
    duration = int((end - start).total_seconds()) if end and start else 0

    tasks = []
    for item in run.tasks:
        duration_seconds = 0
        if item.start and item.end:
            duration_seconds = int((item.end - item.start).total_seconds())
        tasks.append(
            {
                "display": item.display,
                "state": item.state,
                "reason": item.reason,
                "duration_seconds": duration_seconds,
                "skipped": bool(getattr(item, "skipped", False)),
                "attempts": len(item.attempts),
                "expected": item.expected,
                "optional": item.optional,
                "had_error": item.had_error,
            }
        )

    failed_displays = [
        item["display"]
        for item in tasks
        if item["expected"]
        and item["state"] == "error"
        and not item["optional"]
    ]
    not_run_displays = [
        item["display"]
        for item in tasks
        if item["expected"] and item["state"] == "pending"
    ]
    retried_displays = [
        item["display"]
        for item in tasks
        if item["expected"] and item["state"] == "completed" and item["had_error"]
    ]

    project_name = PROJECT_NAMES.get(project or "maa", "MAA")
    return {
        "project": project or "",
        "project_name": project_name,
        "instance": instance,
        "slot_key": run.slot_key,
        "slot": run.slot_time.strftime("%H:%M"),
        "date": run.slot_time.strftime("%Y-%m-%d"),
        "status": status,
        "late": run.late,
        "start": start.strftime("%Y-%m-%d %H:%M:%S") if start else "",
        "end": end.strftime("%Y-%m-%d %H:%M:%S") if end else "",
        "start_clock": fmt_clock(start),
        "end_clock": fmt_clock(end),
        "duration_seconds": duration,
        "tasks": tasks,
        "counts": counts,
        "failed_displays": failed_displays,
        "not_run_displays": not_run_displays,
        "retried_displays": retried_displays,
        "start_failed_reason": run.start_failed_reason,
        "interrupted_reason": run.interrupted_reason,
        "timed_out": run.timed_out,
        "sanity": (
            "%s → %s" % (run.sanity_start, run.sanity_end)
            if run.sanity_start and run.sanity_end
            else (run.sanity_end or "")
        ),
        "failure_screenshot": run.failure_screenshot,
        "log_path": str(expand_path(cfg["maa"]["gui_log"])),
    }


def task_icon(item: Dict[str, Any]) -> str:
    if item.get("skipped"):
        return "⏭️"
    if item["state"] == "completed":
        return "⚠️" if item["had_error"] else "✅"
    if item["state"] == "error":
        return "❌"
    if item["state"] == "pending":
        return "⏭️"
    if item["state"] == "running":
        return "⏳"
    return "•"


def stage_closed_hint(report: Dict[str, Any]) -> str:
    """有任务因为关卡未开放失败时，返回给用户的处理建议。"""
    for item in report.get("tasks", []):
        if item.get("state") == "error" and item.get("reason") == STAGE_CLOSED_REASON:
            return STAGE_CLOSED_HINT
    return ""


def format_sanity(value: str) -> str:
    """把“125/208 → 0/208”补成有起止标签的文案。"""
    if " → " in value:
        start, end = value.split(" → ", 1)
        return "开始 %s → 结束 %s" % (start, end)
    return value


def optional_failed_displays(report: Dict[str, Any]) -> List[str]:
    return [
        item["display"]
        for item in report.get("tasks", [])
        if item.get("state") == "error" and item.get("optional")
    ]


def skipped_task_count(report: Dict[str, Any]) -> int:
    return sum(1 for item in report.get("tasks", []) if item.get("skipped"))


def report_to_text(report: Dict[str, Any]) -> str:
    icon, title, _ = STATUS_META.get(report["status"], ("•", report["status"], "grey"))
    name = report.get("project_name") or "MAA"
    instance = report.get("instance") or ""
    if instance:
        lines = ["%s %s · %s · %s %s" % (icon, name, instance, report["slot"], title)]
    else:
        lines = ["%s %s %s %s" % (icon, name, report["slot"], title)]
    lines.append(
        "运行时段：%s – %s（%s）"
        % (report["start_clock"], report["end_clock"], fmt_duration(report["duration_seconds"]))
    )
    counts = report["counts"]
    count_line = "任务：%d/%d 完成" % (counts["completed"], counts["total"])
    skipped = skipped_task_count(report)
    if skipped:
        count_line += "（含 %d 个跳过）" % skipped
    lines.append(count_line)
    for item in report["tasks"]:
        if not item["expected"] and item["state"] != "error":
            continue
        line = "%s %s" % (task_icon(item), item["display"])
        if item["state"] == "error":
            line += "：%s" % (item["reason"] or UNKNOWN_REASON)
        elif item["state"] == "pending":
            line += "：未执行"
        elif item["state"] == "running":
            line += "：未完成"
        elif item.get("skipped"):
            line += "　任务跳过"
        elif item["duration_seconds"] is not None:
            line += "　%s" % fmt_duration(item["duration_seconds"])
        lines.append(line)
    optional_failed = optional_failed_displays(report)
    if optional_failed:
        lines.append("可选任务失败：%s" % "、".join(optional_failed))
    if report.get("start_failed_reason"):
        lines.append("原因：%s" % report["start_failed_reason"])
    if report.get("interrupted_reason"):
        lines.append("中断：%s" % report["interrupted_reason"])
    if report.get("close_game_fallback") == "closed":
        lines.append("收尾：关闭游戏任务已完成，但游戏进程仍在，已兜底结束进程")
    elif report.get("close_game_fallback") == "failed":
        lines.append("收尾：兜底关闭游戏失败，游戏进程可能仍在运行")
    if report["sanity"]:
        lines.append("理智：%s" % format_sanity(report["sanity"]))
    hint = stage_closed_hint(report)
    if hint:
        lines.append("提示：%s" % hint)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 通知（飞书 / 通用 Webhook / Bark / 钉钉 / 企业微信）
# ---------------------------------------------------------------------------


class NotifyError(RuntimeError):
    pass


# 兼容旧代码/旧调用方
FeishuError = NotifyError


def get_notify(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """把新 notify 配置和旧 feishu 配置归一化。"""
    notify = cfg.get("notify") or {}
    feishu = cfg.get("feishu") or {}
    provider = str(notify.get("provider") or "feishu").strip().lower()
    aliases = {
        "lark": "feishu",
        "飞书": "feishu",
        "webhook": "generic",
        "通用": "generic",
        "bark": "bark",
        "dingtalk": "dingtalk",
        "钉钉": "dingtalk",
        "wecom": "wecom",
        "wechat": "wecom",
        "企业微信": "wecom",
    }
    provider = aliases.get(provider, provider)

    def pick(key: str, default: Any = "") -> Any:
        value = notify.get(key)
        if value not in (None, "", {}):
            return value
        return feishu.get(key, default)

    toggle_source = notify if any(
        key in notify
        for key in (
            "notify_on_success",
            "notify_on_partial",
            "notify_on_missed",
            "notify_on_update",
        )
    ) else feishu

    return {
        "provider": provider,
        "webhook": str(pick("webhook") or "").strip(),
        "secret": str(pick("secret") or "").strip(),
        "keyword": str(pick("keyword") or "MAA").strip(),
        "headers": pick("headers", {}) if isinstance(pick("headers", {}), dict) else {},
        "body_template": str(notify.get("body_template") or ""),
        "notify_on_success": bool(toggle_source.get("notify_on_success", True)),
        "notify_on_partial": bool(toggle_source.get("notify_on_partial", True)),
        "notify_on_missed": bool(toggle_source.get("notify_on_missed", True)),
        "notify_on_update": bool(toggle_source.get("notify_on_update", True)),
    }


def notify_configured(cfg: Dict[str, Any]) -> bool:
    webhook = get_notify(cfg)["webhook"]
    return bool(webhook) and "REPLACE_ME" not in webhook


# 兼容旧名字
def feishu_configured(cfg: Dict[str, Any]) -> bool:
    return notify_configured(cfg)


def report_headline(report: Dict[str, Any]) -> str:
    icon, title_text, _ = STATUS_META.get(
        report["status"], ("•", report["status"], "grey")
    )
    name = report.get("project_name") or "MAA"
    instance = report.get("instance") or ""
    if instance:
        title = "%s %s · %s · %s %s" % (
            icon,
            name,
            instance,
            report["slot"],
            title_text,
        )
    else:
        title = "%s %s %s %s" % (icon, name, report["slot"], title_text)
    if report.get("late"):
        title += "（补跑）"
    return title


def build_text_report(report: Dict[str, Any]) -> str:
    return report_to_text(report)


def update_to_text(update: UpdateEvent, cfg: Optional[Dict[str, Any]] = None) -> str:
    lines = ["🔔 %s" % update.title]
    if update.version:
        lines.append("版本：%s" % update.version)
    lines.append("时间：%s" % update.ts.strftime("%Y-%m-%d %H:%M:%S"))
    if update.kind == "resource":
        lines.append("说明：MAA 已检测到新的资源版本，建议打开 MAA 更新资源。")
    elif update.requires_restart:
        lines.append("说明：MAA 已有新版本，需要重启 MAA 才能应用更新。")
    else:
        lines.append("说明：MAA 已有新版本，建议打开 MAA 检查更新。")
    if update.requires_restart:
        lines.append(
            "处理：空闲时会自动重启 MAA。"
            if auto_restart_maa_enabled(cfg)
            else "处理：可在 MaaNotify 设置里开启「更新后自动重启 MAA」。"
        )
    lines.append("日志：%s" % update.source)
    return "\n".join(lines)


def auto_restart_maa_enabled(cfg: Optional[Dict[str, Any]]) -> bool:
    if not cfg:
        return False
    return bool((cfg.get("policy") or {}).get("auto_restart_maa_on_update", False))


def build_update_payload(update: UpdateEvent, cfg: Dict[str, Any]) -> Dict[str, Any]:
    """构建更新提醒消息体，复用当前消息机器人配置。"""
    notify = get_notify(cfg)
    provider = notify["provider"]
    title = "🔔 %s" % update.title
    text = update_to_text(update, cfg)

    if provider == "feishu":
        template = "blue" if update.kind == "resource" else "purple"
        keyword = str(notify["keyword"] or "").strip()
        content = "\n".join(
            [
                "**类型**：%s" % ("资源更新" if update.kind == "resource" else "版本更新"),
                "**版本**：%s" % (update.version or "未识别"),
                "**检测时间**：%s" % update.ts.strftime("%Y-%m-%d %H:%M:%S"),
                "",
                update.detail,
            ]
        )
        if update.requires_restart:
            if auto_restart_maa_enabled(cfg):
                content += "\n\n**重启**：空闲时会自动重启 MAA 应用更新。"
            else:
                content += (
                    "\n\n**重启**：需要重启 MAA 才能应用更新；"
                    "可在设置里开启「更新后自动重启 MAA」。"
                )
        if keyword and keyword not in content and keyword not in title:
            content += "\n\n" + keyword

        note = "%s 监控 · %s" % (
            PROJECT_NAMES.get(update.project, "MAA"),
            datetime.now().strftime("%Y-%m-%d %H:%M"),
        )
        return {
            "msg_type": "interactive",
            "card": {
                "config": {"wide_screen_mode": True},
                "header": {
                    "template": template,
                    "title": {"tag": "plain_text", "content": title},
                },
                "elements": [
                    {"tag": "div", "text": {"tag": "lark_md", "content": content}},
                    {"tag": "hr"},
                    {
                        "tag": "note",
                        "elements": [{"tag": "plain_text", "content": note}],
                    },
                ],
            },
        }

    if provider == "bark":
        return {
            "title": title,
            "body": text,
            "group": PROJECT_NAMES.get(update.project, "MAA"),
        }

    if provider == "dingtalk":
        return {
            "msgtype": "markdown",
            "markdown": {"title": title, "text": text},
        }

    if provider == "wecom":
        return {"msgtype": "markdown", "markdown": {"content": text}}

    template = str(notify.get("body_template") or "").strip()
    if template:
        rendered = (
            template.replace("{{title}}", json.dumps(title, ensure_ascii=False)[1:-1])
            .replace("{{content}}", json.dumps(text, ensure_ascii=False)[1:-1])
            .replace("{{status}}", "update")
            .replace("{{slot}}", update.ts.strftime("%H:%M"))
            .replace("{{report_json}}", json.dumps(update.to_dict(), ensure_ascii=False))
        )
        try:
            parsed = json.loads(rendered)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            log.warning("notify.body_template 不是合法 JSON，回退到默认 JSON")

    return {
        "title": title,
        "content": text,
        "status": "update",
        "kind": update.kind,
        "version": update.version,
        "date": update.ts.strftime("%Y-%m-%d"),
        "update": update.to_dict(),
    }


def build_feishu_payload(report: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """构建当前 provider 的消息体（函数名保留以兼容旧调用）。"""
    notify = get_notify(cfg)
    provider = notify["provider"]
    title = report_headline(report)
    text = build_text_report(report)

    if provider == "feishu":
        icon, title_text, template = STATUS_META.get(
            report["status"], ("•", report["status"], "grey")
        )
        keyword = str(notify["keyword"] or "").strip()

        if report["status"] == "missed":
            missed = report.get("missed_body") or "没有检测到 MAA 运行日志。"
            content = "**计划时间**：%s\n**原因**：%s" % (report["slot"], missed)
        else:
            lines = [
                "**运行时段**：%s – %s（%s）"
                % (
                    report["start_clock"],
                    report["end_clock"],
                    fmt_duration(report["duration_seconds"]),
                ),
                "**任务**：%d/%d 完成"
                % (report["counts"]["completed"], report["counts"]["total"])
                + (
                    "（含 %d 个跳过）" % skipped_task_count(report)
                    if skipped_task_count(report)
                    else ""
                ),
                "",
            ]
            for item in report["tasks"]:
                if not item["expected"] and item["state"] != "error":
                    continue
                line = "%s %s" % (task_icon(item), item["display"])
                if item["state"] == "error":
                    line += "：%s" % (item["reason"] or UNKNOWN_REASON)
                elif item["state"] == "pending":
                    line += "：未执行"
                elif item["state"] == "running":
                    line += "：未完成"
                elif item.get("skipped"):
                    line += "　任务跳过"
                elif item["duration_seconds"] is not None:
                    line += "　%s" % fmt_duration(item["duration_seconds"])
                lines.append(line)

            optional_failed = optional_failed_displays(report)
            if optional_failed:
                lines.append("**可选任务失败**：%s" % "、".join(optional_failed))
            hint = stage_closed_hint(report)
            if hint:
                lines.append("")
                lines.append("**提示**：%s" % hint)
            if report.get("retried_displays"):
                lines.append("**重试后成功**：%s" % "、".join(report["retried_displays"]))
            if report.get("start_failed_reason"):
                lines.append("**原因**：%s" % report["start_failed_reason"])
            if report.get("interrupted_reason"):
                lines.append("**中断**：%s" % report["interrupted_reason"])
            if report.get("timed_out"):
                lines.append("**超时**：运行超过限制仍未结束")
            if report.get("close_game_fallback") == "closed":
                lines.append("**收尾**：关闭游戏任务已完成，但游戏进程仍在，已兜底结束进程")
            elif report.get("close_game_fallback") == "failed":
                lines.append("**收尾**：兜底关闭游戏失败，游戏进程可能仍在运行")
            if report.get("sanity"):
                lines.append("**理智**：%s" % format_sanity(report["sanity"]))
            if report.get("failure_screenshot"):
                lines.append("**失败截图**：%s" % report["failure_screenshot"])
            content = "\n".join(lines)

        if keyword and keyword not in content and keyword not in title:
            content += "\n\n" + keyword

        note = "%s 监控 · %s" % (
            report.get("project_name") or "MAA",
            datetime.now().strftime("%Y-%m-%d %H:%M"),
        )
        if report.get("log_path"):
            note += " · " + report["log_path"]

        return {
            "msg_type": "interactive",
            "card": {
                "config": {"wide_screen_mode": True},
                "header": {
                    "template": template,
                    "title": {"tag": "plain_text", "content": title},
                },
                "elements": [
                    {"tag": "div", "text": {"tag": "lark_md", "content": content}},
                    {"tag": "hr"},
                    {
                        "tag": "note",
                        "elements": [{"tag": "plain_text", "content": note}],
                    },
                ],
            },
        }

    if provider == "bark":
        return {"title": title, "body": text, "group": "MAA"}

    if provider == "dingtalk":
        return {
            "msgtype": "markdown",
            "markdown": {"title": title, "text": text},
        }

    if provider == "wecom":
        return {"msgtype": "markdown", "markdown": {"content": text}}

    # generic：默认 JSON，可用 body_template 自定义
    template = str(notify.get("body_template") or "").strip()
    if template:
        rendered = (
            template.replace("{{title}}", json.dumps(title, ensure_ascii=False)[1:-1])
            .replace("{{content}}", json.dumps(text, ensure_ascii=False)[1:-1])
            .replace("{{status}}", report["status"])
            .replace("{{slot}}", report["slot"])
            .replace("{{report_json}}", json.dumps(report, ensure_ascii=False))
        )
        try:
            parsed = json.loads(rendered)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            log.warning("notify.body_template 不是合法 JSON，回退到默认 JSON")

    return {
        "title": title,
        "content": text,
        "status": report["status"],
        "slot": report["slot"],
        "date": report["date"],
        "project": report.get("project") or "maa",
        "project_name": report.get("project_name") or "MAA",
        "instance": report.get("instance") or "",
        "report": report,
    }


def send_notification(
    payload: Dict[str, Any], cfg: Dict[str, Any], dry_run: bool = False
) -> bool:
    notify = get_notify(cfg)
    provider = notify["provider"]
    webhook = notify["webhook"]
    if dry_run:
        log.info("dry-run 消息 payload：%s", json.dumps(payload, ensure_ascii=False))
        return True
    if not webhook or "REPLACE_ME" in webhook:
        raise NotifyError("尚未配置消息机器人 Webhook，请编辑 config.json 的 notify.webhook")
    if not webhook.startswith("https://") and not webhook.startswith("http://"):
        raise NotifyError("Webhook 格式不正确")

    body = copy.deepcopy(payload)
    secret = notify["secret"]
    headers = {"Content-Type": "application/json; charset=utf-8"}
    headers.update(notify["headers"])

    if provider == "feishu" and secret:
        timestamp = str(int(time.time()))
        string_to_sign = "%s\n%s" % (timestamp, secret)
        digest = hmac.new(
            string_to_sign.encode("utf-8"), digestmod=hashlib.sha256
        ).digest()
        body["timestamp"] = timestamp
        body["sign"] = base64.b64encode(digest).decode("utf-8")

    if provider == "bark":
        parsed = urllib.parse.urlparse(webhook)
        path = parsed.path.rstrip("/")
        if path.endswith("/push"):
            if not secret:
                raise NotifyError("Bark 使用 /push 地址时，请把 device key 填到 secret")
            body["device_key"] = secret
        else:
            key = path.split("/")[-1] if path else ""
            if not key:
                raise NotifyError("Bark Webhook 应包含 device key")
            body["device_key"] = key
            webhook = urllib.parse.urlunparse(
                (parsed.scheme, parsed.netloc, "/push", "", "", "")
            )

    if provider == "dingtalk" and secret:
        timestamp = str(int(time.time() * 1000))
        string_to_sign = "%s\n%s" % (timestamp, secret)
        digest = hmac.new(
            secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            digestmod=hashlib.sha256,
        ).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(digest).decode("utf-8"))
        webhook += ("&" if "?" in webhook else "?") + "timestamp=%s&sign=%s" % (
            timestamp,
            sign,
        )

    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    last_error: Optional[Exception] = None
    for attempt in range(1, 4):
        try:
            request = urllib.request.Request(
                webhook, data=data, headers=headers, method="POST"
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                raw = response.read().decode("utf-8", errors="replace")
            try:
                result = json.loads(raw) if raw.strip() else {}
            except ValueError:
                result = {}
            code = result.get(
                "code", result.get("errcode", result.get("StatusCode", 0))
            )
            try:
                code = int(code) if code is not None else 0
            except (TypeError, ValueError):
                pass
            if code not in (0, 200, None):
                raise NotifyError(
                    "%s 返回错误 code=%s msg=%s"
                    % (
                        provider,
                        code,
                        result.get("msg", result.get("errmsg", raw[:200])),
                    )
                )
            log.info("消息推送成功（%s）", provider)
            return True
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            log.warning("消息推送失败（第 %d/3 次）：%s", attempt, exc)
            if attempt < 3:
                time.sleep(2 if attempt == 1 else 5)
    raise NotifyError("消息推送失败：%s" % last_error)


# 兼容旧函数名
def send_feishu(payload: Dict[str, Any], cfg: Dict[str, Any], dry_run: bool = False) -> bool:
    return send_notification(payload, cfg, dry_run=dry_run)


# ---------------------------------------------------------------------------
# 状态持久化
# ---------------------------------------------------------------------------


def default_state(now: datetime) -> Dict[str, Any]:
    return {
        "version": 1,
        "installed_at": iso(now),
        "gui_offset": 0,
        "gui_ident": None,
        "handled_slots": {},
        "handled_updates": {},
        "active": None,
        "pending": [],
        "last_run": None,
        "last_update": None,
        "maa_app_version": "",
        "instance": "",
    }


def load_state(path: Path, now: datetime) -> Dict[str, Any]:
    if not path.exists():
        return default_state(now)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        log.warning("state.json 读取失败，使用新状态：%s", exc)
        return default_state(now)
    base = default_state(now)
    base.update(data if isinstance(data, dict) else {})
    return base


def save_state(path: Path, state: Dict[str, Any], run: Optional[Run], tail: GuiTail) -> None:
    state["active"] = run.to_dict() if run else None
    state["gui_offset"] = tail.offset
    state["gui_ident"] = list(tail.ident) if tail.ident else None
    write_json_atomic(path, state)


def append_history(report: Dict[str, Any]) -> None:
    try:
        HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        with HISTORY_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(report, ensure_ascii=False) + "\n")
    except OSError as exc:
        log.warning("写入历史失败：%s", exc)


# ---------------------------------------------------------------------------
# 监控主循环
# ---------------------------------------------------------------------------


class Watcher:
    project = "maa"
    random_marker_key = "random_schedule_written"

    def __init__(self, cfg: Dict[str, Any], config_path: Path, dry_run: bool = False):
        self.cfg = cfg
        self.config_path = config_path
        self.feishu_ready = feishu_configured(cfg)
        self.dry_run = dry_run or bool(cfg.get("runtime", {}).get("dry_run"))
        self.expected = load_expected_tasks(cfg)
        self.state_path = STATE_PATH
        self.state = load_state(self.state_path, datetime.now())
        self.installed_at = parse_iso(self.state.get("installed_at")) or datetime.now()
        self.base_schedule = maa_base_schedule(cfg, self.state)
        self.schedule = apply_random_launch(
            self.base_schedule,
            datetime.now().strftime("%Y-%m-%d"),
            self.project,
            random_launch_enabled(cfg, self.project),
        )
        self.tail = GuiTail(expand_path(cfg["maa"]["gui_log"]))
        self.asst_tail = GuiTail(expand_path(cfg["maa"]["asst_log"]))
        self.maa_version = str(self.state.get("maa_app_version") or "")
        self.reason_finder = ReasonFinder(cfg)
        self.access_ok, self.access_path, self.access_error = check_maa_access(cfg)
        self.last_access_check = 0.0
        self.active: Optional[Run] = None
        self.last_process_check: Optional[datetime] = None
        self.maa_running: Optional[bool] = None
        self.last_save = 0.0
        self.last_schedule_refresh: Optional[datetime] = None
        self.last_pending_flush = 0.0
        self.pending_quit_at: Optional[datetime] = parse_iso(
            self.state.get("pending_quit_at")
        )
        self.pending_quit_slot: str = str(self.state.get("pending_quit_slot") or "")
        self.pending_restart_at: Optional[datetime] = parse_iso(
            self.state.get("pending_restart_at")
        )
        self.pending_restart_version: str = str(
            self.state.get("pending_restart_version") or ""
        )
        self.last_auto_check = 0.0
        self.last_random_write_check = 0.0
        self.keeper = KeepAwake()
        self.last_wake_attempt = 0.0
        self.awake_until: Optional[datetime] = None
        self.awake_capped = False
        self.prestart_woken: set = set()
        self.poststart_activated: set = set()
        self._stop = False

    # -- 生命周期 ----------------------------------------------------------

    def _save_state(self, run: Optional[Run] = None, tail: Optional[GuiTail] = None) -> None:
        save_state(
            getattr(self, "state_path", None) or STATE_PATH,
            self.state,
            run if run is not None else self.active,
            tail or getattr(self, "tail", None),
        )

    def shutdown(self) -> None:
        self.keeper.stop()
        self._save_state()

    def setup(self) -> None:
        APP_SUPPORT.mkdir(parents=True, exist_ok=True)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        if not self.access_ok:
            log.error("无法读取 MAA 容器：%s (%s)", self.access_path, self.access_error)
            log.error(access_help_text())
        now = datetime.now()
        if not self.state_path.exists():
            self.state = default_state(now)
            self.installed_at = now
            self._mark_past_slots_ignored(now)
            self._sync_schedule_times(now)
            self.tail.seek_end()
            self.asst_tail.seek_end()
            self._init_maa_version(now)
            self._save_state(None)
            log.info("首次启动，已跳过今天此前的时段")
            return

        active_data = self.state.get("active")
        if active_data:
            try:
                self.active = Run.from_dict(active_data)
                self.tail.offset = int(self.state.get("gui_offset") or 0)
                ident = self.state.get("gui_ident")
                if isinstance(ident, list) and len(ident) == 2:
                    self.tail.ident = (int(ident[0]), int(ident[1]))
                log.info("恢复未完成的运行：%s", self.active.slot_key)
            except Exception as exc:  # noqa: BLE001
                log.warning("恢复 active 失败：%s", exc)
                self.active = None

        if self.active is None:
            self.active = self._bootstrap_active(now)
        if self.active is None:
            self.tail.seek_end()
        else:
            log.info("从日志接管运行中的任务：%s", self.active.slot_key)
        self.asst_tail.seek_end()
        self._init_maa_version(now)
        self._sync_schedule_times(now)
        self._save_state()

    def _init_maa_version(self, now: datetime) -> None:
        """记录 MAA 版本基线；跨版本升级时补发一次更新提醒。"""
        current = read_maa_version(self.cfg)
        previous = str(self.state.get("maa_app_version") or "")
        if not current:
            self.maa_version = previous
            return
        self.maa_version = current
        if not previous:
            self.state["maa_app_version"] = current
            return
        if current == previous:
            return

        self.state["maa_app_version"] = current
        update = UpdateEvent(
            kind="app",
            version=current,
            detail="MAA 已从 %s 更新到 %s" % (previous, current),
            ts=now,
            source="asst.log: Version %s" % current,
        )
        self._handle_update(update, now)

    def _mark_past_slots_ignored(self, now: datetime) -> None:
        handled = self.state.setdefault("handled_slots", {})
        for hour, minute in self.schedule:
            slot = datetime(now.year, now.month, now.day, hour, minute)
            if slot + timedelta(minutes=self._grace()) < now:
                handled[slot.strftime("%Y-%m-%dT%H:%M")] = "ignored"

    def _sync_schedule_times(self, now: datetime) -> None:
        """记录当前定时；新增且今天已经过去的时段直接标记忽略。

        改设置后 watcher 会重启，新加的时间如果今天已经过点，
        ``_check_missed`` 会把它当成“漏跑”立刻推送一条未完成卡片。
        这类时段在改动之前并不存在，不可能漏跑，直接标成 ignored。
        """
        current = ["%02d:%02d" % (hour, minute) for hour, minute in self.schedule]
        previous = self.state.get("schedule_times")
        if previous is None or not isinstance(previous, list):
            self.state["schedule_times"] = current
            return
        previous = [str(item) for item in previous]
        if previous == current:
            return
        handled = self.state.setdefault("handled_slots", {})
        skipped = []
        for item in current:
            if item in previous:
                continue
            hour, minute = (int(part) for part in item.split(":"))
            slot = datetime(now.year, now.month, now.day, hour, minute)
            if slot < now:
                key = slot.strftime("%Y-%m-%dT%H:%M")
                handled[key] = "ignored"
                skipped.append(item)
        self.state["schedule_times"] = current
        if skipped:
            log.info(
                "定时已更新：%s → %s；今天已过的新增时段 %s 直接忽略",
                "、".join(previous),
                "、".join(current),
                "、".join(skipped),
            )
        else:
            log.info("定时已更新：%s → %s", "、".join(previous), "、".join(current))

    def _bootstrap_active(self, now: datetime) -> Optional[Run]:
        lines = read_all_lines(expand_path(self.cfg["maa"]["gui_log"]))
        events = [event for event in (parse_gui_line(line) for line in lines) if event]
        if not events:
            return None

        start_index = None
        for index, event in enumerate(events):
            if event.message.startswith("开始任务：") or event.message.startswith("正在连接"):
                start_index = index
        if start_index is None:
            return None

        for event in events[start_index + 1 :]:
            if (
                event.message.startswith("任务已全部完成")
                or event.message.strip().startswith("已停止")
                or "StartTasksFailed:" in event.message
            ):
                return None

        first = events[start_index].ts
        if first < self.installed_at:
            return None
        slot_info = self._slot_for_event(first)
        if not slot_info:
            return None
        slot_time, slot_key, late = slot_info
        run = Run.create(
            slot_key,
            slot_time,
            self.expected,
            self._optional_labels(),
            late=late,
        )
        run.start_time = first
        for event in events[start_index:]:
            run.handle_event(event, self.reason_finder)
        if run.end_pending_since:
            return None
        if now - (run.last_activity or first) > timedelta(minutes=self._hard_timeout()):
            return None
        return run

    def stop(self, *_args: Any) -> None:
        self._stop = True

    def run_forever(self) -> None:
        self.setup()
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        log.info(
            "开始监控：定时 %s，配置文件 %s，dry_run=%s，auto_start=%s，auto_quit=%s%s",
            ", ".join("%02d:%02d" % item for item in self.schedule),
            self.config_path,
            self.dry_run,
            bool(self.cfg["policy"].get("auto_start_maa", False)),
            bool(self.cfg["policy"].get("auto_quit_maa", False)),
            "" if self.feishu_ready else "（未配置消息机器人 Webhook，仅写日志）",
        )
        while not self._stop:
            try:
                self.tick(datetime.now())
            except Exception:  # noqa: BLE001
                log.exception("主循环异常")
            time.sleep(max(1, int(self.cfg["policy"].get("poll_seconds", 2))))
        log.info("收到退出信号，已停止")
        self.shutdown()

    # -- 策略参数 ----------------------------------------------------------

    def _grace(self) -> int:
        return int(self.cfg["policy"].get("grace_minutes", 30))

    def _idle_timeout(self) -> int:
        return int(self.cfg["policy"].get("idle_timeout_minutes", 15))

    def _hard_timeout(self) -> int:
        return int(self.cfg["policy"].get("hard_timeout_minutes", 180))

    def _optional_labels(self) -> List[str]:
        labels = self.cfg["policy"].get("optional_tasks") or []
        return [str(item) for item in labels]

    def _auto_start_lead(self) -> int:
        return int(self.cfg["policy"].get("auto_start_lead_minutes", 5))

    def _auto_quit_delay(self) -> int:
        return int(self.cfg["policy"].get("auto_quit_delay_seconds", 60))

    def _auto_controls_enabled(self) -> bool:
        # dry-run 阶段不实际启停 MAA，避免影响现有监控。
        return not self.dry_run

    # -- 屏幕唤醒 ----------------------------------------------------------

    def _wake_enabled(self) -> bool:
        return bool(self.cfg["policy"].get("wake_screen", True))

    def _wake_lead(self) -> int:
        return int(self.cfg["policy"].get("wake_lead_seconds", 60))

    def _keep_awake_enabled(self) -> bool:
        return bool(self.cfg["policy"].get("keep_awake", True))

    def _keep_awake_max(self) -> int:
        return int(self.cfg["policy"].get("keep_awake_max_minutes", 240))

    def _activate_target(self) -> None:
        """把前台应用带到最前；MAA 不需要，MaaEnd 重写。"""
        return

    def _wake_before_slot(self, now: datetime) -> None:
        """任务开始前几秒再唤醒一次，避免定时器恰好落在睡眠/锁屏之后。"""
        prestart = int(self.cfg["policy"].get("wake_prestart_seconds", 10))
        if prestart <= 0:
            return
        for hour, minute in self.schedule:
            slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            delta = (slot - now).total_seconds()
            if 0 <= delta <= prestart:
                key = slot.strftime("%Y-%m-%dT%H:%M")
                if key in self.prestart_woken:
                    return
                self.prestart_woken.add(key)
                if len(self.prestart_woken) > 20:
                    self.prestart_woken = set(sorted(self.prestart_woken)[-20:])
                state = screen_state()
                if state.get("locked"):
                    log.warning("任务前检测到锁屏，应用内定时可能不会触发（%s）", key)
                elif state.get("awake") is False:
                    log.info("任务前显示器处于睡眠（%s）", key)
                if wake_display():
                    log.info("任务前 %d 秒再次唤醒屏幕（%s）", prestart, key)
                else:
                    log.warning("任务前再次唤醒屏幕失败（%s）", key)
                self._activate_target()
                if self._keep_awake_enabled():
                    self.keeper.start()
                return

    def _slot_wake_done(self, key: str) -> bool:
        """这次运行是否已经有最终结果（推送成功/忽略/待补发/dry-run）。"""
        status = (self.state.get("handled_slots") or {}).get(key)
        return str(status or "") in ("sent", "ignored", "pending", "dry_run")

    def _retry_after_slot(self, now: datetime) -> None:
        """到点后仍没检测到运行，再唤醒并激活一次目标窗口。"""
        if self.active is not None:
            return
        for hour, minute in self.schedule:
            slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            delta = (now - slot).total_seconds()
            if 5 <= delta <= 90:
                key = slot.strftime("%Y-%m-%dT%H:%M")
                if key in self.poststart_activated:
                    return
                self.poststart_activated.add(key)
                if len(self.poststart_activated) > 20:
                    self.poststart_activated = set(
                        sorted(self.poststart_activated)[-20:]
                    )
                if (screen_state() or {}).get("locked"):
                    log.warning("到点时仍处于锁屏，无法自动解锁（%s）", key)
                log.warning(
                    "到点后仍未检测到终末地运行，再次唤醒屏幕（%s）", key
                )
                wake_display()
                self._activate_target()
                return

    def _check_wake(self, now: datetime) -> None:
        """定时窗口内唤醒显示器，并在运行期间持续保持唤醒。

        旧实现把保活截止时间取成 ``min(定时窗口结束, 保活上限)``，窗口一结束
        （默认 ``slot + grace_minutes``，比实际运行短）就会释放 caffeinate，
        长任务的后半程直接黑屏。现在窗口只决定“是否开始保活”，只要还有
        ``self.active`` 运行，就保活到运行结束或真正达到 ``keep_awake_max_minutes``。
        """
        if not self._wake_enabled():
            if self.keeper.active:
                log.info("已关闭屏幕唤醒，释放防睡眠")
                self.keeper.stop()
            self.awake_until = None
            self.awake_capped = False
            return

        self._wake_before_slot(now)
        self._retry_after_slot(now)

        window = wake_window_for(self.schedule, now, self._wake_lead(), self._grace())
        if window is not None:
            window_key = window[1]
            # 运行已经结束（或本 slot 已判定漏跑/忽略）就释放，
            # 不要为了 grace 窗口把屏幕多占半小时。
            if self.active is None and self._slot_wake_done(window_key):
                window_key = ""
        elif self.active is not None:
            window_key = "active-run"
        else:
            window_key = ""

        if not window_key:
            if self.keeper.active:
                log.info("定时窗口内已无进行中的运行，释放防睡眠")
                self.keeper.stop()
            self.awake_until = None
            self.awake_capped = False
            return

        # 保活上限从第一次进入窗口/运行时开始算，不随窗口→运行切换而重置。
        if self.awake_until is None:
            self.awake_until = now + timedelta(minutes=max(1, self._keep_awake_max()))

        if now >= self.awake_until:
            if not self.awake_capped:
                log.warning(
                    "保持唤醒达到上限（%s 分钟），已释放",
                    self._keep_awake_max(),
                )
                self.awake_capped = True
                self.keeper.stop()
            return

        if now.timestamp() - self.last_wake_attempt >= 30:
            self.last_wake_attempt = now.timestamp()
            state = screen_state()
            if state.get("awake") is False:
                if wake_display():
                    log.info("已唤醒显示器（%s）", window_key)
                else:
                    log.warning("唤醒显示器失败（%s）", window_key)

        if self._keep_awake_enabled() and not self.keeper.active:
            self.keeper.start()

    # -- 定时与 slot -------------------------------------------------------

    def _refresh_schedule(self, now: datetime) -> None:
        if self.last_schedule_refresh and now - self.last_schedule_refresh < timedelta(
            minutes=10
        ):
            return
        self.last_schedule_refresh = now
        try:
            if self._random_launch_enabled():
                configured = parse_schedule_times(
                    self.cfg["maa"].get("schedule_times") or []
                )
                if configured:
                    self.state["random_base_schedule"] = [
                        "%02d:%02d" % item for item in configured
                    ]
                elif not self.state.get("random_base_schedule"):
                    raw = read_schedule(self.cfg)
                    self.state["random_base_schedule"] = [
                        "%02d:%02d" % item for item in raw
                    ]
            self.base_schedule = maa_base_schedule(self.cfg, self.state)
        except Exception as exc:  # noqa: BLE001
            log.warning("刷新定时失败：%s", exc)
        self._update_effective_schedule(now)

    def _random_launch_enabled(self) -> bool:
        return random_launch_enabled(self.cfg, self.project)

    def _random_uses_stored_schedule(self) -> bool:
        """实际触发时刻是否由目标应用里已存储的定时决定。"""
        return True

    def _update_effective_schedule(self, now: datetime) -> None:
        """按当日日期/开关计算生效定时；日期切换时自动重掷。

        MAA（及 MaaEnd launch）的触发时刻以目标应用里实际存储的定时为准：
        当日随机值还没写进去时，沿用上次写入值监控，避免误报漏跑。
        """
        enabled = self._random_launch_enabled()
        effective = apply_random_launch(
            self.base_schedule, now.strftime("%Y-%m-%d"), self.project, enabled
        )
        # 只要目标应用里还存着随机值（含关闭开关后尚未写回基准的窗口），
        # 监控就跟随已存储值，避免触发时刻与监控时段错位导致误报。
        if self._random_uses_stored_schedule():
            marker = self.state.get(self.random_marker_key) or {}
            stored = parse_schedule_times(marker.get("slots") or [])
            if marker.get("enabled") and stored and not marker.get("dry_run"):
                effective = stored
        self.schedule = effective
        self._sync_schedule_times(now)

    def _check_random_schedule_write(self, now: datetime) -> None:
        """随机拉起：MAA 空闲时把当日随机定时写进 MAA；关闭开关后恢复基准。

        MAA 正在运行时不写（避免打断任务），每 5 分钟重试一次；
        dry-run 只记日志。写入复用 write_maa_schedule 的备份/校验/回滚。
        """
        enabled = self._random_launch_enabled()
        marker = self.state.get(self.random_marker_key) or {}
        if not enabled and not marker.get("enabled"):
            return
        if not enabled and marker.get("dry_run"):
            # dry-run 从未真正写入，关闭开关时只清标记，不动 MAA 配置
            self.state.pop(self.random_marker_key, None)
            self.state.pop("random_base_schedule", None)
            self._save_state()
            return
        if enabled:
            target = apply_random_launch(
                self.base_schedule, now.strftime("%Y-%m-%d"), self.project, True
            )
        else:
            target = self.base_schedule
        if not target:
            return
        times = ["%02d:%02d" % item for item in target]
        if (
            marker.get("enabled") == enabled
            and marker.get("slots") == times
            and not marker.get("dry_run")
        ):
            return
        if now.timestamp() - self.last_random_write_check < 300:
            return
        self.last_random_write_check = now.timestamp()
        if self._maa_running() is not False:
            log.info("MAA 正在运行，随机定时稍后写入（%s）", "、".join(times))
            return
        if self.dry_run:
            log.info("dry-run 随机定时写入：%s", "、".join(times))
            self.state[self.random_marker_key] = {
                "enabled": enabled,
                "slots": times,
                "dry_run": True,
            }
            return
        try:
            write_maa_schedule(self.cfg, target, restart=False, require_idle=True)
        except Exception as exc:  # noqa: BLE001
            log.warning("随机定时写入失败，稍后重试：%s", exc)
            return
        self.state[self.random_marker_key] = {
            "enabled": enabled,
            "slots": times,
            "date": now.strftime("%Y-%m-%d"),
        }
        if not enabled:
            self.state.pop("random_base_schedule", None)
        self._save_state()
        log.info(
            "随机拉起：已%s MAA 定时 %s",
            "写入" if enabled else "恢复",
            "、".join(times),
        )

    def _slot_for_event(
        self, ts: datetime
    ) -> Optional[Tuple[datetime, str, bool]]:
        # 多个定时点（尤其随机后可能彼此靠近）时，取距离事件最近且
        # 未处理过的 slot，避免运行被匹配到错误的时段。
        best: Optional[Tuple[float, datetime, str, bool]] = None
        for hour, minute in self.schedule:
            slot = datetime(ts.year, ts.month, ts.day, hour, minute)
            key = slot.strftime("%Y-%m-%dT%H:%M")
            handled = self.state.setdefault("handled_slots", {}).get(key)
            if handled in ("sent", "ignored", "pending", "dry_run"):
                continue
            if slot - timedelta(minutes=5) <= ts <= slot + timedelta(
                minutes=self._hard_timeout()
            ):
                late = ts > slot + timedelta(minutes=self._grace())
                distance = abs((ts - slot).total_seconds())
                if best is None or distance < best[0]:
                    best = (distance, slot, key, late)
        if best is None:
            return None
        return best[1], best[2], best[3]

    # -- 事件处理 ----------------------------------------------------------

    def tick(self, now: datetime) -> None:
        self._refresh_schedule(now)
        self._update_effective_schedule(now)
        self._check_random_schedule_write(now)
        self._check_wake(now)
        self._check_auto_start(now)
        if not self.access_ok:
            if now.timestamp() - self.last_access_check >= 60:
                self.last_access_check = now.timestamp()
                self.access_ok, self.access_path, self.access_error = check_maa_access(self.cfg)
                if self.access_ok:
                    log.info("MAA 容器读取权限已恢复")
                    self.expected = load_expected_tasks(self.cfg)
                else:
                    log.warning("仍无法读取 MAA 容器：%s (%s)", self.access_path, self.access_error)
            self._save_if_due(now)
            return

        lines = self.tail.read_new()
        for line in lines:
            event = parse_gui_line(line)
            if event:
                self._dispatch(event, now)
        self._check_maa_version(now)

        self._check_active(now)
        self._check_pending_quit(now)
        self._check_pending_restart(now)
        self._check_missed(now)
        self._flush_pending(now)
        self._save_if_due(now)

    def _dispatch(self, event: GuiEvent, now: datetime) -> None:
        # 更新提醒独立于任务运行；先处理，避免被当成运行开始或塞进 active。
        if event.ts >= self.installed_at - timedelta(minutes=1) and (
            now - event.ts <= timedelta(days=7)
        ):
            update = parse_update_event(event)
            if update:
                self._handle_update(update, now)
                return

        if self.active is None:
            if not is_run_start_message(event.message):
                return
            slot_info = self._slot_for_event(event.ts)
            if not slot_info:
                return
            slot_time, slot_key, late = slot_info
            self.active = Run.create(
                slot_key,
                slot_time,
                self.expected,
                self._optional_labels(),
                late=late,
            )
            self.state.setdefault("handled_slots", {})[slot_key] = "running"
            log.info("检测到运行开始：%s", slot_key)

        self.active.handle_event(event, self.reason_finder)

    def _check_maa_version(self, now: datetime) -> None:
        for line in self.asst_tail.read_new():
            match = MAA_VERSION_RE.search(line)
            if not match:
                continue
            version = _normalize_app_version(match.group("version"))
            if not version or version == self.maa_version:
                continue
            previous = self.maa_version or str(self.state.get("maa_app_version") or "")
            self.maa_version = version
            self.state["maa_app_version"] = version
            if not previous:
                continue
            update = UpdateEvent(
                kind="app",
                version=version,
                detail="MAA 已从 %s 更新到 %s" % (previous, version),
                ts=now,
                source=line.strip(),
            )
            self._handle_update(update, now)

    def _heartbeat(self) -> Optional[datetime]:
        latest: Optional[datetime] = None
        for key in ("gui_log", "asst_log", "asst_bak_log"):
            try:
                path = expand_path(self.cfg["maa"][key])
                mtime = datetime.fromtimestamp(path.stat().st_mtime)
                if latest is None or mtime > latest:
                    latest = mtime
            except OSError:
                continue
        return latest

    def _check_active(self, now: datetime) -> None:
        run = self.active
        if run is None:
            return

        heartbeat = self._heartbeat()
        if heartbeat and (run.last_activity is None or heartbeat > run.last_activity):
            run.last_activity = heartbeat

        if run.end_pending_since:
            if (now - run.end_pending_since).total_seconds() >= 2:
                self._finalize(run, now)
            return

        if run.start_time is None:
            run.start_time = now

        idle = (now - (run.last_activity or run.start_time or now)).total_seconds()
        if idle > self._idle_timeout() * 60:
            if run.idle_suspect_since is None:
                run.idle_suspect_since = now
                log.warning("运行 %s 超过 %d 分钟没有日志", run.slot_key, self._idle_timeout())
            elif (now - run.idle_suspect_since).total_seconds() >= 60:
                run.timed_out = True
                run.end_time = run.last_activity or now
                log.warning("运行 %s 判定为卡死", run.slot_key)
                self._finalize(run, now)
                return
        else:
            run.idle_suspect_since = None

        elapsed = (now - (run.start_time or now)).total_seconds()
        if elapsed > self._hard_timeout() * 60:
            run.timed_out = True
            run.end_time = run.last_activity or now
            log.warning("运行 %s 超过硬超时", run.slot_key)
            self._finalize(run, now)
            return

        if (
            self.last_process_check is None
            or (now - self.last_process_check).total_seconds() >= 30
        ):
            self.last_process_check = now
            self.maa_running = self._maa_running()
            if (
                self.maa_running is False
                and (now - (run.last_activity or now)).total_seconds() > 60
            ):
                run.interrupted_reason = "MAA 进程已退出"
                run.end_time = run.last_activity or now
                log.warning("运行 %s 期间 MAA 进程退出", run.slot_key)
                self._finalize(run, now)

    # -- 自动启停 MAA ------------------------------------------------------

    def _check_auto_start(self, now: datetime) -> None:
        if not self._auto_controls_enabled():
            return
        if not bool(self.cfg["policy"].get("auto_start_maa", False)):
            return
        if now.timestamp() - self.last_auto_check < 10:
            return
        self.last_auto_check = now.timestamp()

        due = auto_start_due(now, self.schedule, self._auto_start_lead())
        if not due:
            return
        _, key = due
        auto_started = self.state.setdefault("auto_started", {})
        if key in auto_started:
            last_attempt = parse_iso(auto_started.get(key))
            if last_attempt and now - last_attempt < timedelta(seconds=60):
                return
        if self._maa_running() is False:
            log.info("MAA 未运行，自动启动（%s）", key)
            if self._open_maa():
                auto_started[key] = iso(now)
                # 只保留最近 30 条
                for old_key in sorted(auto_started.keys())[:-30]:
                    auto_started.pop(old_key, None)

    def _open_maa(self) -> bool:
        app_path = str(self.cfg["maa"].get("app_path") or MAA_APP_PATH)
        try:
            proc = subprocess.run(
                ["/usr/bin/open", "-a", app_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
            if proc.returncode == 0:
                log.info("已请求启动 MAA：%s", app_path)
                return True
            log.warning("启动 MAA 失败，open 返回 %s", proc.returncode)
        except Exception as exc:  # noqa: BLE001
            log.warning("启动 MAA 异常：%s", exc)
        return False

    def _check_pending_quit(self, now: datetime) -> None:
        if self.pending_quit_at is None:
            return
        if not self._auto_controls_enabled() or not bool(
            self.cfg["policy"].get("auto_quit_maa", False)
        ):
            self._clear_pending_quit()
            return
        if self.active is not None:
            log.info("检测到新的运行，取消自动退出 MAA")
            self._clear_pending_quit()
            return
        if now < self.pending_quit_at:
            return
        if self._maa_running() is False:
            self._clear_pending_quit()
            return

        log.info("运行已结束，自动退出 MAA（%s）", self.pending_quit_slot)
        self._quit_maa()
        self._clear_pending_quit()

    def _quit_maa(self) -> None:
        app_path = str(self.cfg["maa"].get("app_path") or MAA_APP_PATH)
        script = 'tell application id "com.hguandl.MeoAsstMac" to quit'
        try:
            proc = subprocess.run(
                ["/usr/bin/osascript", "-e", script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=20,
                text=True,
            )
            if proc.returncode == 0:
                log.info("已请求 MAA 退出")
                self.maa_running = False
                self.last_process_check = None
                return
            log.warning(
                "AppleScript 退出 MAA 失败：%s",
                (proc.stderr or "").strip()[:200],
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("AppleScript 退出 MAA 异常：%s", exc)

        # 兜底：SIGTERM。只在 AppleScript 失败时使用。
        try:
            subprocess.run(
                ["/usr/bin/pkill", "-TERM", "-f", app_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            log.info("已发送 SIGTERM 给 MAA")
            self.maa_running = False
            self.last_process_check = None
        except Exception as exc:  # noqa: BLE001
            log.warning("发送 SIGTERM 给 MAA 失败：%s", exc)

    def _clear_pending_quit(self) -> None:
        self.pending_quit_at = None
        self.pending_quit_slot = ""
        self.state.pop("pending_quit_at", None)
        self.state.pop("pending_quit_slot", None)

    def _maa_running(self) -> Optional[bool]:
        app_path = str(self.cfg["maa"].get("app_path") or MAA_APP_PATH)
        try:
            proc = subprocess.run(
                ["/usr/bin/pgrep", "-f", app_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            return proc.returncode == 0
        except Exception:  # noqa: BLE001
            return None

    # -- 结束与推送 --------------------------------------------------------

    def _handle_update(self, update: UpdateEvent, now: datetime) -> None:
        handled = self.state.setdefault("handled_updates", {})
        key = update.key
        if key in handled:
            log.debug("更新提醒已处理过，跳过：%s", key)
            return

        log.info(
            "检测到更新提醒：%s %s（%s）",
            update.title,
            update.version or "",
            update.source,
        )
        self.state["last_update"] = update.to_dict()

        if not self._should_notify_update():
            handled[key] = "ignored"
        else:
            payload = build_update_payload(update, self.cfg)
            if self.dry_run:
                log.info("dry-run 更新提醒：%s", json.dumps(payload, ensure_ascii=False))
                handled[key] = "dry_run"
            else:
                try:
                    send_feishu(payload, self.cfg)
                    handled[key] = "sent"
                except Exception as exc:  # noqa: BLE001
                    log.warning("更新提醒推送失败，进入待发送队列：%s", exc)
                    self._enqueue_pending(key, payload, bucket="handled_updates")
                    handled[key] = "pending"

        self._schedule_maa_restart(update, now)

        # 只保留最近 50 条，避免 state.json 无限增长。
        for old_key in list(handled)[:-50]:
            handled.pop(old_key, None)
        self._save_state()

    def _should_notify_update(self) -> bool:
        if not self.feishu_ready:
            log.info("未配置消息机器人，跳过更新提醒；更新仍会写入状态")
            return False
        return bool(get_notify(self.cfg).get("notify_on_update", True))

    # -- 更新后重启 MAA ----------------------------------------------------

    def _restart_update_policy(self) -> Tuple[bool, int]:
        policy = self.cfg.get("policy") or {}
        try:
            delay = max(0, int(policy.get("auto_restart_delay_seconds", 120) or 0))
        except (TypeError, ValueError):
            delay = 120
        return auto_restart_maa_enabled(self.cfg), delay

    def _schedule_maa_restart(self, update: UpdateEvent, now: datetime) -> None:
        """MAA 有新版本且开了自动重启时，安排一次空闲重启。"""
        if not update.requires_restart:
            return
        enabled, delay = self._restart_update_policy()
        if not enabled:
            return
        if bool((self.cfg.get("policy") or {}).get("auto_quit_maa", False)):
            log.info(
                "已开启运行结束后自动退出，MAA 会在下次启动时应用更新，跳过额外重启"
            )
            return
        if self.state.get("pending_restart_at"):
            return
        at = now + timedelta(seconds=delay)
        self.pending_restart_at = at
        self.pending_restart_version = update.version
        self.state["pending_restart_at"] = iso(at)
        self.state["pending_restart_version"] = update.version
        log.info(
            "MAA 有新版本 %s，计划在空闲时重启（%s）",
            update.version or "",
            at.strftime("%Y-%m-%d %H:%M:%S"),
        )

    def _check_pending_restart(self, now: datetime) -> None:
        at = getattr(self, "pending_restart_at", None)
        if at is None:
            return
        enabled, _ = self._restart_update_policy()
        if not enabled:
            self._clear_pending_restart()
            return
        if self.active is not None:
            return
        if now < at:
            return
        version = getattr(self, "pending_restart_version", "")
        if getattr(self, "dry_run", False):
            log.info("dry-run：跳过重启 MAA（%s）", version or "未知版本")
            self._clear_pending_restart()
            self._save_state()
            return
        if self._maa_running() is False:
            log.info("MAA 未在运行，取消重启计划；下次启动会应用更新")
            self._clear_pending_restart()
            self._save_state()
            return

        log.info("当前空闲，重启 MAA 以应用更新（%s）", version or "未知版本")
        result = restart_maa(self.cfg)
        self.state["last_maa_restart"] = {
            "time": now.strftime("%Y-%m-%d %H:%M:%S"),
            "version": version,
            "ok": bool(result.get("ok")),
            "error": str(result.get("error") or ""),
        }
        if result.get("ok"):
            log.info("已重启 MAA%s", "，新进程已启动" if result.get("launched") else "")
        else:
            log.warning("重启 MAA 失败：%s", result.get("error") or "未知错误")
        self._clear_pending_restart()
        self._save_state()

    def _clear_pending_restart(self) -> None:
        self.pending_restart_at = None
        self.pending_restart_version = ""
        self.state.pop("pending_restart_at", None)
        self.state.pop("pending_restart_version", None)

    def _finalize(self, run: Run, now: datetime) -> None:
        if run.end_time is None:
            run.end_time = run.last_activity or now
        if run.stopped:
            for task in run.tasks:
                if task.expected and task.state == "running":
                    task.interrupt(run.end_time, "MaaEnd 自己退出时未完成")
                    log.warning("任务被中断：%s", task.display)
        run.status = run.classify()
        report = build_report(run, self.cfg)
        key = run.slot_key

        if not run.failure_screenshot and run.status in ("partial", "failed"):
            candidates = list(run.failure_times)
            if run.end_time:
                candidates.append(run.end_time)
            for candidate in candidates:
                screenshot = find_failure_screenshot(self.cfg, candidate)
                if screenshot:
                    run.failure_screenshot = screenshot
                    break
        if run.failure_screenshot:
            report["failure_screenshot"] = run.failure_screenshot

        log.info(
            "运行结束：%s status=%s %d/%d 完成",
            key,
            run.status,
            report["counts"]["completed"],
            report["counts"]["total"],
        )

        if self._should_notify(report):
            payload = build_feishu_payload(report, self.cfg)
            if self.dry_run:
                log.info("dry-run：%s", json.dumps(payload, ensure_ascii=False))
                self.state.setdefault("handled_slots", {})[key] = "dry_run"
            else:
                try:
                    send_feishu(payload, self.cfg)
                    self.state.setdefault("handled_slots", {})[key] = "sent"
                except Exception as exc:  # noqa: BLE001
                    log.warning("推送失败，进入待发送队列：%s", exc)
                    self._enqueue_pending(key, payload)
                    self.state.setdefault("handled_slots", {})[key] = "pending"
        else:
            self.state.setdefault("handled_slots", {})[key] = "ignored"

        self.state["last_run"] = report
        append_history(report)
        self.active = None

        if self._auto_controls_enabled() and bool(
            self.cfg["policy"].get("auto_quit_maa", False)
        ):
            delay = max(0, self._auto_quit_delay())
            self.pending_quit_at = datetime.now() + timedelta(seconds=delay)
            self.pending_quit_slot = key
            self.state["pending_quit_at"] = iso(self.pending_quit_at)
            self.state["pending_quit_slot"] = key
            log.info("将在 %ss 后自动退出 MAA", delay)
        else:
            self._clear_pending_quit()

        self._save_state(None)

    def _should_notify(self, report: Dict[str, Any]) -> bool:
        if not self.feishu_ready:
            log.info("未配置消息机器人，跳过推送；结果仍会写入菜单和历史")
            return False
        notify = get_notify(self.cfg)
        if report["status"] == "success":
            return bool(notify.get("notify_on_success", True))
        if report["status"] == "partial":
            return bool(notify.get("notify_on_partial", True))
        if report["status"] == "missed":
            return bool(notify.get("notify_on_missed", True))
        return True

    def _enqueue_pending(
        self, key: str, payload: Dict[str, Any], bucket: str = "handled_slots"
    ) -> None:
        pending = self.state.setdefault("pending", [])
        pending.append(
            {
                "slot_key": key,
                "created": iso(datetime.now()),
                "payload": payload,
                "bucket": bucket,
            }
        )
        del pending[:-20]

    def _flush_pending(self, now: datetime) -> None:
        if self.dry_run:
            return
        if (now - datetime.fromtimestamp(self.last_pending_flush)).total_seconds() < 60:
            return
        self.last_pending_flush = now.timestamp()
        pending = self.state.get("pending") or []
        if not pending:
            return
        remaining = []
        for item in pending:
            try:
                send_feishu(item["payload"], self.cfg)
                key = item.get("slot_key", "")
                bucket = item.get("bucket") or "handled_slots"
                if key:
                    self.state.setdefault(bucket, {})[key] = "sent"
                log.info("补发待发送消息成功：%s", key)
            except Exception as exc:  # noqa: BLE001
                log.warning("补发失败，保留在队列：%s", exc)
                remaining.append(item)
        self.state["pending"] = remaining

    # -- 漏跑检测 ----------------------------------------------------------

    def _check_missed(self, now: datetime) -> None:
        handled = self.state.setdefault("handled_slots", {})
        for hour, minute in self.schedule:
            slot = datetime(now.year, now.month, now.day, hour, minute)
            key = slot.strftime("%Y-%m-%dT%H:%M")
            if key in handled:
                continue
            if self.active and self.active.slot_key == key:
                continue
            if now < slot + timedelta(minutes=self._grace()):
                continue
            if slot < self.installed_at:
                handled[key] = "ignored"
                continue

            reason = (
                "MAA 进程未运行"
                if self._maa_running() is False
                else "无日志活动（可能卡在连接，或电脑处于休眠）"
            )
            report = {
                "slot_key": key,
                "slot": slot.strftime("%H:%M"),
                "date": slot.strftime("%Y-%m-%d"),
                "status": "missed",
                "late": False,
                "start": slot.strftime("%Y-%m-%d %H:%M:%S"),
                "end": (slot + timedelta(minutes=self._grace())).strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
                "start_clock": slot.strftime("%H:%M:%S"),
                "end_clock": (slot + timedelta(minutes=self._grace())).strftime(
                    "%H:%M:%S"
                ),
                "duration_seconds": self._grace() * 60,
                "tasks": [],
                "counts": {
                    "total": 0,
                    "completed": 0,
                    "failed": 0,
                    "not_run": 0,
                    "optional_failed": 0,
                },
                "failed_displays": [],
                "not_run_displays": [],
                "retried_displays": [],
                "start_failed_reason": "",
                "interrupted_reason": "",
                "timed_out": False,
                "sanity": "",
                "failure_screenshot": "",
                "log_path": str(expand_path(self.cfg["maa"]["gui_log"])),
                "missed_body": reason,
            }
            log.warning("未检测到运行：%s（%s）", key, reason)
            if self._should_notify(report):
                payload = build_feishu_payload(report, self.cfg)
                if self.dry_run:
                    log.info("dry-run missed：%s", json.dumps(payload, ensure_ascii=False))
                    handled[key] = "dry_run"
                else:
                    try:
                        send_feishu(payload, self.cfg)
                        handled[key] = "sent"
                    except Exception as exc:  # noqa: BLE001
                        log.warning("漏跑推送失败：%s", exc)
                        self._enqueue_pending(key, payload)
                        handled[key] = "pending"
            else:
                handled[key] = "ignored"
            append_history(report)
            self.state["last_run"] = report

    # -- 保存 --------------------------------------------------------------

    def _save_if_due(self, now: datetime) -> None:
        if time.time() - self.last_save < 10:
            return
        self.last_save = time.time()
        self._save_state()



class MaaEndWatcher(Watcher):
    """终末地（MaaEnd / MXU）监控。"""

    project = "maaend"
    random_marker_key = "random_schedule_synced"

    def __init__(self, cfg: Dict[str, Any], config_path: Path, dry_run: bool = False):
        self.cfg = cfg
        self.config_path = config_path
        self.feishu_ready = feishu_configured(cfg)
        self.dry_run = dry_run or bool(cfg.get("runtime", {}).get("dry_run"))
        self.project_info = MaaEndProject(cfg)
        self.instance = self._pick_instance()
        self.instance_name = self.instance.name if self.instance else ""
        self.expected = self._load_expected()
        self.base_schedule = read_maaend_schedule(cfg)
        self.schedule = apply_random_launch(
            self.base_schedule,
            datetime.now().strftime("%Y-%m-%d"),
            self.project,
            random_launch_enabled(cfg, self.project),
        )
        self.paths = maaend_paths(cfg)
        self.state_path = APP_SUPPORT / "state-maaend.json"
        self.state = load_state(self.state_path, datetime.now())
        self.installed_at = parse_iso(self.state.get("installed_at")) or datetime.now()
        log_path = latest_maaend_log(self.paths["log_dir"]) or (
            self.paths["log_dir"] / "missing.log"
        )
        self.tail = GuiTail(log_path)
        self.core_tail = GuiTail(self.paths["log_dir"] / "maafw.log")
        self.app_version = str(
            self.state.get("maaend_version")
            or self.project_info.interface.get("version")
            or ""
        )
        self.access_ok, self.access_path, self.access_error = check_maaend_access(cfg)
        self.last_access_check = 0.0
        self.active: Optional[Run] = None
        self.last_process_check: Optional[datetime] = None
        self.maa_running: Optional[bool] = None
        self.last_save = 0.0
        self.last_schedule_refresh: Optional[datetime] = None
        self.last_pending_flush = 0.0
        self.pending_quit_at: Optional[datetime] = parse_iso(
            self.state.get("pending_quit_at")
        )
        self.pending_quit_slot = str(self.state.get("pending_quit_slot") or "")
        self.last_auto_check = 0.0
        self.last_random_sync_check = 0.0
        self.last_update_check = 0.0
        self.keeper = KeepAwake()
        self.last_wake_attempt = 0.0
        self.awake_until: Optional[datetime] = None
        self.awake_capped = False
        self.prestart_woken: set = set()
        self.poststart_activated: set = set()
        # 这些“本次 slot 已做过”的集合要跨 watcher 重启保留，
        # 否则设置一保存（watcher 重启）就可能对同一个 slot 重复拉起。
        self.direct_triggered: set = set(
            str(item) for item in (self.state.get("direct_triggered") or [])
        )
        self.game_prelaunched: set = set(
            str(item) for item in (self.state.get("game_prelaunched") or [])
        )
        self.pretask_started_at: Optional[datetime] = None
        self.pending_start: Optional[Dict[str, Any]] = None
        # MXU 有时会先写 task_spec、再写 run_start（同一秒），先缓存这些
        # 提前到达的任务清单，等 run_start 到达时补进 pending_start。
        # 元组是 (到达时间, 任务序号, entry)：MXU 的 task_spec 由多个线程
        # 写出，日志顺序可能乱序（0,2,4,3,1…），必须按序号重排。
        self._spec_buffer: List[Tuple[datetime, int, str]] = []
        self._run_instance_name = ""
        self.buffered_core: List[MaaEndEvent] = []
        self.last_core_error: Optional[Tuple[datetime, str]] = None
        self.last_trigger: Optional[datetime] = None
        self._seen_core: set = set()
        self._stop = False

    # -- 初始化辅助 --------------------------------------------------------

    def _pick_instance(self) -> Optional[MaaEndInstance]:
        wanted = str((self.cfg.get("maaend") or {}).get("instance") or "")
        instance = self.project_info.instance(wanted)
        if instance is None:
            log.warning(
                "没有找到 MaaEnd 实例 %s，可用实例：%s",
                wanted or "(默认)",
                ", ".join(item.name for item in self.project_info.instances) or "(无)",
            )
        return instance

    def _load_expected(self) -> List[ExpectedTask]:
        if self.instance is None:
            return []
        include = bool((self.cfg.get("maaend") or {}).get("include_closedown", True))
        return self.project_info.expected_tasks(
            self.instance, include_closedown=include
        )

    def _sync_app_tail(self) -> None:
        path = latest_maaend_log(self.paths["log_dir"])
        if path is None or path == self.tail.path:
            return
        self.tail = GuiTail(path)
        log.info("切换 MaaEnd 日志：%s", path)

    # -- 生命周期 ----------------------------------------------------------

    def setup(self) -> None:
        APP_SUPPORT.mkdir(parents=True, exist_ok=True)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self._sync_app_tail()
        if not self.access_ok:
            log.error("无法读取 MaaEnd 日志：%s (%s)", self.access_path, self.access_error)
            log.error("请确认 MaaEnd 已安装并至少运行过一次：%s", self.paths["app"])
        if (
            str((self.cfg.get("maaend") or {}).get("start_mode") or "launch")
            == "launch"
            and self.schedule
            and not self._has_schedule_policy()
        ):
            log.warning(
                "终末地定时还没有同步到 MaaEnd，到点可能不会自动开始；"
                "请在设置里点“同步到 MaaEnd”。"
            )
        now = datetime.now()
        first_time = not self.state_path.exists()
        if first_time:
            self.state = default_state(now)
            self.installed_at = now
            self.state["maaend_version"] = str(
                self.project_info.interface.get("version") or ""
            )
            self.state["maaend_resource_hash"] = self._resource_hash()
            self._mark_past_slots_ignored(now)
            self._sync_schedule_times(now)
            self.tail.seek_end()
            self.core_tail.seek_end()
            self._save_state(None)
            log.info("首次启动（终末地），已跳过今天此前的时段")
            return

        restored = False
        active_data = self.state.get("active")
        if active_data:
            try:
                self.active = Run.from_dict(active_data)
                self.tail.offset = int(self.state.get("gui_offset") or 0)
                ident = self.state.get("gui_ident")
                if isinstance(ident, list) and len(ident) == 2:
                    self.tail.ident = (int(ident[0]), int(ident[1]))
                self.core_tail.offset = int(self.state.get("core_offset") or 0)
                cident = self.state.get("core_ident")
                if isinstance(cident, list) and len(cident) == 2:
                    self.core_tail.ident = (int(cident[0]), int(cident[1]))
                restored = True
                log.info("恢复未完成的终末地运行：%s", self.active.slot_key)
            except Exception as exc:  # noqa: BLE001
                log.warning("恢复终末地 active 失败：%s", exc)
                self.active = None
        if self.active is None:
            self.active = self._bootstrap_active(now)
        if self.active is None:
            self.tail.seek_end()
        else:
            log.info("从日志接管终末地运行：%s", self.active.slot_key)
        if not restored:
            self.tail.seek_end()
            self.core_tail.seek_end()
        self._sync_schedule_times(now)
        self._save_state()

    def _bootstrap_active(self, now: datetime) -> Optional[Run]:
        app_events = [
            event
            for event in (
                parse_maaend_app_line(line)
                for line in read_all_lines(self.tail.path)
            )
            if event
        ]
        start_index: Optional[int] = None
        start_ts: Optional[datetime] = None
        count = 0
        for index, event in enumerate(app_events):
            if event.kind == "run_start":
                start_index = index
                start_ts = event.ts
                count = int(event.data.get("count") or 0)
        if start_index is None or start_ts is None:
            return None

        specs: List[Tuple[int, str]] = []
        for event in app_events[start_index:]:
            if event.kind == "task_spec" and len(specs) < count:
                specs.append(
                    (
                        _spec_index(event.data),
                        str(event.data.get("entry") or ""),
                    )
                )
            elif event.kind in ("run_done", "run_stopped", "start_failed"):
                return None
        if len(specs) < count:
            return None
        specs.sort(key=lambda item: (item[0] < 0, item[0]))
        entries = [entry for _, entry in specs]
        entries = [item for item in entries if item and not item.startswith("MXU_")]
        if start_ts < self.installed_at:
            return None
        slot_info = self._slot_for_event(start_ts)
        if not slot_info:
            return None
        slot_time, slot_key, late = slot_info
        run = Run.create(
            slot_key,
            slot_time,
            self._expected_from_entries(entries),
            self._optional_labels(),
            late=late,
        )
        run.start_time = start_ts
        self.active = run
        for event in (
            parse_maaend_core_line(line)
            for line in read_all_lines(self.core_tail.path)
        ):
            if event and event.ts >= start_ts:
                self._apply_core(event)
        if run.all_expected_done():
            self.active = None
            return None
        if now - (run.last_activity or start_ts) > timedelta(
            minutes=self._hard_timeout()
        ):
            self.active = None
            return None
        return run

    # -- 主循环 ------------------------------------------------------------

    # -- 应用更新 ----------------------------------------------------------

    def _update_enabled(self) -> bool:
        return bool((self.cfg.get("maaend") or {}).get("auto_install_update"))

    def _check_app_update(self, now: datetime) -> None:
        """空闲时把 MXU 已下载的 MaaEnd 新版装掉（macOS 无法原地替换）。"""
        if not self._update_enabled() or self.dry_run or self.active is not None:
            return
        section = self.cfg.get("maaend") or {}
        interval = int(section.get("update_check_seconds", 600) or 600)
        if now.timestamp() - self.last_update_check < max(60, interval):
            return
        self.last_update_check = now.timestamp()
        pending = find_pending_maaend_update(self.cfg)
        if pending is None:
            return
        log.info(
            "发现 MaaEnd 更新包 %s（已装 %s → %s），开始自动安装",
            pending["path"].name,
            pending["installed"] or "未知",
            pending["version"],
        )
        result = install_maaend_update(
            pending, relaunch=bool(section.get("update_relaunch", True))
        )
        if result["installed"]:
            log.info(
                "MaaEnd 已更新到 %s%s",
                result["version"],
                "，并已重新启动" if result["relaunched"] else "",
            )
        else:
            log.warning("MaaEnd 自动安装失败：%s", result["error"])

    def tick(self, now: datetime) -> None:
        self._refresh_schedule(now)
        self._update_effective_schedule(now)
        self._check_random_schedule_sync(now)
        self._check_wake(now)
        self._check_app_update(now)
        self._check_auto_start(now)
        if not self.access_ok:
            if now.timestamp() - self.last_access_check >= 60:
                self.last_access_check = now.timestamp()
                self.access_ok, self.access_path, self.access_error = (
                    check_maaend_access(self.cfg)
                )
                if self.access_ok:
                    log.info("MaaEnd 日志读取已恢复")
                    self.expected = self._load_expected()
                else:
                    log.warning(
                        "仍无法读取 MaaEnd 日志：%s (%s)",
                        self.access_path,
                        self.access_error,
                    )
            self._save_if_due(now)
            return

        self._sync_app_tail()
        # 先读核心日志：任务终态比“运行结束”更可信，也避免 run_done 先到、
        # 后续任务事件又把 end_pending 清掉。
        for line in self.core_tail.read_new():
            event = parse_maaend_core_line(line)
            if event:
                self._on_core_event(event, now)
        for line in self.tail.read_new():
            event = parse_maaend_app_line(line)
            if event:
                self._on_app_event(event, now)
        self._check_game_prelaunch(now)
        self._check_direct_trigger(now)

        self._check_version(now)
        self._check_active(now)
        self._check_pending_quit(now)
        self._check_missed(now)
        self._flush_pending(now)
        self._save_if_due(now)

    def _refresh_schedule(self, now: datetime) -> None:
        if self.last_schedule_refresh and now - self.last_schedule_refresh < timedelta(
            minutes=10
        ):
            return
        self.last_schedule_refresh = now
        try:
            self.base_schedule = read_maaend_schedule(self.cfg)
        except Exception as exc:  # noqa: BLE001
            log.warning("刷新终末地定时失败：%s", exc)
        self._update_effective_schedule(now)

    def _random_uses_stored_schedule(self) -> bool:
        # launch 模式任务由 MXU 应用内定时触发，生效定时以已同步值为准；
        # direct 模式由 Notify 自己触发，直接用当日随机值。
        return str((self.cfg.get("maaend") or {}).get("start_mode") or "launch") == "launch"

    def _check_random_schedule_sync(self, now: datetime) -> None:
        """launch 模式：MaaEnd 空闲时把当日随机定时同步进 MXU 策略。

        复用 sync_maaend_schedule（自带备份，MaaEnd 运行中会拒绝写入），
        每 5 分钟重试一次；dry-run 只记日志。关闭开关后恢复基准定时。
        """
        section = self.cfg.get("maaend") or {}
        if str(section.get("start_mode") or "launch") != "launch":
            return
        enabled = self._random_launch_enabled()
        marker = self.state.get(self.random_marker_key) or {}
        if not enabled and not marker.get("enabled"):
            return
        if not enabled and marker.get("dry_run"):
            # dry-run 从未真正同步，关闭开关时只清标记，不动 MXU 配置
            self.state.pop(self.random_marker_key, None)
            self._save_state()
            return
        if enabled:
            target = apply_random_launch(
                self.base_schedule, now.strftime("%Y-%m-%d"), self.project, True
            )
        else:
            target = self.base_schedule
        if not target:
            return
        times = ["%02d:%02d" % item for item in target]
        if (
            marker.get("enabled") == enabled
            and marker.get("slots") == times
            and not marker.get("dry_run")
        ):
            return
        if now.timestamp() - self.last_random_sync_check < 300:
            return
        self.last_random_sync_check = now.timestamp()
        if self.dry_run:
            log.info("dry-run 随机定时同步：%s", "、".join(times))
            self.state[self.random_marker_key] = {
                "enabled": enabled,
                "slots": times,
                "dry_run": True,
            }
            return
        ok, message = sync_maaend_schedule(
            self.cfg, target, instance_name=self.instance_name, restart=False
        )
        if not ok:
            log.info("随机定时同步延后：%s", message)
            return
        self.state[self.random_marker_key] = {
            "enabled": enabled,
            "slots": times,
            "date": now.strftime("%Y-%m-%d"),
        }
        self._save_state()
        log.info("随机拉起：已%s%s", "同步" if enabled else "恢复", message)

    # -- 事件 --------------------------------------------------------------

    def _on_app_event(self, event: MaaEndEvent, now: datetime) -> None:
        kind = event.kind
        if kind == "update":
            if event.data.get("has_update"):
                version = str(event.data.get("version") or "")
                self._handle_update(
                    UpdateEvent(
                        kind="app",
                        version=version,
                        detail="MaaEnd 检测到新版本：%s" % (version or "未知"),
                        ts=event.ts,
                        source="更新检查",
                        project="maaend",
                    ),
                    now,
                )
            return
        if kind == "schedule_trigger":
            self.last_trigger = event.ts
            return
        if kind == "pretask_started":
            self.pretask_started_at = event.ts
            return
        if kind == "run_start":
            if self.active is not None:
                return
            count = int(event.data.get("count") or 0)
            if count <= 0:
                log.warning("终末地启动任务但任务数为 0，忽略")
                return
            self.pending_start = {
                "ts": event.ts,
                "count": count,
                "entries": [],
                "specs": [],
                "instance_id": str(event.data.get("instance_id") or ""),
            }
            # 先于 run_start 到达的 task_spec 要补进来，否则永远凑不齐
            # count，运行会一直卡在 pending 直到超时。
            self._seed_pending_specs(self.pending_start, event.ts)
            return
        if kind == "task_spec":
            pending = self.pending_start
            entry = str(event.data.get("entry") or "")
            index = _spec_index(event.data)
            if pending is None:
                self._spec_buffer.append((event.ts, index, entry))
                del self._spec_buffer[:-200]
                return
            if len(pending["entries"]) < pending["count"]:
                pending["entries"].append(entry)
                pending.setdefault("specs", []).append((index, entry))
                if len(pending["entries"]) >= pending["count"]:
                    self._start_run_from_specs(pending, event.ts)
            return
        if kind == "start_failed":
            reason = str(event.data.get("reason") or "任务启动失败")
            if self.active is not None:
                self.active.start_failed_reason = reason
                return
            self._start_failed_run(event.ts, reason, now)
            return
        if kind == "run_done":
            if self.active is not None and self.active.end_pending_since is None:
                self.active.end_time = event.ts
                self.active.all_done = True
                self.active.end_pending_since = event.ts
            return
        if kind == "run_stopped":
            if self.active is not None and not self.active.all_done:
                self.active.stopped = True
                self.active.end_time = event.ts
                self.active.end_pending_since = event.ts
            return

    def _seed_pending_specs(self, pending: Dict[str, Any], ts: datetime) -> None:
        """把 run_start 之前写入的 task_spec 补进本次运行。

        MXU 3.4.0 在 ``--autostart`` 下会先写一条 task_spec，再写 run_start
        （同一秒内）；旧逻辑会把这条丢掉，导致 entries 永远比 count 少 1，
        运行卡在 pending 直到 60 秒超时，最终误报“未检测到运行”。
        """
        if not self._spec_buffer:
            return
        recent = [
            (item_ts, index, entry)
            for item_ts, index, entry in self._spec_buffer
            if 0 <= (ts - item_ts).total_seconds() <= 10
        ]
        self._spec_buffer = []
        if not recent:
            return
        # 日志里 task_spec 的先后顺序不可靠（多线程写），按任务序号重排。
        recent.sort(key=lambda item: (item[1] < 0, item[1]))
        entries: List[str] = []
        specs: List[Tuple[int, str]] = []
        for _, index, entry in recent:
            if not entry or entry in entries:
                continue
            entries.append(entry)
            specs.append((index, entry))
            if len(entries) >= pending["count"]:
                break
        pending["entries"] = entries
        pending["specs"] = specs
        if len(pending["entries"]) >= pending["count"]:
            self._start_run_from_specs(pending, ts)

    def _expected_from_entries(self, entries: List[str]) -> List[ExpectedTask]:
        out: List[ExpectedTask] = []
        for entry in entries:
            label = self.project_info.label_for_entry(entry)
            out.append(ExpectedTask(key=entry, base_label=label, display=label))
        return out

    def _start_run_from_specs(
        self, pending: Dict[str, Any], ts: datetime
    ) -> None:
        self.pending_start = None
        self._seen_core = set()
        instance_id = str(pending.get("instance_id") or "")
        specs = pending.get("specs") or []
        if specs:
            # MXU 的 task_spec 是并发写日志的，到达顺序 ≠ 实际执行顺序；
            # 任务序号（任务[N]）才是真实顺序，报告/飞书都按它排列。
            raw_entries = [
                entry
                for _, entry in sorted(
                    specs, key=lambda item: (item[0] < 0, item[0])
                )
                if entry
            ]
        else:
            raw_entries = [
                item
                for item in pending.get("entries") or []
                if item
            ]
        skipped = [item for item in raw_entries if item.startswith("MXU_")]
        if skipped:
            # MXU_KILLPROC 会杀掉 MaaEnd 自己，永远不会返回终态，不能算任务。
            log.info("过滤 MXU 内部任务：%s", "、".join(skipped))
        entries = [item for item in raw_entries if not item.startswith("MXU_")]

        slot_info = self._slot_for_event(ts)
        if slot_info:
            slot_time, slot_key, late = slot_info
            if self.instance is not None and instance_id and instance_id != self.instance.id:
                log.info("终末地运行属于其他实例（%s），忽略", instance_id)
                return
        else:
            if not bool(self.cfg["policy"].get("notify_manual_runs", False)):
                log.info("终末地有任务启动，但不在定时窗口内，忽略本次运行")
                return
            # policy.notify_manual_runs：手动开始的运行也生成报告，允许任意实例
            slot_time = ts
            slot_key = "manual-" + ts.strftime("%Y-%m-%dT%H:%M:%S")
            late = False
            log.info("检测到手动运行的终末地任务，生成报告：%s", slot_key)

        run_instance_name = self.instance_name
        if self.instance is not None and instance_id and instance_id != self.instance.id:
            found = next(
                (item for item in self.project_info.instances if item.id == instance_id),
                None,
            )
            if found is not None:
                run_instance_name = found.name
        self._run_instance_name = run_instance_name
        expected = self._expected_from_entries(entries) or self.expected
        run = Run.create(
            slot_key,
            slot_time,
            expected,
            self._optional_labels(),
            late=late,
        )
        run.start_time = ts
        self.active = run
        self.state.setdefault("handled_slots", {})[slot_key] = "running"
        log.info("检测到终末地运行开始：%s（%d 个任务）", slot_key, len(expected))
        for buffered in self.buffered_core:
            if buffered.ts >= ts:
                self._apply_core(buffered)
        self.buffered_core = []
        self._check_all_done(ts)

    def _start_failed_run(self, ts: datetime, reason: str, now: datetime) -> None:
        self.pending_start = None
        self._seen_core = set()
        slot_info = self._slot_for_event(ts)
        if not slot_info:
            log.warning("终末地启动失败（不在定时窗口内）：%s", reason)
            return
        slot_time, slot_key, late = slot_info
        run = Run.create(
            slot_key,
            slot_time,
            self.expected,
            self._optional_labels(),
            late=late,
        )
        run.start_time = ts
        run.end_time = ts
        run.connection_failed = True
        run.start_failed_reason = reason
        run.end_pending_since = ts
        self.active = run
        self.state.setdefault("handled_slots", {})[slot_key] = "running"
        log.warning("终末地启动失败：%s（%s）", slot_key, reason)

    def _on_core_event(self, event: MaaEndEvent, now: datetime) -> None:
        if event.kind in ("task_started", "task_completed", "task_failed"):
            task_id = int(event.data.get("task_id") or 0)
            key = (task_id, event.kind)
            if key in self._seen_core:
                return
            self._seen_core.add(key)
        if self.active is None:
            if event.kind in ("task_started", "task_completed", "task_failed"):
                self.buffered_core.append(event)
                del self.buffered_core[:-200]
            if event.kind == "core_error":
                self.last_core_error = (event.ts, str(event.data.get("message") or ""))
            return
        self._apply_core(event)

    def _apply_core(self, event: MaaEndEvent) -> None:
        run = self.active
        if run is None:
            return
        if event.kind == "core_error":
            self.last_core_error = (event.ts, str(event.data.get("message") or ""))
            return
        entry = str(event.data.get("entry") or "")
        if not entry or entry.startswith("MXU_"):
            # MXU 内部任务（例如 MXU_KILLPROC 杀掉自己）不进入报告。
            return
        if event.kind == "task_started":
            run.begin_entry(entry, event.ts)
        elif event.kind == "task_completed":
            reason = str(event.data.get("reason") or "")
            if reason == "cancelled" and not run.all_expected_done():
                run.fail_entry(entry, event.ts, "任务被取消")
            else:
                run.complete_entry(entry, event.ts)
                self._mark_skipped(run, entry, event.ts)
        elif event.kind == "task_failed":
            run.fail_entry(
                entry,
                event.ts,
                self._reason_text(str(event.data.get("reason") or ""), event.ts),
            )
        self._check_all_done(event.ts)

    _WEEKDAYS = (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )

    def _task_schedule_days(self, entry: str) -> Optional[set]:
        """按 MXU 实例配置里任务的 *Schedule 勾选，返回可执行的心跳日（0=周一）。"""
        if self.instance is None:
            return None
        task = self.project_info.by_entry.get(entry)
        name = task.name if task is not None else entry
        instance_task = next(
            (
                item
                for item in self.instance.tasks
                if isinstance(item, dict) and item.get("taskName") == name
            ),
            None,
        )
        if instance_task is None:
            return None
        for key, value in (instance_task.get("optionValues") or {}).items():
            if "schedule" not in str(key).lower() or not isinstance(value, dict):
                continue
            cases = value.get("caseNames") or []
            if not cases:
                return None
            days = set()
            for case in cases:
                low = str(case).lower()
                for index, day in enumerate(self._WEEKDAYS):
                    if day in low:
                        days.add(index)
            return days
        return None

    def _mark_skipped(self, run: Run, entry: str, ts: datetime) -> None:
        """按周期跳过的任务：完成耗时为 0 且当天不在勾选的心跳日里。"""
        days = self._task_schedule_days(entry)
        if not days:
            return
        task = next(
            (
                item
                for item in run.tasks
                if item.key == entry
                and item.state == "completed"
                and item.end == ts
            ),
            None,
        )
        if task is None:
            return
        start = task.start or ts
        duration = (task.end - start).total_seconds() if task.end else 0.0
        if duration <= 2 and start.weekday() not in days:
            task.skipped = True

    def _reason_text(self, raw: str, ts: datetime) -> str:
        mapping = {
            "recognition_timeout": "图像识别超时",
            "action_failed": "任务动作失败",
            "cancelled": "任务被取消",
            "unknown": UNKNOWN_REASON,
        }
        text = mapping.get(raw, "")
        if text:
            return text
        if self.last_core_error:
            err_ts, message = self.last_core_error
            if abs((ts - err_ts).total_seconds()) <= 60 and message:
                for needle, label in REASON_PATTERNS:
                    if needle.lower() in message.lower():
                        return label
                log.info("终末地失败原因未识别，原始错误：%s", message[:200])
        return UNKNOWN_REASON

    def _check_all_done(self, ts: datetime) -> None:
        run = self.active
        if run is None:
            return
        if run.all_expected_done() and run.end_pending_since is None:
            run.all_done = True
            run.end_time = ts
            run.end_pending_since = ts
            log.info("终末地任务已全部结束，等待收尾")

    # -- 版本 / 心跳 / 超时 -------------------------------------------------

    def _resource_hash(self) -> str:
        resources = self.project_info.interface.get("resource") or []
        if isinstance(resources, list) and resources and isinstance(resources[0], dict):
            return str(resources[0].get("hash") or "")
        return ""

    def _check_game_prelaunch(self, now: datetime) -> None:
        section = self.cfg.get("maaend") or {}
        if not section.get("prelaunch_game"):
            return
        lead = int(section.get("game_prelaunch_seconds", 600))
        if lead <= 0:
            return
        port = int(section.get("playcover_port") or 1718)
        for hour, minute in self.schedule:
            slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            delta = (slot - now).total_seconds()
            if delta < 0 or delta > lead:
                continue
            key = slot.strftime("%Y-%m-%dT%H:%M")
            if key in self.game_prelaunched:
                return
            self.game_prelaunched.add(key)
            self.game_prelaunched = set(sorted(self.game_prelaunched)[-20:])
            self.state["game_prelaunched"] = sorted(self.game_prelaunched)
            self._save_state()
            if playcover_port_open(port):
                log.info("任务前检查：PlayCover 游戏已在运行（%s）", key)
                return
            log.info("任务前预启动 PlayCover 游戏（%s）", key)
            launch_playcover_game(self.cfg)
            return

    def _direct_launch(self) -> bool:
        section = self.cfg.get("maaend") or {}
        if section.get("prelaunch_game") and not playcover_port_open(
            int(section.get("playcover_port") or 1718)
        ):
            log.info("直接触发前 PlayCover 未就绪，尝试启动游戏")
            launch_playcover_game(self.cfg)
        app_path = str(section.get("app_path") or MAAEND_APP_PATH)
        if self._maa_running():
            log.info("直接触发：先退出 MaaEnd")
            self._quit_maa()
            deadline = time.time() + 12
            while time.time() < deadline:
                if self._maa_running() is False:
                    break
                time.sleep(0.5)
            if self._maa_running() is not False:
                log.warning("直接触发失败：MaaEnd 没有退出")
                return False
        args = ["/usr/bin/open", "-a", app_path, "--args", "--autostart"]
        if self.instance_name:
            args.extend(["-i", self.instance_name])
        args.append("-q")
        try:
            proc = subprocess.run(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("直接触发 MaaEnd 异常：%s", exc)
            return False
        if proc.returncode != 0:
            log.warning("直接触发 MaaEnd 失败，open 返回 %s", proc.returncode)
            return False
        self.pending_start = None
        self._seen_core = set()
        log.info("已直接触发 MaaEnd（--autostart -i %s -q）", self.instance_name)
        return True

    def _check_direct_trigger(self, now: datetime) -> None:
        """direct 模式：应用内定时器没触发时，到点后改为启动时直接执行。

        锁屏照常触发：锁屏只会让 MaaEnd 前端的定时器挂起，而
        ``--autostart`` 是在启动时直接执行，不依赖那个定时器；
        只要显示器没有真正睡眠，任务可以在锁屏状态下跑完。
        """
        section = self.cfg.get("maaend") or {}
        if str(section.get("start_mode") or "launch") != "direct":
            return
        delay = int(section.get("direct_trigger_delay_seconds", 65))
        for hour, minute in self.schedule:
            slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            delta = (now - slot).total_seconds()
            if delta < delay or delta > 180:
                continue
            key = slot.strftime("%Y-%m-%dT%H:%M")
            if key in self.direct_triggered:
                return
            # 这一场已经检测到/推送过（例如刚跑完 watcher 又重启），
            # 不能再杀一次 MaaEnd 重新触发。
            if (self.state.get("handled_slots") or {}).get(key):
                return
            if self.active is not None or self.pending_start is not None:
                return
            if self.last_trigger and (
                now - self.last_trigger
            ).total_seconds() <= 300:
                return
            if self.pretask_started_at and (
                now - self.pretask_started_at
            ).total_seconds() <= 300:
                return
            # 锁屏不跳过：MaaEnd 的界面定时在锁屏时会被系统挂起，但
            # --autostart 是启动即执行，不依赖界面定时器。只要保活让
            # 显示器不睡，锁屏状态下任务可以正常跑完。
            self.direct_triggered.add(key)
            self.direct_triggered = set(sorted(self.direct_triggered)[-20:])
            self.state["direct_triggered"] = sorted(self.direct_triggered)
            self._save_state()
            log.warning(
                "到点 %d 秒仍未触发应用内定时，改用直接启动（%s）",
                int(delta),
                key,
            )
            if self._direct_launch():
                self.last_trigger = now
            return

    def _check_version(self, now: datetime) -> None:
        current = str(self.project_info.interface.get("version") or "")
        previous = str(self.state.get("maaend_version") or "")
        if current and not previous:
            self.state["maaend_version"] = current
        elif current and previous and current != previous:
            self.state["maaend_version"] = current
            self._handle_update(
                UpdateEvent(
                    kind="app",
                    version=current,
                    detail="MaaEnd 已从 %s 更新到 %s" % (previous, current),
                    ts=now,
                    source="interface.json: %s" % current,
                    project="maaend",
                ),
                now,
            )
        current_hash = self._resource_hash()
        previous_hash = str(self.state.get("maaend_resource_hash") or "")
        if current_hash and not previous_hash:
            self.state["maaend_resource_hash"] = current_hash
        elif current_hash and previous_hash and current_hash != previous_hash:
            self.state["maaend_resource_hash"] = current_hash
            self._handle_update(
                UpdateEvent(
                    kind="resource",
                    version=current_hash[:8],
                    detail="MaaEnd 资源已更新（%s）" % current_hash[:8],
                    ts=now,
                    source="interface.json: resource hash",
                    project="maaend",
                ),
                now,
            )

    def _heartbeat(self) -> Optional[datetime]:
        latest: Optional[datetime] = None
        for path in (self.tail.path, self.core_tail.path):
            try:
                mtime = datetime.fromtimestamp(path.stat().st_mtime)
            except OSError:
                continue
            if latest is None or mtime > latest:
                latest = mtime
        return latest

    def _check_active(self, now: datetime) -> None:
        run = self.active
        if run is None:
            if self.pending_start and (now - self.pending_start["ts"]).total_seconds() > 60:
                log.warning("终末地任务已提交，但核心 60 秒内没有开始执行")
                self.pending_start = None
            return

        heartbeat = self._heartbeat()
        if heartbeat and (run.last_activity is None or heartbeat > run.last_activity):
            run.last_activity = heartbeat

        if run.end_pending_since:
            if (now - run.end_pending_since).total_seconds() >= 2:
                self._finalize(run, now)
            return

        if run.start_time is None:
            run.start_time = now
        if run.all_expected_done():
            self._check_all_done(now)
            return

        idle = (now - (run.last_activity or run.start_time or now)).total_seconds()
        if idle > self._idle_timeout() * 60:
            if run.idle_suspect_since is None:
                run.idle_suspect_since = now
                log.warning(
                    "终末地运行 %s 超过 %d 分钟没有日志",
                    run.slot_key,
                    self._idle_timeout(),
                )
            elif (now - run.idle_suspect_since).total_seconds() >= 60:
                run.timed_out = True
                run.end_time = run.last_activity or now
                log.warning("终末地运行 %s 判定为卡死", run.slot_key)
                self._finalize(run, now)
                return
        else:
            run.idle_suspect_since = None

        elapsed = (now - (run.start_time or now)).total_seconds()
        if elapsed > self._hard_timeout() * 60:
            run.timed_out = True
            run.end_time = run.last_activity or now
            log.warning("终末地运行 %s 超过硬超时", run.slot_key)
            self._finalize(run, now)
            return

        if (
            self.last_process_check is None
            or (now - self.last_process_check).total_seconds() >= 30
        ):
            self.last_process_check = now
            self.maa_running = self._maa_running()
            if self.maa_running is False and (
                now - (run.last_activity or now)
            ).total_seconds() > 60:
                run.interrupted_reason = "MaaEnd 进程已退出"
                run.end_time = run.last_activity or now
                log.warning("终末地运行 %s 期间 MaaEnd 进程退出", run.slot_key)
                self._finalize(run, now)

    # -- 自动启停 ----------------------------------------------------------

    def _check_auto_start(self, now: datetime) -> None:
        if not self._auto_controls_enabled():
            return
        if str((self.cfg.get("maaend") or {}).get("start_mode") or "monitor") != "launch":
            return
        if now.timestamp() - self.last_auto_check < 10:
            return
        self.last_auto_check = now.timestamp()

        due = auto_start_due(now, self.schedule, self._auto_start_lead())
        if not due:
            return
        _, key = due
        if self.last_trigger and abs((now - self.last_trigger).total_seconds()) <= 30:
            log.info("检测到 MaaEnd 自己已经触发，跳过拉起")
            return
        auto_started = self.state.setdefault("auto_started", {})
        if key in auto_started:
            last_attempt = parse_iso(auto_started.get(key))
            if last_attempt and now - last_attempt < timedelta(seconds=60):
                return
        running = self._maa_running()
        if running is False:
            log.info("MaaEnd 未运行，自动启动（%s）", key)
            if self._open_maa():
                auto_started[key] = iso(now)
                for old_key in sorted(auto_started.keys())[:-30]:
                    auto_started.pop(old_key, None)
        elif running:
            log.info("MaaEnd 已在运行，不重复拉起（%s）", key)

    def _open_maa(self) -> bool:
        # 与 MAA 保持一致：只提前拉起应用，真正开始任务由 MaaEnd 自己的定时策略触发。
        app_path = str((self.cfg.get("maaend") or {}).get("app_path") or MAAEND_APP_PATH)
        args = ["/usr/bin/open", "-a", app_path]
        try:
            proc = subprocess.run(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
            )
            if proc.returncode == 0:
                log.info("已请求启动 MaaEnd（等待应用内定时触发）")
                return True
            log.warning("启动 MaaEnd 失败，open 返回 %s", proc.returncode)
        except Exception as exc:  # noqa: BLE001
            log.warning("启动 MaaEnd 异常：%s", exc)
        return False

    def _quit_maa(self) -> None:
        script = 'tell application id "com.maaend.app" to quit'
        try:
            proc = subprocess.run(
                ["/usr/bin/osascript", "-e", script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=20,
                text=True,
            )
            if proc.returncode == 0:
                log.info("已请求 MaaEnd 退出")
                self.maa_running = False
                self.last_process_check = None
                return
            log.warning(
                "AppleScript 退出 MaaEnd 失败：%s",
                (proc.stderr or "").strip()[:200],
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("AppleScript 退出 MaaEnd 异常：%s", exc)

        app_path = str((self.cfg.get("maaend") or {}).get("app_path") or MAAEND_APP_PATH)
        try:
            subprocess.run(
                ["/usr/bin/pkill", "-TERM", "-f", app_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            log.info("已发送 SIGTERM 给 MaaEnd")
            self.maa_running = False
            self.last_process_check = None
        except Exception as exc:  # noqa: BLE001
            log.warning("发送 SIGTERM 给 MaaEnd 失败：%s", exc)

    def _maa_running(self) -> Optional[bool]:
        app_path = str((self.cfg.get("maaend") or {}).get("app_path") or MAAEND_APP_PATH)
        try:
            proc = subprocess.run(
                ["/usr/bin/pgrep", "-f", app_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            return proc.returncode == 0
        except Exception:  # noqa: BLE001
            return None

    def _activate_target(self) -> None:
        # dry-run 只观察，不把 MaaEnd 拉到前台（未运行时 activate 还会把 App 拉起来）。
        if self.dry_run:
            return
        # 只有 launch 模式需要激活窗口，让 MaaEnd 前端的定时器恢复。
        # direct 模式任务由 _direct_launch() 带 --autostart 拉起；在这里对
        # 未运行的 App 发 activate，macOS 会隐式启动一个没有 --autostart 的
        # MaaEnd，表现为“App 被拉起来了但任务不跑”，之后还要多退出一次。
        # monitor 模式则完全不碰 MaaEnd。
        if (
            str((self.cfg.get("maaend") or {}).get("start_mode") or "launch")
            != "launch"
        ):
            return
        try:
            subprocess.run(
                [
                    "/usr/bin/osascript",
                    "-e",
                    'tell application id "com.maaend.app" to activate',
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        except Exception as exc:  # noqa: BLE001
            log.debug("激活 MaaEnd 窗口失败：%s", exc)

    def _has_schedule_policy(self) -> bool:
        if self.instance is None:
            return False
        for policy in self.instance.policies:
            if policy.get("enabled") and policy.get("times"):
                return True
        return False

    # -- PlayCover 关游戏兜底（FIXME(maaend-upstream)，上游修复后删除） ----

    def _game_pids(self) -> List[int]:
        pattern = str(
            expand_path(
                (self.cfg.get("maaend") or {}).get("game_process_pattern")
                or MAAEND_PLAYCOVER_GAME
            )
        )
        try:
            proc = subprocess.run(
                ["/usr/bin/pgrep", "-f", pattern],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=5,
                text=True,
            )
        except Exception:  # noqa: BLE001
            return []
        return [int(item) for item in (proc.stdout or "").split() if item.isdigit()]

    def _terminate_game(self) -> bool:
        pids = self._game_pids()
        if not pids:
            return True
        if terminate_playcover_game(self.cfg) and not self._game_pids():
            log.info("原生 terminate 已关闭 PlayCover 游戏")
            return True
        pids = self._game_pids()
        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        deadline = time.time() + 2
        while time.time() < deadline:
            if not self._game_pids():
                return True
            time.sleep(0.2)
        for pid in self._game_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        time.sleep(0.3)
        return not self._game_pids()

    def _maybe_close_game(self, run: Run) -> str:
        """返回 not_running / closed / failed / ""。

        MaaEnd 的 CloseGamePlayCover 完成不代表游戏真的退出，这里做二次确认。
        """
        if not MAAEND_UPSTREAM_CLOSE_GAME_BROKEN:
            return ""
        section = self.cfg.get("maaend") or {}
        if not bool(section.get("close_game_fallback", True)):
            return ""
        close_tasks = [
            task
            for task in run.tasks
            if task.expected and task.key == "CloseGamePlayCover"
        ]
        if not close_tasks or not all(task.state == "completed" for task in close_tasks):
            return ""
        if self.dry_run:
            log.info("dry-run：跳过 PlayCover 关游戏兜底")
            return ""
        if not self._game_pids():
            return "not_running"
        log.warning(
            "MaaEnd CloseGamePlayCover 已完成，但 PlayCover 游戏进程仍在，执行兜底关闭"
        )
        if self._terminate_game():
            log.info("兜底关闭 PlayCover 游戏成功")
            return "closed"
        log.warning("兜底关闭 PlayCover 游戏失败")
        return "failed"

    # -- 结束与推送 --------------------------------------------------------

    def _finalize(self, run: Run, now: datetime) -> None:
        if run.end_time is None:
            run.end_time = run.last_activity or now
        run.status = run.classify()
        close_game = self._maybe_close_game(run)
        report = build_report(
            run,
            self.cfg,
            project="maaend",
            instance=self._run_instance_name or self.instance_name,
        )
        report["log_path"] = str(self.tail.path)
        if close_game:
            report["close_game_fallback"] = close_game
        key = run.slot_key

        log.info(
            "终末地运行结束：%s status=%s %d/%d 完成",
            key,
            run.status,
            report["counts"]["completed"],
            report["counts"]["total"],
        )

        if self._should_notify(report):
            payload = build_feishu_payload(report, self.cfg)
            if self.dry_run:
                log.info("dry-run：%s", json.dumps(payload, ensure_ascii=False))
                self.state.setdefault("handled_slots", {})[key] = "dry_run"
            else:
                try:
                    send_feishu(payload, self.cfg)
                    self.state.setdefault("handled_slots", {})[key] = "sent"
                except Exception as exc:  # noqa: BLE001
                    log.warning("推送失败，进入待发送队列：%s", exc)
                    self._enqueue_pending(key, payload)
                    self.state.setdefault("handled_slots", {})[key] = "pending"
        else:
            self.state.setdefault("handled_slots", {})[key] = "ignored"

        self.state["last_run"] = report
        append_history(report)
        self.active = None
        self.pending_start = None
        self._run_instance_name = ""

        if self._auto_controls_enabled() and bool(
            self.cfg["policy"].get("auto_quit_maa", False)
        ):
            delay = max(0, self._auto_quit_delay())
            self.pending_quit_at = datetime.now() + timedelta(seconds=delay)
            self.pending_quit_slot = key
            self.state["pending_quit_at"] = iso(self.pending_quit_at)
            self.state["pending_quit_slot"] = key
            log.info("将在 %ss 后自动退出 MaaEnd", delay)
        else:
            self._clear_pending_quit()

        self._save_state(None)

    def _check_missed(self, now: datetime) -> None:
        handled = self.state.setdefault("handled_slots", {})
        for hour, minute in self.schedule:
            slot = datetime(now.year, now.month, now.day, hour, minute)
            key = slot.strftime("%Y-%m-%dT%H:%M")
            if key in handled:
                continue
            if self.active and self.active.slot_key == key:
                continue
            if now < slot + timedelta(minutes=self._grace()):
                continue
            if slot < self.installed_at:
                handled[key] = "ignored"
                continue

            reason = (
                "MaaEnd 进程未运行"
                if self._maa_running() is False
                else "无日志活动（应用内定时未触发，或屏幕未唤醒）"
            )
            report = {
                "project": "maaend",
                "project_name": PROJECT_NAMES["maaend"],
                "instance": self.instance_name,
                "slot_key": key,
                "slot": slot.strftime("%H:%M"),
                "date": slot.strftime("%Y-%m-%d"),
                "status": "missed",
                "late": False,
                "start": slot.strftime("%Y-%m-%d %H:%M:%S"),
                "end": (slot + timedelta(minutes=self._grace())).strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
                "start_clock": slot.strftime("%H:%M:%S"),
                "end_clock": (slot + timedelta(minutes=self._grace())).strftime(
                    "%H:%M:%S"
                ),
                "duration_seconds": self._grace() * 60,
                "tasks": [],
                "counts": {
                    "total": 0,
                    "completed": 0,
                    "failed": 0,
                    "not_run": 0,
                    "optional_failed": 0,
                },
                "failed_displays": [],
                "not_run_displays": [],
                "retried_displays": [],
                "start_failed_reason": "",
                "interrupted_reason": "",
                "timed_out": False,
                "sanity": "",
                "failure_screenshot": "",
                "log_path": str(self.tail.path),
                "missed_body": reason,
            }
            log.warning("未检测到终末地运行：%s（%s）", key, reason)
            if self._should_notify(report):
                payload = build_feishu_payload(report, self.cfg)
                if self.dry_run:
                    log.info("dry-run missed：%s", json.dumps(payload, ensure_ascii=False))
                    handled[key] = "dry_run"
                else:
                    try:
                        send_feishu(payload, self.cfg)
                        handled[key] = "sent"
                    except Exception as exc:  # noqa: BLE001
                        log.warning("漏跑推送失败：%s", exc)
                        self._enqueue_pending(key, payload)
                        handled[key] = "pending"
            else:
                handled[key] = "ignored"
            append_history(report)
            self.state["last_run"] = report

    # -- 保存 --------------------------------------------------------------

    def _save_state(
        self, run: Optional[Run] = None, tail: Optional[GuiTail] = None
    ) -> None:
        state = self.state
        active = run if run is not None else self.active
        state["active"] = active.to_dict() if active else None
        state["instance"] = self.instance_name
        state["gui_offset"] = self.tail.offset
        state["gui_ident"] = list(self.tail.ident) if self.tail.ident else None
        state["core_offset"] = self.core_tail.offset
        state["core_ident"] = list(self.core_tail.ident) if self.core_tail.ident else None
        write_json_atomic(self.state_path, state)


class Runner:
    """多个项目共用一个进程时，按 tick 依次推进。"""

    def __init__(self, runtimes: List[Watcher]):
        self.runtimes = runtimes
        self._stop = False
        self.poll_seconds = 2
        if runtimes:
            self.poll_seconds = max(
                1, int(runtimes[0].cfg["policy"].get("poll_seconds", 2))
            )

    def stop(self, *_args: Any) -> None:
        self._stop = True
        for runtime in self.runtimes:
            runtime.stop()

    def run_forever(self) -> None:
        for runtime in self.runtimes:
            runtime.setup()
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        log.info(
            "开始监控 %d 个项目：%s",
            len(self.runtimes),
            "、".join(
                "%s(%s)"
                % (
                    PROJECT_NAMES.get(runtime.project, runtime.project),
                    ", ".join("%02d:%02d" % item for item in runtime.schedule)
                    or "无定时",
                )
                for runtime in self.runtimes
            ),
        )
        while not self._stop:
            now = datetime.now()
            for runtime in self.runtimes:
                try:
                    runtime.tick(now)
                except Exception:  # noqa: BLE001
                    log.exception("%s 主循环异常", runtime.project)
            time.sleep(self.poll_seconds)
        log.info("收到退出信号，已停止")
        for runtime in self.runtimes:
            runtime.shutdown()


# ---------------------------------------------------------------------------
# 离线回放 / 状态 / 测试
# ---------------------------------------------------------------------------


def parse_datetime_arg(value: str) -> datetime:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    raise argparse.ArgumentTypeError("时间格式应为 YYYY-MM-DD HH:MM")


def replay_run(
    cfg: Dict[str, Any],
    start: datetime,
    end: datetime,
    slot_label: str,
) -> Optional[Dict[str, Any]]:
    expected = load_expected_tasks(cfg)
    run = Run.create(
        slot_key=start.strftime("%Y-%m-%dT%H:%M"),
        slot_time=start,
        expected=expected,
        optional_labels=[str(x) for x in cfg["policy"].get("optional_tasks") or []],
    )
    run.start_time = start
    reason_finder = ReasonFinder(cfg)
    events = []
    for line in read_all_lines(expand_path(cfg["maa"]["gui_log"])):
        event = parse_gui_line(line)
        if event and start <= event.ts <= end:
            events.append(event)
    if not events:
        return None
    for event in events:
        run.handle_event(event, reason_finder)
    if not run.end_pending_since:
        run.timed_out = True
    if run.end_time is None:
        run.end_time = run.last_activity or end
    run.status = run.classify()
    report = build_report(run, cfg)
    report["slot"] = slot_label
    return report


def replay_maaend_run(
    cfg: Dict[str, Any],
    start: datetime,
    end: datetime,
    slot_label: str,
) -> Optional[Dict[str, Any]]:
    project = MaaEndProject(cfg)
    instance = project.instance(str((cfg.get("maaend") or {}).get("instance") or ""))
    paths = maaend_paths(cfg)
    log_dir = paths["log_dir"]
    candidates = sorted(log_dir.glob("%s-*.log" % start.strftime("%Y-%m-%d")))
    if not candidates:
        latest = latest_maaend_log(log_dir)
        candidates = [latest] if latest else []
    if not candidates:
        return None
    app_events = []
    for path in candidates:
        for line in read_all_lines(path):
            event = parse_maaend_app_line(line)
            if event and start <= event.ts <= end:
                app_events.append(event)
    app_events.sort(key=lambda item: item.ts)
    start_event = None
    for event in app_events:
        if event.kind == "run_start":
            start_event = event
    if start_event is None:
        return None
    instance_id = str(start_event.data.get("instance_id") or "")
    if instance_id:
        found = next(
            (item for item in project.instances if item.id == instance_id), None
        )
        if found is not None:
            instance = found
    entries: List[str] = []
    count = int(start_event.data.get("count") or 0)
    for event in app_events:
        if event.ts < start_event.ts:
            continue
        if event.kind == "task_spec" and len(entries) < count:
            entries.append(str(event.data.get("entry") or ""))
    entries = [item for item in entries if item and not item.startswith("MXU_")]
    expected = [
        ExpectedTask(
            key=entry,
            base_label=project.label_for_entry(entry),
            display=project.label_for_entry(entry),
        )
        for entry in entries
    ]
    if not expected and instance is not None:
        expected = project.expected_tasks(instance)
    run = Run.create(
        slot_key=start_event.ts.strftime("%Y-%m-%dT%H:%M"),
        slot_time=start_event.ts,
        expected=expected,
        optional_labels=[str(x) for x in cfg["policy"].get("optional_tasks") or []],
    )
    run.start_time = start_event.ts
    seen = set()
    for line in read_all_lines(paths["log_dir"] / "maafw.log"):
        event = parse_maaend_core_line(line)
        if not event or not (start_event.ts <= event.ts <= end):
            continue
        if event.kind in ("task_started", "task_completed", "task_failed"):
            key = (int(event.data.get("task_id") or 0), event.kind)
            if key in seen:
                continue
            seen.add(key)
        entry = str(event.data.get("entry") or "")
        if not entry or entry.startswith("MXU_"):
            continue
        if event.kind == "task_started":
            run.begin_entry(entry, event.ts)
        elif event.kind == "task_completed":
            run.complete_entry(entry, event.ts)
        elif event.kind == "task_failed":
            reason = {
                "recognition_timeout": "图像识别超时",
                "action_failed": "任务动作失败",
                "cancelled": "任务被取消",
            }.get(str(event.data.get("reason") or ""), "任务出错")
            run.fail_entry(entry, event.ts, reason)
    if not run.end_pending_since:
        if run.all_expected_done():
            run.all_done = True
            run.end_time = run.last_activity or end
        else:
            run.timed_out = True
    if run.end_time is None:
        run.end_time = run.last_activity or end
    run.status = run.classify()
    report = build_report(
        run,
        cfg,
        project="maaend",
        instance=instance.name if instance else "",
    )
    report["log_path"] = str(candidates[-1])
    report["slot"] = slot_label
    return report


def cmd_replay(args: argparse.Namespace, cfg: Dict[str, Any]) -> int:
    if args.from_time:
        start = parse_datetime_arg(args.from_time)
    else:
        day = datetime.strptime(args.date, "%Y-%m-%d")
        hour, minute = [int(x) for x in args.slot.split(":", 1)]
        start = datetime(day.year, day.month, day.day, hour, minute)
    project = getattr(args, "project", "") or "maa"
    if args.to_time:
        end = parse_datetime_arg(args.to_time)
    else:
        end = start + timedelta(minutes=int(cfg["policy"].get("hard_timeout_minutes", 180)))
        next_slot = None
        schedule = read_maaend_schedule(cfg) if project == "maaend" else read_schedule(cfg)
        for hour, minute in schedule:
            candidate = datetime(start.year, start.month, start.day, hour, minute)
            if candidate > start:
                next_slot = candidate
                break
        if next_slot and next_slot < end:
            end = next_slot

    if project == "maaend":
        report = replay_maaend_run(cfg, start, end, start.strftime("%H:%M"))
    else:
        report = replay_run(cfg, start, end, start.strftime("%H:%M"))
    if report is None:
        print("指定时间范围内没有找到日志。")
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(report_to_text(report))
        if args.verbose:
            print("\n--- JSON ---")
            print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.send:
        payload = build_feishu_payload(report, cfg)
        send_feishu(payload, cfg, dry_run=args.dry_run)
        print("已发送飞书卡片。")
    return 0


def cmd_test(args: argparse.Namespace, cfg: Dict[str, Any]) -> int:
    now = datetime.now()
    projects = cfg.get("projects") or ["maa"]
    if "maa" not in projects and "maaend" in projects:
        project = MaaEndProject(cfg)
        instance = project.instance(
            str((cfg.get("maaend") or {}).get("instance") or "")
        )
        samples = [
            "VisitFriendsMain",
            "DijiangRewards",
            "ProtocolSpaceSchedule",
            "DailyRewardStart",
        ]
        run = Run.create(
            now.strftime("%Y-%m-%dT%H:%M"),
            now,
            [
                ExpectedTask(
                    key=entry,
                    base_label=project.label_for_entry(entry),
                    display=project.label_for_entry(entry),
                )
                for entry in samples
            ],
        )
        run.start_time = now - timedelta(minutes=12, seconds=5)
        run.end_time = now
        run.all_done = True
        for index, task in enumerate(run.tasks):
            task.begin(run.start_time + timedelta(minutes=index))
            task.complete(run.start_time + timedelta(minutes=index + 1))
        report = build_report(
            run, cfg, project="maaend", instance=instance.name if instance else ""
        )
        report["log_path"] = str(maaend_paths(cfg)["log_dir"])
        payload = build_feishu_payload(report, cfg)
        if args.dry_run:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        send_feishu(payload, cfg)
        print("测试消息已发送。")
        return 0

    run = Run.create(
        now.strftime("%Y-%m-%dT%H:%M"),
        now,
        [
            ExpectedTask("startup", "开始唤醒", "开始唤醒"),
            ExpectedTask("recruit", "自动公招", "自动公招"),
            ExpectedTask("infrast", "基建换班", "基建换班"),
            ExpectedTask("fight", "刷理智", "刷理智（1-7）", "1-7"),
            ExpectedTask("mall", "收取信用及购物", "收取信用及购物"),
            ExpectedTask("award", "领取奖励", "领取奖励"),
            ExpectedTask("switchTheme", "更换主题", "更换主题"),
        ],
    )
    run.start_time = now - timedelta(minutes=38, seconds=24)
    run.end_time = now
    run.all_done = True
    for index, task in enumerate(run.tasks):
        task.begin(run.start_time + timedelta(minutes=index))
        task.complete(run.start_time + timedelta(minutes=index + 1))
    report = build_report(run, cfg)
    report["sanity"] = "101 → 4"
    payload = build_feishu_payload(report, cfg)
    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    send_feishu(payload, cfg)
    print("测试消息已发送。")
    return 0


def _pid_for_maa(cfg: Dict[str, Any]) -> Optional[int]:
    app_path = str(cfg["maa"].get("app_path") or MAA_APP_PATH)
    try:
        proc = subprocess.run(
            ["/usr/bin/pgrep", "-f", app_path],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return None
        return int(proc.stdout.split()[0])
    except Exception:  # noqa: BLE001
        return None


def cmd_doctor(args: argparse.Namespace, cfg: Dict[str, Any]) -> int:
    if getattr(args, "launchd", False):
        fd, out_path = tempfile.mkstemp(prefix="maa-doctor-", suffix=".out")
        os.close(fd)
        label = "com.jarvan.maa-notify.doctor.%d" % os.getpid()
        try:
            subprocess.run(
                [
                    "/bin/launchctl",
                    "submit",
                    "-l",
                    label,
                    "-o",
                    out_path,
                    "--",
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--config",
                    str(Path(args.config).resolve()),
                    "doctor",
                ],
                check=False,
            )
            time.sleep(3)
            text = Path(out_path).read_text(encoding="utf-8", errors="replace")
            print(text)
            launchd_ok = ("MAA 日志权限：OK" in text) or ("MaaEnd 日志：OK" in text)
        finally:
            subprocess.run(
                ["/bin/launchctl", "remove", label],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            try:
                os.unlink(out_path)
            except OSError:
                pass
        return 0 if launchd_ok else 1

    projects = cfg.get("projects") or ["maa"]
    print("Python：%s" % sys.executable)
    print("Python.app：%s" % python_app_path())
    ok = True
    if "maa" in projects:
        ok, path, error = check_maa_access(cfg)
        print("MAA 容器：%s" % MAA_CONTAINER)
        if ok:
            print("MAA 日志权限：OK")
        else:
            print("MAA 日志权限：DENIED")
            print("  路径：%s" % path)
            print("  错误：%s" % error)
            print()
            print(access_help_text())
            if args.open_settings:
                subprocess.run(
                    [
                        "/usr/bin/open",
                        "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
                    ],
                    check=False,
                )
        print(
            "MAA 定时：%s%s"
            % (
                ", ".join(
                    "%02d:%02d" % item
                    for item in effective_schedule_for(
                        cfg, "maa", load_state(STATE_PATH, datetime.now())
                    )
                ),
                "（随机拉起）" if random_launch_enabled(cfg, "maa") else "",
            )
        )
    if "maaend" in projects:
        ok_end, path_end, error_end = check_maaend_access(cfg)
        print("MaaEnd 日志：%s" % ("OK" if ok_end else "DENIED"))
        if not ok_end:
            print("  路径：%s" % path_end)
            print("  错误：%s" % error_end)
        else:
            instance = MaaEndProject(cfg).instance(
                str((cfg.get("maaend") or {}).get("instance") or "")
            )
            print("MaaEnd 实例：%s" % (instance.name if instance else "未找到"))
            print(
                "MaaEnd 定时：%s%s"
                % (
                    ", ".join(
                        "%02d:%02d" % item
                        for item in effective_schedule_for(
                            cfg,
                            "maaend",
                            load_state(APP_SUPPORT / "state-maaend.json", datetime.now()),
                        )
                    )
                    or "未配置",
                    "（随机拉起）" if random_launch_enabled(cfg, "maaend") else "",
                )
            )
        ok = ok and ok_end
    if feishu_configured(cfg):
        print("飞书 Webhook：已配置")
    else:
        print("飞书 Webhook：未配置（当前只会写日志，不会发消息）")
    state = screen_state()
    print("屏幕：%s" % screen_state_text(state))
    print(
        "自动唤醒：%s（提前 %ss）"
        % (
            "开启" if cfg["policy"].get("wake_screen", True) else "关闭",
            cfg["policy"].get("wake_lead_seconds", 60),
        )
    )
    if Path(CAFFEINATE_BIN).exists():
        print("防睡眠：caffeinate 可用")
    else:
        print("防睡眠：找不到 %s" % CAFFEINATE_BIN)
    if "maa" in projects:
        print("状态文件：%s" % STATE_PATH)
    if "maaend" in projects:
        print("终末地状态文件：%s" % (APP_SUPPORT / "state-maaend.json"))
    return 0 if ok else 1


def cmd_wake(args: argparse.Namespace, cfg: Dict[str, Any]) -> int:
    before = screen_state()
    woke: Optional[bool] = None
    if args.test:
        woke = wake_display()
    after = screen_state() if args.test else before
    data = {
        "caffeinate": Path(CAFFEINATE_BIN).exists(),
        "enabled": bool(cfg["policy"].get("wake_screen", True)),
        "before": before,
        "woke": woke,
        "after": after,
    }
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        print("caffeinate：%s" % ("可用" if data["caffeinate"] else "缺失"))
        print("自动唤醒：%s" % ("开启" if data["enabled"] else "关闭"))
        print("当前屏幕：%s" % screen_state_text(after))
        if args.test:
            print("唤醒结果：%s" % ("成功" if woke else "失败"))
    return 0


def cmd_maaend_update(args: argparse.Namespace, cfg: Dict[str, Any]) -> int:
    section = cfg.get("maaend") or {}
    app = expand_path(section.get("app_path") or MAAEND_APP_PATH)
    cache = expand_path(section.get("update_cache_dir") or MAAEND_UPDATE_CACHE)
    installed = maaend_app_version(app)
    cached = maaend_cached_updates(cache)
    pending = find_pending_maaend_update(cfg)
    data: Dict[str, Any] = {
        "app": str(app),
        "installed": installed,
        "cache_dir": str(cache),
        "cached": [
            {"path": str(item["path"]), "version": item["version"]} for item in cached
        ],
        "pending": (
            {"path": str(pending["path"]), "version": pending["version"]}
            if pending
            else None
        ),
        "auto_install": bool(section.get("auto_install_update")),
        "result": None,
    }
    if not args.check and pending is not None:
        data["result"] = install_maaend_update(
            pending,
            relaunch=not args.no_relaunch,
            dry_run=args.dry_run,
        )
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    print("已安装：%s" % (installed or "未知"))
    print("缓存目录：%s（%d 个 DMG）" % (cache, len(cached)))
    if pending is None:
        print("没有待安装的新版本")
        return 0
    print("待安装：%s → %s" % (pending["path"].name, pending["version"]))
    if args.check:
        return 0
    result = data["result"] or {}
    if result.get("installed"):
        print(
            "安装成功：%s%s"
            % (result["version"], "，已重新启动" if result.get("relaunched") else "")
        )
        return 0
    print("安装失败：%s" % (result.get("error") or "未知错误"), file=sys.stderr)
    return 1


def _maaend_status(cfg: Dict[str, Any]) -> Dict[str, Any]:
    state = load_state(APP_SUPPORT / "state-maaend.json", datetime.now())
    instance = state.get("instance") or ""
    if not instance:
        found = MaaEndProject(cfg).instance(
            str((cfg.get("maaend") or {}).get("instance") or "")
        )
        instance = found.name if found else ""
    access_ok, access_path, _ = check_maaend_access(cfg)
    pid = None
    app_path = str((cfg.get("maaend") or {}).get("app_path") or MAAEND_APP_PATH)
    try:
        proc = subprocess.run(
            ["/usr/bin/pgrep", "-f", app_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            text=True,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            pid = int(proc.stdout.split()[0])
    except Exception:  # noqa: BLE001
        pid = None
    active = Run.from_dict(state["active"]) if state.get("active") else None
    active_payload = active.to_dict() if active else None
    if active is not None:
        counts = active.counts()
        active_payload = dict(active_payload or {})
        active_payload["counts"] = counts
    return {
        "running": pid is not None,
        "pid": pid,
        "access_ok": access_ok,
        "access_path": access_path,
        "instance": instance,
        "schedule": [
            "%02d:%02d" % item for item in effective_schedule_for(cfg, "maaend", state)
        ],
        "random_launch": random_launch_enabled(cfg, "maaend"),
        "active": active_payload,
        "last_run": state.get("last_run"),
    }


def cmd_status(args: argparse.Namespace, cfg: Dict[str, Any]) -> int:
    projects = cfg.get("projects") or ["maa"]
    state = load_state(STATE_PATH, datetime.now())
    pid = _pid_for_maa(cfg)
    schedule = effective_schedule_for(cfg, "maa", state)
    active = Run.from_dict(state["active"]) if state.get("active") else None
    last = state.get("last_run")
    pending = state.get("pending") or []

    if args.json:
        print(
            json.dumps(
                {
                    "maa_pid": pid,
                    "maa_running": pid is not None,
                    "schedule": ["%02d:%02d" % item for item in schedule],
                    "random_launch": random_launch_enabled(cfg, "maa"),
                    "active": active.to_dict() if active else None,
                    "last_run": last,
                    "pending": len(pending),
                    "maaend": _maaend_status(cfg),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    lines: List[str] = []
    if "maa" in projects:
        access_ok, access_path, _ = check_maa_access(cfg)
        lines.append("MAA 进程：%s" % ("运行中 (PID %s)" % pid if pid else "未运行"))
        lines.append(
            "MAA 日志权限：%s" % ("OK" if access_ok else "DENIED (%s)" % access_path)
        )
        lines.append(
            "MAA 定时：%s%s"
            % (
                ", ".join("%02d:%02d" % item for item in schedule),
                "（随机拉起）" if random_launch_enabled(cfg, "maa") else "",
            )
        )
        auto_start = bool(cfg["policy"].get("auto_start_maa", False))
        auto_quit = bool(cfg["policy"].get("auto_quit_maa", False))
        lines.append(
            "自动启停 MAA：%s（提前 %s 分钟启动，结束后 %s 秒退出）"
            % (
                "开启" if auto_start and auto_quit else "关闭",
                cfg["policy"].get("auto_start_lead_minutes", 5),
                cfg["policy"].get("auto_quit_delay_seconds", 60),
            )
        )
        if active:
            counts = active.counts()
            lines.append(
                "当前运行：%s，已开始 %s，任务 %d/%d"
                % (
                    active.slot_key,
                    fmt_duration(
                        (
                            datetime.now() - (active.start_time or datetime.now())
                        ).total_seconds()
                    ),
                    counts["completed"],
                    counts["total"],
                )
            )
        else:
            lines.append("当前运行：空闲")
        if last:
            lines.append(
                "上次结果：%s %s，%d/%d 完成"
                % (
                    last.get("date", ""),
                    last.get("slot", ""),
                    last.get("counts", {}).get("completed", 0),
                    last.get("counts", {}).get("total", 0),
                )
            )
            for item in last.get("failed_displays", []):
                lines.append("  失败：%s" % item)
        else:
            lines.append("上次结果：暂无")
        lines.append("待发送：%d" % len(pending))
        lines.append("状态文件：%s" % STATE_PATH)

    if "maaend" in projects:
        summary = _maaend_status(cfg)
        if lines:
            lines.append("")
        lines.append("终末地进程：%s" % ("运行中" if summary["running"] else "未运行"))
        lines.append(
            "终末地日志：%s"
            % (
                "OK"
                if summary["access_ok"]
                else "DENIED (%s)" % summary["access_path"]
            )
        )
        lines.append("终末地实例：%s" % (summary["instance"] or "未找到"))
        lines.append(
            "终末地定时：%s%s"
            % (
                ", ".join(summary["schedule"]) if summary["schedule"] else "未配置",
                "（随机拉起）" if summary.get("random_launch") else "",
            )
        )
        if summary["active"]:
            counts = summary["active"].get("counts") or {}
            lines.append(
                "终末地当前运行：%s，任务 %s/%s"
                % (
                    summary["active"].get("slot_key", ""),
                    counts.get("completed", 0),
                    counts.get("total", 0),
                )
            )
        else:
            lines.append("终末地当前运行：空闲")
        last_endfield = summary["last_run"]
        if last_endfield:
            lines.append(
                "终末地上次结果：%s %s，%d/%d 完成"
                % (
                    last_endfield.get("date", ""),
                    last_endfield.get("slot", ""),
                    last_endfield.get("counts", {}).get("completed", 0),
                    last_endfield.get("counts", {}).get("total", 0),
                )
            )
        else:
            lines.append("终末地上次结果：暂无")

    lines.append("配置文件：%s" % args.config)
    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_runtimes(
    cfg: Dict[str, Any], config_path: Path, dry_run: bool = False
) -> List[Watcher]:
    names = cfg.get("projects") or ["maa"]
    if isinstance(names, str):
        names = [names]
    runtimes: List[Watcher] = []
    if "maa" in names:
        runtimes.append(Watcher(cfg, config_path, dry_run))
    if "maaend" in names:
        runtimes.append(MaaEndWatcher(cfg, config_path, dry_run))
    if not runtimes:
        runtimes.append(Watcher(cfg, config_path, dry_run))
    return runtimes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="MAA 运行状态监控（只读日志，飞书推送）"
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help="配置文件路径（默认与脚本同目录的 config.json）",
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印，不发送、不启停 App")
    parser.add_argument("--verbose", action="store_true", help="输出 debug 日志")
    parser.add_argument(
        "--state-dir",
        default="",
        help="状态/历史/日志目录（默认 ~/Library/Application Support/MaaNotify）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--dry-run",
        action="store_true",
        default=argparse.SUPPRESS,
        help="只打印，不发送、不启停 App",
    )

    sub.add_parser("watch", parents=[common], help="常驻监控（launchd 使用）")
    status = sub.add_parser("status", parents=[common], help="查看当前状态")
    status.add_argument("--json", action="store_true")

    replay = sub.add_parser("replay", parents=[common], help="回放历史日志")
    replay.add_argument(
        "--project", choices=["maa", "maaend"], default="maa", help="回放哪个项目"
    )
    replay.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    replay.add_argument("--slot", default="07:02")
    replay.add_argument("--from", dest="from_time", default="")
    replay.add_argument("--to", dest="to_time", default="")
    replay.add_argument("--json", action="store_true")
    replay.add_argument("--send", action="store_true")

    report = sub.add_parser("report", parents=[common], help="回放并（可选）重发某场结果")
    report.add_argument(
        "--project", choices=["maa", "maaend"], default="maa", help="回放哪个项目"
    )
    report.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    report.add_argument("--slot", default="07:02")
    report.add_argument("--from", dest="from_time", default="")
    report.add_argument("--to", dest="to_time", default="")
    report.add_argument("--json", action="store_true")
    report.add_argument("--send", action="store_true")

    sub.add_parser("schedule", parents=[common], help="输出当前生效的定时（JSON）")

    sync_schedule = sub.add_parser(
        "sync-maa-schedule",
        parents=[common],
        help="把定时数组写入 MAA（会退出/重启 MAA）",
    )
    sync_schedule.add_argument(
        "--times",
        required=True,
        help='逗号分隔的定时，例如 "07:02,19:01"',
    )
    sync_schedule.add_argument(
        "--no-restart",
        action="store_true",
        help="写入后不重新启动 MAA",
    )

    sync_end = sub.add_parser(
        "sync-maaend-schedule",
        parents=[common],
        help="把定时写入 MaaEnd 的实例定时策略（需先退出 MaaEnd）",
    )
    sync_end.add_argument("--times", required=True, help='逗号分隔，例如 "07:05,19:05"')
    sync_end.add_argument("--instance", default="", help="MXU 实例名；默认用配置里的实例")
    sync_end.add_argument(
        "--restart",
        action="store_true",
        help="如果 MaaEnd 正在运行，先退出、写入后再重新打开",
    )

    sub.add_parser("test", parents=[common], help="发送一张测试卡片")

    restart = sub.add_parser(
        "restart-maa",
        parents=[common],
        help="重启 MAA（让已下载/待安装的更新生效）",
    )
    restart.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    restart.add_argument(
        "--timeout",
        type=int,
        default=15,
        help="等待 MAA 退出的秒数，默认 15",
    )

    maaend_update = sub.add_parser(
        "maaend-update",
        parents=[common],
        help="安装 MXU 已下载的 MaaEnd 新版本（macOS 只能整包替换）",
    )
    maaend_update.add_argument("--check", action="store_true", help="只检查，不安装")
    maaend_update.add_argument(
        "--no-relaunch", action="store_true", help="安装后不重新启动 MaaEnd"
    )
    maaend_update.add_argument("--json", action="store_true")

    wake = sub.add_parser("wake", parents=[common], help="查看屏幕状态，可选唤醒")
    wake.add_argument("--test", action="store_true", help="主动唤醒一次显示器")
    wake.add_argument("--json", action="store_true")

    doctor = sub.add_parser("doctor", parents=[common], help="检查日志权限和配置")
    doctor.add_argument("--open", dest="open_settings", action="store_true", help="打开完全磁盘访问设置")
    doctor.add_argument("--launchd", action="store_true", help="在 launchd 上下文中实测一次权限")
    return parser


def cmd_schedule(args: argparse.Namespace, cfg: Dict[str, Any]) -> int:
    projects = cfg.get("projects") or ["maa"]
    project = "maaend" if "maaend" in projects and "maa" not in projects else "maa"
    state_path = APP_SUPPORT / "state-maaend.json" if project == "maaend" else STATE_PATH
    slots = effective_schedule_for(
        cfg, project, load_state(state_path, datetime.now())
    )
    print(json.dumps(["%02d:%02d" % item for item in slots], ensure_ascii=False))
    return 0


def cmd_sync_maaend_schedule(args: argparse.Namespace, cfg: Dict[str, Any]) -> int:
    values = [item.strip() for item in str(args.times).split(",") if item.strip()]
    slots = parse_schedule_times(values)
    if not slots:
        print("定时格式不正确，应为 HH:MM,HH:MM", file=sys.stderr)
        return 2
    ok, message = sync_maaend_schedule(
        cfg, slots, args.instance, restart=getattr(args, "restart", False)
    )
    print(message)
    return 0 if ok else 1


def cmd_sync_maa_schedule(args: argparse.Namespace, cfg: Dict[str, Any]) -> int:
    values = [item.strip() for item in str(args.times).split(",") if item.strip()]
    slots = parse_schedule_times(values)
    if not slots:
        print("定时格式不正确，应为 HH:MM,HH:MM", file=sys.stderr)
        return 2
    try:
        items = write_maa_schedule(cfg, slots, restart=not args.no_restart)
    except Exception as exc:  # noqa: BLE001
        print("写入 MAA 定时失败：%s" % exc, file=sys.stderr)
        return 1
    print(
        json.dumps(
            ["%02d:%02d" % (item["hour"], item["minute"]) for item in items],
            ensure_ascii=False,
        )
    )
    return 0


def cmd_restart_maa(args: argparse.Namespace, cfg: Dict[str, Any]) -> int:
    result = restart_maa(
        cfg,
        dry_run=bool(getattr(args, "dry_run", False)),
        wait_seconds=max(1, int(getattr(args, "timeout", 15) or 15)),
    )
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False))
    elif getattr(args, "dry_run", False):
        print(
            "dry-run：将%s MAA，使其应用更新。"
            % ("退出并重新启动" if result["was_running"] else "启动")
        )
    elif result.get("ok"):
        print(
            "MAA 已重启，新进程已启动。"
            if result["was_running"]
            else "MAA 未在运行，已启动。"
        )
    else:
        print(
            "重启 MAA 失败：%s" % (result.get("error") or "未知错误"),
            file=sys.stderr,
        )
    return 0 if result.get("ok") else 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.state_dir:
        global APP_SUPPORT, STATE_PATH, HISTORY_PATH, LOG_DIR, LOG_PATH
        APP_SUPPORT = expand_path(args.state_dir)
        STATE_PATH = APP_SUPPORT / "state.json"
        HISTORY_PATH = APP_SUPPORT / "runs.jsonl"
        LOG_DIR = APP_SUPPORT / "logs"
        LOG_PATH = LOG_DIR / "maa-notify.log"
    setup_logging(args.verbose)
    config_path = expand_path(args.config)
    try:
        cfg = load_config(config_path)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print("配置文件不是合法 JSON：%s" % exc, file=sys.stderr)
        return 2

    try:
        if args.command == "watch":
            runtimes = build_runtimes(cfg, config_path, dry_run=args.dry_run)
            if len(runtimes) == 1:
                runtimes[0].run_forever()
            else:
                Runner(runtimes).run_forever()
            return 0
        if args.command == "status":
            return cmd_status(args, cfg)
        if args.command in ("replay", "report"):
            return cmd_replay(args, cfg)
        if args.command == "schedule":
            return cmd_schedule(args, cfg)
        if args.command == "sync-maa-schedule":
            return cmd_sync_maa_schedule(args, cfg)
        if args.command == "sync-maaend-schedule":
            return cmd_sync_maaend_schedule(args, cfg)
        if args.command == "maaend-update":
            return cmd_maaend_update(args, cfg)
        if args.command == "restart-maa":
            return cmd_restart_maa(args, cfg)
        if args.command == "wake":
            return cmd_wake(args, cfg)
        if args.command == "test":
            return cmd_test(args, cfg)
        if args.command == "doctor":
            return cmd_doctor(args, cfg)
    except FeishuError as exc:
        print("消息发送失败：%s" % exc, file=sys.stderr)
        return 1
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
