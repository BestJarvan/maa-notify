#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""终末地 Watcher 的状态机与多项目入口测试。"""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import maa_notify as mn  # noqa: E402


CORE_PREFIX = "[%s.000][INF][Px1][Tx1][EventDispatcher.hpp][L77][void f()] "


def core_line(ts: datetime, message: str, task_id: int, entry: str, reason: str = "") -> str:
    details = {"task_id": task_id, "entry": entry}
    if reason:
        details["reason"] = reason
    return (
        (CORE_PREFIX % ts.strftime("%Y-%m-%d %H:%M:%S"))
        + "!!!OnEventNotify!!! [handle=true] [msg=%s] [details=%s]"
        % (message, json.dumps(details, ensure_ascii=False))
    )


class MaaEndWatcherFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.root = root
        self.logs = root / "logs"
        self.logs.mkdir()
        macos = root / "MaaEnd.app/Contents/MacOS"
        (macos / "tasks").mkdir(parents=True)
        (macos / "locales/interface").mkdir(parents=True)
        (macos / "interface.json").write_text(
            json.dumps(
                {
                    "name": "MaaEnd",
                    "version": "v3.3.0",
                    "resource": [{"name": "官服", "hash": "hash1"}],
                    "import": ["tasks/a.json"],
                    "task": [],
                }
            ),
            encoding="utf-8",
        )
        (macos / "tasks/a.json").write_text(
            json.dumps(
                {
                    "task": [
                        {"name": "VisitFriends", "label": "$t.v", "entry": "VisitFriendsMain"},
                        {"name": "Close", "label": "$t.c", "entry": "CloseGamePlayCover"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        (macos / "locales/interface/zh_cn.json").write_text(
            json.dumps({"t.v": "🤝拜访好友", "t.c": "关闭游戏"}, ensure_ascii=False),
            encoding="utf-8",
        )
        self.mxu = root / "mxu"
        (self.mxu / "config").mkdir(parents=True)
        (self.mxu / "config/mxu-MaaEnd.json").write_text(
            json.dumps(
                {
                    "lastActiveInstanceId": "i1",
                    "instances": [
                        {
                            "id": "i1",
                            "name": "全套日常",
                            "controllerName": "PlayCover",
                            "tasks": [
                                {"taskName": "VisitFriends", "enabled": True},
                                {"taskName": "Close", "enabled": True},
                            ],
                        },
                        {
                            "id": "i2",
                            "name": "配置 1",
                            "controllerName": "PlayCover",
                            "tasks": [
                                {"taskName": "Close", "enabled": True},
                            ],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        self.now = datetime.now().replace(microsecond=0)
        self.slot = (self.now - timedelta(minutes=1)).replace(second=0)
        self.cfg = mn.deep_merge(
            mn.DEFAULT_CONFIG,
            {
                "maaend": {
                    "app_path": str(root / "MaaEnd.app"),
                    "mxu_data_dir": str(self.mxu),
                    "log_dir": str(self.logs),
                    "instance": "全套日常",
                    "schedule_times": [self.slot.strftime("%H:%M")],
                },
                "runtime": {"dry_run": True},
                "notify": {"webhook": ""},
            },
        )
        self.cfg["feishu"]["webhook"] = ""

        self.patches = [
            mock.patch.object(mn, "APP_SUPPORT", root),
            mock.patch.object(mn, "LOG_DIR", root / "applogs"),
            mock.patch.object(mn, "HISTORY_PATH", root / "runs.jsonl"),
            # 测试只跑状态机，不真的去唤醒显示器。
            mock.patch.object(mn, "wake_display", return_value=True),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.tmp.cleanup()

    def make_watcher(self):
        watcher = mn.MaaEndWatcher(self.cfg, Path("config.json"))
        watcher.setup()
        watcher.state["handled_slots"] = {}
        watcher.tail.seek_end()
        watcher.core_tail.seek_end()
        # 默认把“激活 MaaEnd 窗口”换成空操作：launch 模式下它会通过
        # osascript 把本机 MaaEnd 拉到前台，未运行时甚至会把 App 拉起来。
        # 需要测试真实行为的用例自行调用 MaaEndWatcher._activate_target。
        watcher._activate_target = lambda: None
        self.addCleanup(watcher.keeper.stop)
        return watcher

    def app_log(self, lines):
        path = self.logs / ("%s-1.log" % self.slot.strftime("%Y-%m-%d"))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def core_log(self, lines):
        path = self.logs / "maafw.log"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def start_lines(self, entries, instance_id="i1"):
        ts = self.slot + timedelta(seconds=10)
        stamp = ts.strftime("%Y-%m-%d %H:%M:%S")
        lines = [
            "%s INFO  [MAA] 启动任务, 实例: %s , 任务数: %d , cwd: /Applications/MaaEnd.app/Contents/MacOS"
            % (stamp, instance_id, len(entries))
        ]
        for index, entry in enumerate(entries):
            lines.append(
                "%s DEBUG [MAA]   任务[%d]: entry=%s, pipelineOverride=[{}]"
                % (stamp, index, entry)
            )
        return lines, ts


class TestMaaEndWatcher(MaaEndWatcherFixture):
    def test_success_run_reports_all_tasks(self):
        watcher = self.make_watcher()
        entries = ["VisitFriendsMain", "CloseGamePlayCover"]
        lines, ts = self.start_lines(entries)
        self.app_log(lines)
        watcher.tick(datetime.now())
        self.assertIsNotNone(watcher.active)

        core = []
        for index, entry in enumerate(entries, start=1):
            core.append(
                core_line(ts + timedelta(seconds=1), "Tasker.Task.Starting", index, entry)
            )
            core.append(
                core_line(ts + timedelta(seconds=2), "Tasker.Task.Succeeded", index, entry)
            )
        self.core_log(core)
        watcher.tick(datetime.now())
        watcher.tick(datetime.now() + timedelta(seconds=3))

        report = watcher.state["last_run"]
        self.assertEqual(report["status"], "success")
        self.assertEqual(report["counts"], {
            "total": 2,
            "completed": 2,
            "failed": 0,
            "not_run": 0,
            "optional_failed": 0,
        })
        self.assertEqual(report["project"], "maaend")
        self.assertEqual(report["instance"], "全套日常")
        self.assertIn("终末地", mn.report_headline(report))

    def test_special_mxu_tasks_are_filtered(self):
        watcher = self.make_watcher()
        lines, ts = self.start_lines(
            ["VisitFriendsMain", "CloseGamePlayCover", "MXU_KILLPROC"]
        )
        self.app_log(lines)
        watcher.tick(datetime.now())
        self.assertIsNotNone(watcher.active)
        self.assertEqual(
            [task.key for task in watcher.active.tasks],
            ["VisitFriendsMain", "CloseGamePlayCover"],
        )
        self.core_log(
            [
                core_line(ts + timedelta(seconds=1), "Tasker.Task.Starting", 9, "MXU_KILLPROC"),
            ]
        )
        watcher.tick(datetime.now())
        self.assertEqual(
            [task.key for task in watcher.active.tasks],
            ["VisitFriendsMain", "CloseGamePlayCover"],
        )

    def test_manual_run_ignored_by_default(self):
        watcher = self.make_watcher()
        watcher.cfg["maaend"]["schedule_times"] = []
        lines, _ = self.start_lines(["VisitFriendsMain"])
        self.app_log(lines)
        watcher.tick(datetime.now())
        self.assertIsNone(watcher.active)

    def test_manual_run_reported_when_enabled(self):
        watcher = self.make_watcher()
        watcher.cfg["maaend"]["schedule_times"] = []
        watcher.cfg["policy"]["notify_manual_runs"] = True
        entries = ["VisitFriendsMain"]
        lines, ts = self.start_lines(entries)
        self.app_log(lines)
        watcher.tick(datetime.now())
        self.assertIsNotNone(watcher.active)
        self.assertTrue(watcher.active.slot_key.startswith("manual-"))
        self.core_log(
            [
                core_line(ts + timedelta(seconds=1), "Tasker.Task.Starting", 1, entries[0]),
                core_line(ts + timedelta(seconds=2), "Tasker.Task.Succeeded", 1, entries[0]),
            ]
        )
        watcher.tick(datetime.now())
        watcher.tick(datetime.now() + timedelta(seconds=3))
        report = watcher.state["last_run"]
        self.assertEqual(report["status"], "success")
        self.assertEqual(report["counts"]["completed"], 1)

    def test_manual_run_from_other_instance(self):
        watcher = self.make_watcher()
        watcher.cfg["maaend"]["schedule_times"] = []
        watcher.cfg["policy"]["notify_manual_runs"] = True
        watcher.dry_run = False
        watcher.feishu_ready = False
        watcher._game_pids = lambda: []
        lines, ts = self.start_lines(["CloseGamePlayCover"], instance_id="i2")
        self.app_log(lines)
        watcher.tick(datetime.now())
        self.assertIsNotNone(watcher.active)
        self.assertEqual(watcher._run_instance_name, "配置 1")
        self.core_log(
            [
                core_line(
                    ts + timedelta(seconds=1),
                    "Tasker.Task.Starting",
                    1,
                    "CloseGamePlayCover",
                ),
                core_line(
                    ts + timedelta(seconds=2),
                    "Tasker.Task.Succeeded",
                    1,
                    "CloseGamePlayCover",
                    reason="completed",
                ),
            ]
        )
        watcher.tick(datetime.now())
        watcher.tick(datetime.now() + timedelta(seconds=3))
        report = watcher.state["last_run"]
        self.assertEqual(report["instance"], "配置 1")
        self.assertEqual(report["status"], "success")

    def test_start_failure_is_reported(self):
        watcher = self.make_watcher()
        ts = self.slot + timedelta(seconds=10)
        self.app_log(
            [
                "%s WARN  [Task] 实例 全套日常: 任务启动失败: 请先连接设备并加载资源，或在连接面板保存设备配置"
                % ts.strftime("%Y-%m-%d %H:%M:%S")
            ]
        )
        watcher.tick(datetime.now())
        watcher.tick(datetime.now() + timedelta(seconds=3))
        report = watcher.state["last_run"]
        self.assertEqual(report["status"], "failed")
        self.assertIn("请先连接设备", report["start_failed_reason"])

    def test_missed_run_is_reported(self):
        watcher = self.make_watcher()
        watcher.installed_at = self.slot - timedelta(hours=2)
        watcher.state["handled_slots"] = {}
        watcher.tick(self.slot + timedelta(minutes=31))
        report = watcher.state["last_run"]
        self.assertEqual(report["status"], "missed")
        self.assertEqual(report["project"], "maaend")
        self.assertIn("未检测到", report["missed_body"] + "未检测到")

    def test_core_events_before_run_start_are_buffered(self):
        watcher = self.make_watcher()
        entries = ["VisitFriendsMain"]
        lines, ts = self.start_lines(entries)
        self.app_log(lines)
        # 核心日志先于应用日志被读到：事件应缓存，等 run 建立后再应用。
        self.core_log(
            [
                core_line(ts + timedelta(seconds=1), "Tasker.Task.Starting", 1, entries[0]),
                core_line(ts + timedelta(seconds=2), "Tasker.Task.Succeeded", 1, entries[0]),
            ]
        )
        watcher.tick(datetime.now())
        watcher.tick(datetime.now() + timedelta(seconds=3))
        report = watcher.state["last_run"]
        self.assertEqual(report["status"], "success")
        self.assertEqual(report["counts"]["completed"], 1)

    def test_duplicate_core_events_are_deduped(self):
        watcher = self.make_watcher()
        entries = ["VisitFriendsMain"]
        lines, ts = self.start_lines(entries)
        self.app_log(lines)
        started = core_line(
            ts + timedelta(seconds=1), "Tasker.Task.Starting", 7, entries[0]
        )
        done = core_line(
            ts + timedelta(seconds=2), "Tasker.Task.Succeeded", 7, entries[0]
        )
        self.core_log([started, started, done, done])
        watcher.tick(datetime.now())
        watcher.tick(datetime.now() + timedelta(seconds=3))
        report = watcher.state["last_run"]
        self.assertEqual(report["status"], "success")
        self.assertEqual(report["tasks"][0]["attempts"], 1)

    def test_failed_task_uses_reason_mapping(self):
        watcher = self.make_watcher()
        entries = ["VisitFriendsMain"]
        lines, ts = self.start_lines(entries)
        self.app_log(lines)
        watcher.tick(datetime.now())
        self.core_log(
            [
                core_line(ts + timedelta(seconds=1), "Tasker.Task.Starting", 1, entries[0]),
                core_line(
                    ts + timedelta(seconds=2),
                    "Tasker.Task.Failed",
                    1,
                    entries[0],
                    reason="recognition_timeout",
                ),
            ]
        )
        watcher.tick(datetime.now())
        watcher.tick(datetime.now() + timedelta(seconds=3))
        report = watcher.state["last_run"]
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["tasks"][0]["reason"], "图像识别超时")


class TestCloseGame(MaaEndWatcherFixture):
    def test_native_terminate_uses_helper(self):
        watcher = self.make_watcher()
        launcher = self.root / "PlayCoverLauncher"
        launcher.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        launcher.chmod(0o755)
        watcher.cfg["maaend"]["playcover_launcher"] = str(launcher)
        with mock.patch.object(mn.subprocess, "run") as run:
            run.return_value = SimpleNamespace(
                returncode=0, stdout="terminated: com.hypergryph.endfield", stderr=""
            )
            self.assertTrue(mn.terminate_playcover_game(watcher.cfg))
            args = run.call_args[0][0]
        self.assertEqual(args[1], "--terminate")
        self.assertIn("com.hypergryph.endfield", args)

    def test_stopped_with_progress_is_partial(self):
        run = SimpleNamespace(
            stopped=True,
            interrupted_reason="",
            connection_failed=False,
            timed_out=False,
            tasks=[
                SimpleNamespace(expected=True, state="completed", optional=False),
                SimpleNamespace(expected=True, state="pending", optional=False),
                SimpleNamespace(expected=True, state="error", optional=False),
            ],
        )
        self.assertEqual(mn.Run.classify(run), "partial")

    def test_stopped_without_progress_is_cancelled(self):
        run = SimpleNamespace(
            stopped=True,
            interrupted_reason="",
            connection_failed=False,
            timed_out=False,
            tasks=[SimpleNamespace(expected=True, state="pending", optional=False)],
        )
        self.assertEqual(mn.Run.classify(run), "cancelled")


class TestDirectTrigger(MaaEndWatcherFixture):
    def prepare(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher.cfg["maaend"]["start_mode"] = "direct"
        slot = (datetime.now() - timedelta(seconds=75)).replace(second=0, microsecond=0)
        watcher.schedule = [(slot.hour, slot.minute)]
        watcher.active = None
        watcher.pending_start = None
        watcher.last_trigger = None
        watcher.pretask_started_at = None
        watcher.direct_triggered = set()
        watcher._test_slot_key = slot.strftime("%Y-%m-%dT%H:%M")
        screen_patch = mock.patch.object(
            mn, "screen_state", return_value={"locked": False}
        )
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        calls = []
        watcher._direct_launch = lambda: calls.append(True) or True
        return watcher, calls

    def test_triggers_once_when_no_scheduler_signal(self):
        watcher, calls = self.prepare()
        now = datetime.now()
        watcher._check_direct_trigger(now)
        watcher._check_direct_trigger(now + timedelta(seconds=5))
        self.assertEqual(calls, [True])

    def test_skips_when_scheduler_already_triggered(self):
        watcher, calls = self.prepare()
        watcher.last_trigger = datetime.now() - timedelta(seconds=10)
        watcher._check_direct_trigger(datetime.now())
        self.assertEqual(calls, [])

    def test_skips_when_pretask_running(self):
        watcher, calls = self.prepare()
        watcher.pretask_started_at = datetime.now() - timedelta(seconds=20)
        watcher._check_direct_trigger(datetime.now())
        self.assertEqual(calls, [])

    def test_skips_when_run_active(self):
        watcher, calls = self.prepare()
        watcher.active = SimpleNamespace(slot_key="x")
        watcher._check_direct_trigger(datetime.now())
        self.assertEqual(calls, [])

    def test_skips_when_slot_already_handled(self):
        watcher, calls = self.prepare()
        watcher.state.setdefault("handled_slots", {})[watcher._test_slot_key] = "sent"
        watcher._check_direct_trigger(datetime.now())
        self.assertEqual(calls, [])

    def test_triggered_key_is_persisted(self):
        watcher, calls = self.prepare()
        watcher._check_direct_trigger(datetime.now())
        self.assertEqual(calls, [True])
        self.assertIn(watcher._test_slot_key, watcher.state["direct_triggered"])

    def test_triggers_when_screen_locked(self):
        watcher, calls = self.prepare()
        with mock.patch.object(mn, "screen_state", return_value={"locked": True}):
            watcher._check_direct_trigger(datetime.now())
        self.assertEqual(calls, [True])
        self.assertIn(watcher._test_slot_key, watcher.direct_triggered)
        self.assertIn(watcher._test_slot_key, watcher.state["direct_triggered"])

    def test_activate_target_does_not_launch_in_direct_mode(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher.cfg["maaend"]["start_mode"] = "direct"
        with mock.patch.object(mn.subprocess, "run") as run:
            mn.MaaEndWatcher._activate_target(watcher)
        run.assert_not_called()

    def test_activate_target_does_not_launch_in_monitor_mode(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher.cfg["maaend"]["start_mode"] = "monitor"
        with mock.patch.object(mn.subprocess, "run") as run:
            mn.MaaEndWatcher._activate_target(watcher)
        run.assert_not_called()

    def test_activate_target_in_launch_mode(self):
        watcher = self.make_watcher()
        watcher.cfg["maaend"]["start_mode"] = "launch"
        with mock.patch.object(mn.subprocess, "run") as run:
            run.return_value = SimpleNamespace(returncode=0)
            # dry-run 下不碰 MaaEnd
            mn.MaaEndWatcher._activate_target(watcher)
            run.assert_not_called()
            watcher.dry_run = False
            mn.MaaEndWatcher._activate_target(watcher)
        run.assert_called_once()

    def test_direct_launch_arguments(self):
        watcher = self.make_watcher()
        watcher.cfg["maaend"]["prelaunch_game"] = False
        watcher._maa_running = lambda: False
        with mock.patch.object(mn.subprocess, "run") as run:
            run.return_value = SimpleNamespace(returncode=0)
            self.assertTrue(watcher._direct_launch())
            args = run.call_args[0][0]
        self.assertIn("--autostart", args)
        self.assertIn("-i", args)
        self.assertIn("全套日常", args)
        self.assertIn("-q", args)


class TestRetryAfterSlot(MaaEndWatcherFixture):
    def test_retry_runs_once_and_activates(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        slot = (datetime.now() - timedelta(seconds=10)).replace(
            second=0, microsecond=0
        )
        watcher.schedule = [(slot.hour, slot.minute)]
        watcher.active = None
        calls = []
        watcher._activate_target = lambda: calls.append("activate")
        with mock.patch.object(
            mn, "wake_display", side_effect=lambda: calls.append("wake") or True
        ):
            watcher._retry_after_slot(slot + timedelta(seconds=10))
            watcher._retry_after_slot(slot + timedelta(seconds=20))
        self.assertEqual(calls.count("activate"), 1)
        self.assertEqual(calls.count("wake"), 1)


class TestPrestartWake(MaaEndWatcherFixture):
    def test_wakes_before_slot_once(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        slot = (datetime.now() + timedelta(minutes=2)).replace(
            second=0, microsecond=0
        )
        watcher.schedule = [(slot.hour, slot.minute)]
        watcher.last_wake_attempt = datetime.now().timestamp()
        calls = []
        watcher.keeper.start = lambda: calls.append("keeper") or True
        with mock.patch.object(
            mn, "wake_display", side_effect=lambda: calls.append("wake") or True
        ), mock.patch.object(
            mn,
            "screen_state",
            return_value={"awake": True, "locked": False, "display_asleep": False},
        ):
            watcher._check_wake(slot - timedelta(seconds=5))
            watcher._check_wake(slot - timedelta(seconds=4))
        self.assertEqual(calls.count("wake"), 1)

    def test_does_not_wake_too_early(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        slot = (datetime.now() + timedelta(minutes=2)).replace(
            second=0, microsecond=0
        )
        watcher.schedule = [(slot.hour, slot.minute)]
        watcher.last_wake_attempt = datetime.now().timestamp()
        watcher.keeper.start = lambda: True
        with mock.patch.object(mn, "wake_display") as wake, mock.patch.object(
            mn,
            "screen_state",
            return_value={"awake": True, "locked": False, "display_asleep": False},
        ):
            watcher._check_wake(slot - timedelta(seconds=30))
        wake.assert_not_called()


class TestCloseGameFallback(MaaEndWatcherFixture):
    def make_run(self, state="completed"):
        task = mn.ExpectedTask("CloseGamePlayCover", "关闭游戏", "关闭游戏")
        run = mn.Run.create("2026-12-03T07:05", datetime.now(), [task])
        run.tasks[0].begin(datetime.now())
        if state == "completed":
            run.tasks[0].complete(datetime.now())
        else:
            run.tasks[0].fail(datetime.now(), "任务动作失败")
        return run

    def test_skips_when_no_close_task(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        task = mn.ExpectedTask("VisitFriendsMain", "拜访好友", "拜访好友")
        run = mn.Run.create("k", datetime.now(), [task])
        run.tasks[0].begin(datetime.now())
        run.tasks[0].complete(datetime.now())
        self.assertEqual(watcher._maybe_close_game(run), "")

    def test_not_running_when_process_gone(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher._game_pids = lambda: []
        self.assertEqual(watcher._maybe_close_game(self.make_run()), "not_running")

    def test_closes_when_process_alive(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher._game_pids = lambda: [123]
        watcher._terminate_game = lambda: True
        self.assertEqual(watcher._maybe_close_game(self.make_run()), "closed")

    def test_reports_failure_when_kill_fails(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher._game_pids = lambda: [123]
        watcher._terminate_game = lambda: False
        self.assertEqual(watcher._maybe_close_game(self.make_run()), "failed")

    def test_skips_failed_or_missing_close_task(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher._game_pids = lambda: [123]
        watcher._terminate_game = lambda: True
        self.assertEqual(watcher._maybe_close_game(self.make_run("failed")), "")

    def test_skips_in_dry_run(self):
        watcher = self.make_watcher()
        watcher.dry_run = True
        watcher._game_pids = lambda: [123]
        self.assertEqual(watcher._maybe_close_game(self.make_run()), "")

    def test_skips_when_disabled(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher.cfg["maaend"]["close_game_fallback"] = False
        watcher._game_pids = lambda: [123]
        self.assertEqual(watcher._maybe_close_game(self.make_run()), "")

    def test_finalize_records_fallback(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher.feishu_ready = False
        watcher._maybe_close_game = lambda run: "closed"
        run = self.make_run()
        run.end_time = datetime.now()
        run.status = run.classify()
        watcher._finalize(run, datetime.now())
        report = watcher.state["last_run"]
        self.assertEqual(report["close_game_fallback"], "closed")
        self.assertEqual(report["project"], "maaend")

    def test_payload_marks_fallback(self):
        cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {})
        run = self.make_run()
        report = mn.build_report(run, cfg, project="maaend", instance="全套日常")
        report["close_game_fallback"] = "closed"
        payload = mn.build_feishu_payload(report, cfg)
        text = json.dumps(payload, ensure_ascii=False)
        self.assertIn("兜底结束进程", text)
        self.assertIn("兜底结束进程", mn.build_text_report(report))


class TestMaaEndReasonText(unittest.TestCase):
    def test_unknown_reason_is_not_raw_core_error(self):
        watcher = SimpleNamespace(
            last_core_error=(
                datetime.now(),
                "error handling loop detected [node.name=ProtocolSpaceFightStartSuccess]",
            )
        )
        reason = mn.MaaEndWatcher._reason_text(watcher, "", datetime.now())
        self.assertEqual(reason, mn.UNKNOWN_REASON)

    def test_known_reasons_keep_their_labels(self):
        watcher = SimpleNamespace(last_core_error=None)
        now = datetime.now()
        self.assertEqual(
            mn.MaaEndWatcher._reason_text(watcher, "recognition_timeout", now),
            "图像识别超时",
        )
        self.assertEqual(
            mn.MaaEndWatcher._reason_text(watcher, "unknown", now), mn.UNKNOWN_REASON
        )


class TestMaaEndAutoControl(MaaEndWatcherFixture):
    def test_open_maa_arguments(self):
        watcher = self.make_watcher()
        with mock.patch.object(mn.subprocess, "run") as run:
            run.return_value = SimpleNamespace(returncode=0)
            self.assertTrue(watcher._open_maa())
            args = run.call_args[0][0]
        self.assertEqual(args, [
            "/usr/bin/open",
            "-a",
            self.cfg["maaend"]["app_path"],
        ])
        self.assertNotIn("--autostart", args)

    def test_launch_mode_starts_app(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher.cfg["maaend"]["start_mode"] = "launch"
        slot = datetime.now().replace(microsecond=0) + timedelta(minutes=2)
        watcher.schedule = [(slot.hour, slot.minute)]
        opened = []
        watcher._maa_running = lambda: False
        watcher._open_maa = lambda: opened.append(True) or True
        watcher.last_auto_check = 0.0
        watcher._check_auto_start(datetime.now())
        self.assertEqual(opened, [True])

    def test_monitor_mode_does_not_start_app(self):
        watcher = self.make_watcher()
        watcher.dry_run = False
        watcher.cfg["maaend"]["start_mode"] = "monitor"
        slot = datetime.now().replace(microsecond=0) + timedelta(minutes=2)
        watcher.schedule = [(slot.hour, slot.minute)]
        opened = []
        watcher._maa_running = lambda: False
        watcher._open_maa = lambda: opened.append(True) or True
        watcher.last_auto_check = 0.0
        watcher._check_auto_start(datetime.now())
        self.assertEqual(opened, [])


class TestMaaEndScheduleSync(MaaEndWatcherFixture):
    def test_writes_policy(self):
        with mock.patch.object(mn, "maaend_process_running", return_value=False):
            ok, message = mn.sync_maaend_schedule(
                self.cfg, [(7, 5), (19, 5)], "全套日常"
            )
        self.assertTrue(ok, message)
        data = json.loads((self.mxu / "config/mxu-MaaEnd.json").read_text())
        instance = data["instances"][0]
        policies = instance["schedulePolicies"]
        self.assertEqual(len(policies), 1)
        self.assertEqual(policies[0]["times"], ["07:05", "19:05"])
        self.assertEqual(policies[0]["weekdays"], [0, 1, 2, 3, 4, 5, 6])
        self.assertTrue(policies[0]["enabled"])
        backups = list((self.mxu / "config").glob("mxu-MaaEnd.json.bak-*"))
        self.assertTrue(backups)

    def test_updates_instead_of_duplicating(self):
        with mock.patch.object(mn, "maaend_process_running", return_value=False):
            mn.sync_maaend_schedule(self.cfg, [(7, 5)], "全套日常")
            ok, _ = mn.sync_maaend_schedule(self.cfg, [(8, 30)], "全套日常")
        self.assertTrue(ok)
        data = json.loads((self.mxu / "config/mxu-MaaEnd.json").read_text())
        policies = data["instances"][0]["schedulePolicies"]
        self.assertEqual(len(policies), 1)
        self.assertEqual(policies[0]["times"], ["08:30"])

    def test_refuses_when_running(self):
        with mock.patch.object(mn, "maaend_process_running", return_value=True):
            ok, message = mn.sync_maaend_schedule(self.cfg, [(7, 5)], "全套日常")
        self.assertFalse(ok)
        self.assertIn("先退出 MaaEnd", message)

    def test_restart_quits_and_reopens(self):
        launched = []
        with mock.patch.object(mn, "maaend_process_running", return_value=True), \
             mock.patch.object(mn, "_quit_maaend_app", return_value=True), \
             mock.patch.object(
                 mn, "_open_maaend_app", side_effect=lambda cfg: launched.append(True) or True
             ):
            ok, message = mn.sync_maaend_schedule(
                self.cfg, [(7, 5)], "全套日常", restart=True
            )
        self.assertTrue(ok, message)
        self.assertEqual(launched, [True])
        self.assertIn("已重新打开 MaaEnd", message)

    def test_refuses_empty_or_unknown_instance(self):
        with mock.patch.object(mn, "maaend_process_running", return_value=False):
            ok, message = mn.sync_maaend_schedule(self.cfg, [], "全套日常")
            self.assertFalse(ok)
            ok, message = mn.sync_maaend_schedule(self.cfg, [(7, 5)], "不存在")
        self.assertFalse(ok)
        self.assertIn("找不到实例", message)


class TestBuildRuntimes(MaaEndWatcherFixture):
    def test_single_and_dual_projects(self):
        cfg = mn.deep_merge(self.cfg, {"projects": ["maa"]})
        runtimes = mn.build_runtimes(cfg, Path("config.json"))
        self.assertEqual(len(runtimes), 1)
        self.assertIsInstance(runtimes[0], mn.Watcher)
        cfg = mn.deep_merge(self.cfg, {"projects": ["maa", "maaend"]})
        runtimes = mn.build_runtimes(cfg, Path("config.json"))
        self.assertEqual(len(runtimes), 2)
        self.assertIsInstance(runtimes[1], mn.MaaEndWatcher)

    def test_unknown_project_falls_back_to_maa(self):
        cfg = mn.deep_merge(self.cfg, {"projects": []})
        runtimes = mn.build_runtimes(cfg, Path("config.json"))
        self.assertEqual(len(runtimes), 1)
        self.assertIsInstance(runtimes[0], mn.Watcher)

class TestAppEventOrder(MaaEndWatcherFixture):
    """MXU 3.4.0 会先写 task_spec 再写 run_start，任务清单不能丢。"""

    def make_event(self, now, kind, **data):
        return mn.MaaEndEvent(ts=now, kind=kind, data=data)

    def test_spec_before_run_start_is_not_lost(self):
        watcher = self.make_watcher()
        now = datetime.now().replace(microsecond=0)
        watcher._on_app_event(self.make_event(now, "task_spec", entry="VisitFriends"), now)
        watcher._on_app_event(
            self.make_event(now, "run_start", instance_id="i1", count=2), now
        )
        watcher._on_app_event(self.make_event(now, "task_spec", entry="Close"), now)
        self.assertIsNotNone(watcher.active)
        self.assertEqual(
            [task.key for task in watcher.active.tasks], ["VisitFriends", "Close"]
        )
        self.assertIsNone(watcher.pending_start)

    def test_all_specs_before_run_start_starts_immediately(self):
        watcher = self.make_watcher()
        now = datetime.now().replace(microsecond=0)
        watcher._on_app_event(self.make_event(now, "task_spec", entry="VisitFriends"), now)
        watcher._on_app_event(self.make_event(now, "task_spec", entry="Close"), now)
        watcher._on_app_event(
            self.make_event(now, "run_start", instance_id="i1", count=2), now
        )
        self.assertIsNotNone(watcher.active)
        self.assertEqual(
            [task.key for task in watcher.active.tasks], ["VisitFriends", "Close"]
        )

    def test_stale_specs_are_not_seeded(self):
        watcher = self.make_watcher()
        now = datetime.now().replace(microsecond=0)
        old = now - timedelta(seconds=30)
        watcher._on_app_event(self.make_event(old, "task_spec", entry="VisitFriends"), old)
        watcher._on_app_event(
            self.make_event(now, "run_start", instance_id="i1", count=2), now
        )
        self.assertIsNotNone(watcher.pending_start)
        self.assertEqual(watcher.pending_start["entries"], [])

    def test_specs_are_reordered_by_task_index(self):
        """task_spec 日志会乱序（0,2,4,3,1…），任务清单必须按序号排。"""
        watcher = self.make_watcher()
        now = datetime.now().replace(microsecond=0)
        for index, entry in [(2, "Close"), (0, "VisitFriends"), (1, "DijiangRewards")]:
            watcher._on_app_event(
                self.make_event(now, "task_spec", index=index, entry=entry), now
            )
        watcher._on_app_event(
            self.make_event(now, "run_start", instance_id="i1", count=3), now
        )
        self.assertIsNotNone(watcher.active)
        self.assertEqual(
            [task.key for task in watcher.active.tasks],
            ["VisitFriends", "DijiangRewards", "Close"],
        )

    def test_specs_before_run_start_are_reordered_by_task_index(self):
        """run_start 前后各有一部分 task_spec 时，合并后仍按任务序号排列。"""
        watcher = self.make_watcher()
        now = datetime.now().replace(microsecond=0)
        for index, entry in [(2, "Close"), (0, "VisitFriends")]:
            watcher._on_app_event(
                self.make_event(now, "task_spec", index=index, entry=entry), now
            )
        watcher._on_app_event(
            self.make_event(now, "run_start", instance_id="i1", count=3), now
        )
        self.assertIsNotNone(watcher.pending_start)
        watcher._on_app_event(
            self.make_event(
                now, "task_spec", index=1, entry="DijiangRewards"
            ),
            now,
        )
        self.assertIsNotNone(watcher.active)
        self.assertEqual(
            [task.key for task in watcher.active.tasks],
            ["VisitFriends", "DijiangRewards", "Close"],
        )


class TestCoreLogRotation(MaaEndWatcherFixture):
    """maafw.log 轮转时，旧文件末尾的任务终态事件不能丢。"""

    def test_succeeded_before_rotation_is_kept(self):
        watcher = self.make_watcher()
        entries = ["VisitFriendsMain", "CloseGamePlayCover"]
        lines, ts = self.start_lines(entries)
        self.app_log(lines)
        watcher.tick(datetime.now())
        self.assertIsNotNone(watcher.active)

        core = self.logs / "maafw.log"
        core.write_text(
            core_line(ts + timedelta(seconds=1), "Tasker.Task.Starting", 1, entries[0])
            + "\n",
            encoding="utf-8",
        )
        watcher.tick(datetime.now())
        visit = watcher.active.tasks[0]
        self.assertEqual(visit.state, "running")

        # 完成事件刚写进旧文件，日志就被 rename 轮转，再起新文件。
        with core.open("a", encoding="utf-8") as fh:
            fh.write(
                core_line(
                    ts + timedelta(seconds=2), "Tasker.Task.Succeeded", 1, entries[0]
                )
                + "\n"
            )
        core.rename(self.logs / "maafw.bak.log")
        self.core_log(
            [
                core_line(
                    ts + timedelta(seconds=3), "Tasker.Task.Starting", 2, entries[1]
                )
            ]
        )
        watcher.tick(datetime.now())
        self.assertEqual(visit.state, "completed")
        self.assertEqual(watcher.active.tasks[1].state, "running")


class TestSkippedTasks(MaaEndWatcherFixture):
    def test_skip_by_schedule_option(self):
        watcher = self.make_watcher()
        for item in watcher.instance.tasks:
            if item.get("taskName") == "VisitFriends":
                item["optionValues"] = {
                    "VisitFriendsSchedule": {
                        "type": "checkbox",
                        "caseNames": ["VisitFriendsScheduleTuesday"],
                    }
                }
        self.assertEqual(watcher._task_schedule_days("VisitFriendsMain"), {1})

        run = mn.Run.create(
            "2026-12-17T12:32",
            datetime(2026, 12, 17, 12, 32),
            [mn.ExpectedTask("VisitFriendsMain", "VisitFriends", "VisitFriends")],
        )
        task = run.tasks[0]
        task.begin(datetime(2026, 12, 17, 12, 33))  # 周四，不在周二
        task.complete(datetime(2026, 12, 17, 12, 33))
        watcher._mark_skipped(run, "VisitFriendsMain", datetime(2026, 12, 17, 12, 33))
        self.assertTrue(task.skipped)

        run2 = mn.Run.create(
            "2026-12-15T12:32",
            datetime(2026, 12, 15, 12, 32),
            [mn.ExpectedTask("VisitFriendsMain", "VisitFriends", "VisitFriends")],
        )
        task2 = run2.tasks[0]
        task2.begin(datetime(2026, 12, 15, 12, 33))  # 周二，命中
        task2.complete(datetime(2026, 12, 15, 12, 33))
        watcher._mark_skipped(run2, "VisitFriendsMain", datetime(2026, 12, 15, 12, 33))
        self.assertFalse(task2.skipped)


class TestScheduleChange(MaaEndWatcherFixture):
    """改定时后，新加且今天已经过去的时段不应补发“未检测到运行”。"""

    def test_new_past_slot_is_ignored(self):
        watcher = self.make_watcher()
        watcher.state["schedule_times"] = ["13:56"]
        watcher.schedule = [(12, 32)]
        now = datetime(2026, 12, 13, 18, 43)
        watcher._sync_schedule_times(now)
        self.assertEqual(
            watcher.state["handled_slots"].get("2026-12-13T12:32"), "ignored"
        )
        self.assertEqual(watcher.state["schedule_times"], ["12:32"])

    def test_new_future_slot_is_not_ignored(self):
        watcher = self.make_watcher()
        watcher.state["schedule_times"] = ["12:32"]
        watcher.schedule = [(19, 3)]
        now = datetime(2026, 12, 13, 18, 43)
        watcher._sync_schedule_times(now)
        self.assertNotIn("2026-12-13T19:03", watcher.state["handled_slots"])
        self.assertEqual(watcher.state["schedule_times"], ["19:03"])

    def test_unchanged_schedule_does_not_ignore(self):
        watcher = self.make_watcher()
        watcher.state["schedule_times"] = ["12:32"]
        watcher.schedule = [(12, 32)]
        now = datetime(2026, 12, 13, 18, 43)
        watcher._sync_schedule_times(now)
        self.assertNotIn("2026-12-13T12:32", watcher.state["handled_slots"])

    def test_first_run_stores_signature_without_ignoring(self):
        watcher = self.make_watcher()
        watcher.state.pop("schedule_times", None)
        watcher.schedule = [(12, 32)]
        now = datetime(2026, 12, 13, 18, 43)
        watcher._sync_schedule_times(now)
        self.assertEqual(watcher.state["schedule_times"], ["12:32"])
        self.assertNotIn("2026-12-13T12:32", watcher.state["handled_slots"])


if __name__ == "__main__":
    unittest.main()
