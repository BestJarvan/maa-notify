#!/usr/bin/env python3
"""抓一次 MaaEnd 被拉起的现场，然后退出。

用法：python3 scripts/maaend-launch-forensics.py
- 每 50ms 扫一次进程；看到新的 MaaEnd PID 就记录：
  - MaaEnd 的 argv / 父进程链
  - 最近 10 秒出现过的 osascript（完整 argv、父进程链）
  - DeepSeek Harness 进程、LaunchAgents、最近的系统日志
- 记录到 logs/maaend-launch-forensics-*.log 后退出。
不杀进程、不安装 LaunchAgent、不改系统设置。
"""
import ctypes
import datetime as dt
import os
import subprocess
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(ROOT, "logs")
POLL = 0.05
RECENT_SECONDS = 10

libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
libproc.proc_listallpids.restype = ctypes.c_int
libproc.proc_pidinfo.restype = ctypes.c_int
libc = ctypes.CDLL("/usr/lib/libc.dylib", use_errno=True)

class BsdInfo(ctypes.Structure):
    _fields_ = [
        ("pbi_flags", ctypes.c_uint32),
        ("pbi_status", ctypes.c_uint32),
        ("pbi_xstatus", ctypes.c_uint32),
        ("pbi_pid", ctypes.c_uint32),
        ("pbi_ppid", ctypes.c_uint32),
        ("pbi_uid", ctypes.c_uint32),
        ("pbi_gid", ctypes.c_uint32),
        ("pbi_ruid", ctypes.c_uint32),
        ("pbi_rgid", ctypes.c_uint32),
        ("pbi_svuid", ctypes.c_uint32),
        ("pbi_svgid", ctypes.c_uint32),
        ("rfu", ctypes.c_uint32),
        ("comm", ctypes.c_char * 16),
        ("name", ctypes.c_char * 32),
        ("nfiles", ctypes.c_uint32),
        ("pgid", ctypes.c_uint32),
        ("pjobc", ctypes.c_uint32),
        ("tdev", ctypes.c_uint32),
        ("tpgid", ctypes.c_uint32),
        ("nice", ctypes.c_int32),
        ("sec", ctypes.c_uint64),
        ("usec", ctypes.c_uint64),
    ]

def all_pids():
    buf = (ctypes.c_int * 8192)()
    n = libproc.proc_listallpids(buf, ctypes.sizeof(buf))
    return [buf[i] for i in range(max(0, n))]

def info(pid):
    b = BsdInfo()
    if libproc.proc_pidinfo(pid, 3, 0, ctypes.byref(b), ctypes.sizeof(b)) <= 0:
        return None
    comm = b.comm.decode("utf-8", "replace").rstrip("\x00")
    name = b.name.decode("utf-8", "replace").rstrip("\x00")
    return {"pid": pid, "ppid": b.pbi_ppid, "comm": comm, "name": name}

def argv(pid):
    mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2
    size = ctypes.c_size_t(65536)
    buf = ctypes.create_string_buffer(size.value)
    if libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0) != 0:
        return []
    raw = buf.raw[: size.value]
    parts = [p.decode("utf-8", "replace") for p in raw.split(b"\x00") if p]
    return parts[:24]

def ancestors(pid, limit=8):
    out = []
    seen = set()
    while pid and pid not in seen and len(out) < limit:
        seen.add(pid)
        it = info(pid)
        if not it:
            break
        it["argv"] = argv(pid)
        out.append(it)
        pid = it["ppid"]
    return out

def run(cmd, timeout=8):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
    except Exception as exc:  # noqa: BLE001
        return "ERROR: %s" % exc

def snapshot(reason, maa_pid, recent):
    now = dt.datetime.now()
    lines = [
        "=" * 78,
        "time: %s" % now.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
        "reason: %s" % reason,
        "MaaEnd pid: %s" % maa_pid,
        "",
        "## MaaEnd / osascript / DSH processes (PPID + argv)",
    ]
    for pid in all_pids():
        it = info(pid)
        if not it:
            continue
        hay = (it["comm"] + " " + it["name"] + " " + " ".join(argv(pid))).lower()
        if any(k in hay for k in ("maaend", "osascript", "deepseek harness", "deepseek harnes")):
            chain = ancestors(pid)
            lines.append("- " + " -> ".join(
                "%s(%s)" % (a["name"] or a["comm"], a["pid"]) for a in chain
            ))
            for a in chain:
                lines.append("    pid=%s ppid=%s name=%s argv=%s" % (
                    a["pid"], a["ppid"], a["name"] or a["comm"], " ".join(a["argv"])
                ))
    lines += ["", "## Recent osascript sightings (last %ss)" % RECENT_SECONDS]
    cutoff = time.time() - RECENT_SECONDS
    for t, pid, chain in recent:
        if t < cutoff:
            continue
        lines.append("- %s pid=%s chain=%s" % (
            dt.datetime.fromtimestamp(t).strftime("%H:%M:%S.%f")[:-3],
            pid,
            " -> ".join("%s(%s)" % (a["name"] or a["comm"], a["pid"]) for a in chain),
        ))
        for a in chain:
            lines.append("    argv=%s" % " ".join(a["argv"]))
    lines += [
        "",
        "## launchctl (filtered)",
        run(["/bin/launchctl", "list"]),
        "",
        "## pgrep",
        run(["/usr/bin/pgrep", "-fl", "MaaEnd|osascript|DeepSeek Harness"]),
        "",
        "## unified log (last 15s)",
        run([
            "/usr/bin/log", "show", "--last", "15s", "--style", "compact",
            "--predicate",
            'process == "osascript" OR process == "MaaEnd" OR eventMessage CONTAINS[c] "MaaEnd"',
        ], timeout=15),
        "",
        "## MaaNotify state/log",
        "state-maaend.json:",
        run(["/bin/cat", os.path.expanduser(
            "~/Library/Application Support/MaaNotify/menuapp/state/state-maaend.json"
        )]),
        "watcher.log tail:",
        run(["/usr/bin/tail", "-40", os.path.expanduser(
            "~/Library/Application Support/MaaNotify/menuapp/watcher.log"
        )]),
        "",
    ]
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.join(LOG_DIR, "maaend-launch-forensics-%s.log" % now.strftime("%Y%m%d-%H%M%S"))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("captured: %s" % path)
    return path

def maaend_pids():
    out = set()
    for pid in all_pids():
        it = info(pid)
        if it and (it["name"] == "MaaEnd" or it["comm"] == "MaaEnd"):
            out.add(pid)
    return out

def main():
    os.makedirs(LOG_DIR, exist_ok=True)
    print("watching for MaaEnd launch; log dir: %s" % LOG_DIR, flush=True)
    baseline = maaend_pids()
    print("baseline MaaEnd pids: %s" % sorted(baseline), flush=True)
    recent = []
    while True:
        now = time.time()
        # Record short-lived osascript before it exits.
        for pid in all_pids():
            it = info(pid)
            if it and (it["name"] == "osascript" or it["comm"] == "osascript"):
                if not any(p == pid for _, p, _ in recent):
                    chain = ancestors(pid)
                    recent.append((now, pid, chain))
                    print("osascript pid=%s chain=%s" % (
                        pid, " -> ".join("%s(%s)" % (a["name"] or a["comm"], a["pid"]) for a in chain)
                    ), flush=True)
        recent = [x for x in recent if x[0] > now - RECENT_SECONDS][-40:]
        current = maaend_pids()
        new = current - baseline
        if new:
            snapshot("new MaaEnd appeared", sorted(new)[0], recent)
            return
        baseline = current
        time.sleep(POLL)

if __name__ == "__main__":
    main()
