#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MAA 状态监控的回归测试。

只依赖标准库：
    PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s tests -v
"""

import gzip
import json
import plistlib
import shutil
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


def dt(text: str) -> datetime:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(text)


def ev(text: str, message: str) -> mn.GuiEvent:
    return mn.GuiEvent(ts=dt(text), level="trace", message=message)


def expected_fight_twice():
    return [
        mn.ExpectedTask("startup", "开始唤醒", "开始唤醒"),
        mn.ExpectedTask("recruit", "自动公招", "自动公招"),
        mn.ExpectedTask("fight", "刷理智", "刷理智（PR-A-1）", "PR-A-1"),
        mn.ExpectedTask("fight", "刷理智", "刷理智（1-7）", "1-7"),
        mn.ExpectedTask("mall", "收取信用及购物", "收取信用及购物"),
        mn.ExpectedTask("award", "领取奖励", "领取奖励"),
        mn.ExpectedTask("switchTheme", "更换主题", "更换主题（齐聚）", "齐聚"),
    ]


class TestGuiParser(unittest.TestCase):
    def test_parse_normal(self):
        event = mn.parse_gui_line(
            "[2026-11-23 19:01:03][trace]开始任务：开始唤醒"
        )
        self.assertIsNotNone(event)
        assert event is not None
        self.assertEqual(event.ts, dt("2026-11-23 19:01:03"))
        self.assertEqual(event.message, "开始任务：开始唤醒")

    def test_parse_optional_timezone(self):
        event = mn.parse_gui_line(
            "[2026-04-15 07:08:27 +0000][error]战斗出错"
        )
        self.assertIsNotNone(event)
        assert event is not None
        self.assertEqual(event.message, "战斗出错")

    def test_event_label_strips_sanity(self):
        self.assertEqual(mn.event_label("完成任务：刷理智 理智：1/208", "完成任务："), "刷理智")


class TestRunStartSignal(unittest.TestCase):
    def test_resource_update_is_not_a_run_start(self):
        self.assertFalse(
            mn.is_run_start_message("外部资源版本：雪山降临1101 更新时间：2026-11-24")
        )
        self.assertFalse(mn.is_run_start_message("资源已是最新版本"))
        self.assertFalse(mn.is_run_start_message("正在连接……"))
        self.assertTrue(mn.is_run_start_message("开始任务：开始唤醒"))
        self.assertTrue(mn.is_run_start_message("StartTasksFailed: connectFailed"))
        self.assertTrue(mn.is_run_start_message("任务已全部完成！") is False)


class TestUpdateEvents(unittest.TestCase):
    def test_resource_update_is_detected(self):
        update = mn.parse_update_event(
            ev("2026-11-28 06:57:08", "发现新资源版本：2026-11-27 11:30:55.000")
        )
        self.assertIsNotNone(update)
        assert update is not None
        self.assertEqual(update.kind, "resource")
        self.assertEqual(update.version, "2026-11-27 11:30:55.000")
        self.assertEqual(update.key, "resource:2026-11-27 11:30:55.000")

    def test_resource_current_version_is_not_an_update(self):
        for message in (
            "资源已是最新版本",
            "外部资源版本：雪山降临1101 更新时间：2026-11-27 11:30:55.000",
            "无法检查资源更新: 似乎已断开与互联网的连接。",
        ):
            self.assertIsNone(mn.parse_update_event(ev("2026-11-28 06:57:08", message)))

    def test_app_update_is_detected(self):
        update = mn.parse_update_event(
            ev("2026-12-01 10:00:00", "发现新版本：v6.24.0")
        )
        self.assertIsNotNone(update)
        assert update is not None
        self.assertEqual(update.kind, "app")
        self.assertEqual(update.version, "v6.24.0")
        self.assertEqual(update.key, "app:v6.24.0")

    def test_app_update_from_version_log(self):
        update = mn.parse_update_event(
            ev("2026-12-01 10:00:00", "MAA 已更新至版本 v6.24.0")
        )
        self.assertIsNotNone(update)
        assert update is not None
        self.assertEqual(update.version, "v6.24.0")

    def test_playcover_latest_version_is_not_an_app_update(self):
        self.assertIsNone(
            mn.parse_update_event(
                ev(
                    "2026-12-01 10:00:00",
                    "如果长时间连接不上或出错，请尝试下载使用“文件” > “PlayCover链接…”中的最新版本",
                )
            )
        )

    def test_read_maa_version_from_asst_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "asst.log"
            path.write_text(
                "[2026-12-01 06:57:04.143][TRC][Px29062][Tx37809] MaaCore Process Start\n"
                "[2026-12-01 06:57:04.143][TRC][Px29062][Tx37809] Version v6.23.2\n",
                encoding="utf-8",
            )
            cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {})
            cfg["maa"]["asst_log"] = str(path)
            self.assertEqual(mn.read_maa_version(cfg), "v6.23.2")


class TestUpdateNotification(unittest.TestCase):
    def make_watcher(self):
        cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {})
        cfg["notify"]["webhook"] = "https://example.invalid/hook"
        watcher = object.__new__(mn.Watcher)
        watcher.cfg = cfg
        watcher.state = mn.default_state(dt("2026-12-01 00:00:00"))
        watcher.active = None
        watcher.dry_run = False
        watcher.feishu_ready = True
        watcher.tail = SimpleNamespace(offset=0, ident=None)
        return watcher

    def update(self):
        return mn.UpdateEvent(
            kind="resource",
            version="2026-11-27 11:30:55.000",
            detail="MAA 检测到可用的资源版本",
            ts=dt("2026-12-01 10:00:00"),
            source="发现新资源版本：2026-11-27 11:30:55.000",
        )

    def test_same_update_is_pushed_once(self):
        watcher = self.make_watcher()
        sent = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            mn, "STATE_PATH", Path(tmp) / "state.json"
        ), mock.patch.object(
            mn, "send_feishu", side_effect=lambda payload, cfg: sent.append(payload)
        ):
            watcher._handle_update(self.update(), dt("2026-12-01 10:00:01"))
            watcher._handle_update(self.update(), dt("2026-12-01 10:00:02"))
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["card"]["header"]["template"], "blue")
        self.assertEqual(watcher.state["handled_updates"][self.update().key], "sent")

    def test_update_can_be_disabled(self):
        watcher = self.make_watcher()
        watcher.cfg["notify"]["notify_on_update"] = False
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            mn, "STATE_PATH", Path(tmp) / "state.json"
        ), mock.patch.object(mn, "send_feishu") as send:
            watcher._handle_update(self.update(), dt("2026-12-01 10:00:01"))
        send.assert_not_called()
        self.assertEqual(watcher.state["handled_updates"][self.update().key], "ignored")

    def test_update_payload_generic(self):
        cfg = mn.deep_merge(
            mn.DEFAULT_CONFIG,
            {"notify": {"provider": "generic", "webhook": "https://example.invalid/hook"}},
        )
        payload = mn.build_update_payload(self.update(), cfg)
        self.assertEqual(payload["status"], "update")
        self.assertEqual(payload["kind"], "resource")
        self.assertIn("资源更新", payload["title"])

    def test_maa_version_change_is_detected_from_asst_log(self):
        watcher = self.make_watcher()
        watcher.dry_run = True
        watcher.maa_version = "v6.23.2"
        watcher.state["maa_app_version"] = "v6.23.2"
        line = (
            "[2026-12-01 10:00:00.000][TRC][Px1][Tx1] Version v6.24.0\n"
        )
        watcher.asst_tail = SimpleNamespace(read_new=lambda: [line, line])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            mn, "STATE_PATH", Path(tmp) / "state.json"
        ):
            watcher._check_maa_version(dt("2026-12-01 10:00:01"))
        self.assertEqual(watcher.state["maa_app_version"], "v6.24.0")
        self.assertEqual(
            watcher.state["handled_updates"]["app:v6.24.0"], "dry_run"
        )
        self.assertEqual(watcher.state["last_update"]["kind"], "app")
        # asst.log 的版本变化说明新版本已经在运行，不需要再重启。
        self.assertNotIn("pending_restart_at", watcher.state)


class TestMaaRestart(unittest.TestCase):
    def cfg(self):
        cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {})
        cfg["maa"]["app_path"] = "/Applications/MAA.app"
        return cfg

    def test_dry_run_does_not_touch_processes(self):
        with mock.patch.object(mn, "maa_process_running", return_value=True), \
             mock.patch.object(mn, "read_maa_version", return_value="v6.23.3"), \
             mock.patch.object(mn, "quit_maa_app") as quit_app, \
             mock.patch.object(mn, "open_maa_app") as open_app:
            result = mn.restart_maa(self.cfg(), dry_run=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["error"], "dry-run")
        self.assertEqual(result["version_before"], "v6.23.3")
        quit_app.assert_not_called()
        open_app.assert_not_called()

    def test_restart_running_maa(self):
        with mock.patch.object(mn, "maa_process_running", return_value=True), \
             mock.patch.object(mn, "read_maa_version", return_value="v6.23.3"), \
             mock.patch.object(mn, "quit_maa_app", return_value=(True, "ok")) as quit_app, \
             mock.patch.object(mn, "open_maa_app", return_value=True) as open_app:
            result = mn.restart_maa(self.cfg(), wait_seconds=3)
        self.assertTrue(result["ok"])
        self.assertTrue(result["was_running"])
        self.assertTrue(result["launched"])
        quit_app.assert_called_once()
        open_app.assert_called_once()

    def test_restart_when_not_running_only_opens(self):
        with mock.patch.object(mn, "maa_process_running", return_value=False), \
             mock.patch.object(mn, "read_maa_version", return_value="v6.23.3"), \
             mock.patch.object(mn, "quit_maa_app") as quit_app, \
             mock.patch.object(mn, "open_maa_app", return_value=True):
            result = mn.restart_maa(self.cfg())
        self.assertTrue(result["ok"])
        self.assertFalse(result["was_running"])
        quit_app.assert_not_called()

    def test_restart_aborts_when_quit_fails(self):
        with mock.patch.object(mn, "maa_process_running", return_value=True), \
             mock.patch.object(mn, "read_maa_version", return_value="v6.23.3"), \
             mock.patch.object(
                 mn, "quit_maa_app", return_value=(False, "MAA 未能退出")
             ), \
             mock.patch.object(mn, "open_maa_app") as open_app:
            result = mn.restart_maa(self.cfg())
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "MAA 未能退出")
        open_app.assert_not_called()

    def test_quit_escalates_to_sigterm(self):
        state = {"running": True}
        commands = []

        def fake_run(cmd, **kwargs):
            commands.append(cmd)
            if cmd[0] == "/usr/bin/pkill":
                state["running"] = False
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        ticks = iter(range(0, 1000))

        def fake_time():
            return next(ticks)

        with mock.patch.object(
            mn, "maa_process_running", side_effect=lambda cfg: state["running"]
        ), mock.patch.object(mn.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(mn.time, "sleep", return_value=None), \
             mock.patch.object(mn.time, "time", side_effect=fake_time):
            ok, message = mn.quit_maa_app(self.cfg(), wait_seconds=1)
        self.assertTrue(ok)
        self.assertIn("SIGTERM", message)
        self.assertTrue(any(cmd[0] == "/usr/bin/pkill" for cmd in commands))


class TestUpdateRestartWiring(unittest.TestCase):
    def fake_watcher(self, delay=60):
        cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {})
        cfg["policy"]["auto_restart_maa_on_update"] = True
        cfg["policy"]["auto_restart_delay_seconds"] = delay
        watcher = object.__new__(mn.Watcher)
        watcher.cfg = cfg
        watcher.state = mn.default_state(dt("2026-12-01 00:00:00"))
        watcher.active = None
        watcher.dry_run = True
        watcher.feishu_ready = False
        watcher.tail = SimpleNamespace(offset=0, ident=None)
        watcher.pending_restart_at = None
        watcher.pending_restart_version = ""
        return watcher

    def app_update(self, requires_restart=True):
        return mn.UpdateEvent(
            kind="app",
            version="v6.24.0",
            detail="MAA 检测到新版本：v6.24.0",
            ts=dt("2026-12-01 10:00:00"),
            source="发现新版本：v6.24.0",
            requires_restart=requires_restart,
        )

    def test_app_update_is_detected_from_gui_log(self):
        update = mn.parse_update_event(ev("2026-12-01 10:00:00", "发现新版本：v6.24.0"))
        assert update is not None
        self.assertTrue(update.requires_restart)
        resource = mn.parse_update_event(
            ev("2026-12-01 10:00:00", "发现新资源版本：2026-11-27 11:30:55.000")
        )
        assert resource is not None
        self.assertFalse(resource.requires_restart)

    def test_enabled_schedules_restart(self):
        watcher = self.fake_watcher()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            mn, "STATE_PATH", Path(tmp) / "state.json"
        ):
            watcher._handle_update(self.app_update(), dt("2026-12-01 10:00:00"))
        self.assertEqual(
            watcher.pending_restart_at, dt("2026-12-01 10:01:00")
        )
        self.assertEqual(watcher.state["pending_restart_version"], "v6.24.0")
        self.assertIn("pending_restart_at", watcher.state)

    def test_disabled_does_not_schedule(self):
        watcher = self.fake_watcher()
        watcher.cfg["policy"]["auto_restart_maa_on_update"] = False
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            mn, "STATE_PATH", Path(tmp) / "state.json"
        ):
            watcher._handle_update(self.app_update(), dt("2026-12-01 10:00:00"))
        self.assertIsNone(watcher.pending_restart_at)
        self.assertNotIn("pending_restart_at", watcher.state)

    def test_auto_quit_supersedes_restart(self):
        watcher = self.fake_watcher()
        watcher.cfg["policy"]["auto_quit_maa"] = True
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            mn, "STATE_PATH", Path(tmp) / "state.json"
        ):
            watcher._handle_update(self.app_update(), dt("2026-12-01 10:00:00"))
        self.assertIsNone(watcher.pending_restart_at)
        self.assertNotIn("pending_restart_at", watcher.state)

    def test_restart_waits_for_delay_and_idle(self):
        watcher = self.fake_watcher(delay=0)
        watcher.pending_restart_at = dt("2026-12-01 10:00:00")
        watcher.pending_restart_version = "v6.24.0"
        watcher.dry_run = False
        restarted = []
        watcher._maa_running = lambda: True
        watcher._save_state = lambda *args, **kwargs: None
        with mock.patch.object(
            mn, "restart_maa", side_effect=lambda cfg: restarted.append(True) or {"ok": True}
        ):
            watcher.active = SimpleNamespace()
            watcher._check_pending_restart(dt("2026-12-01 10:00:01"))
            self.assertEqual(restarted, [])
            watcher.active = None
            watcher.pending_restart_at = dt("2026-12-01 10:05:00")
            watcher._check_pending_restart(dt("2026-12-01 10:00:01"))
            self.assertEqual(restarted, [])
            watcher._check_pending_restart(dt("2026-12-01 10:05:01"))
        self.assertEqual(restarted, [True])
        self.assertIsNone(watcher.pending_restart_at)
        self.assertNotIn("pending_restart_at", watcher.state)
        self.assertTrue(watcher.state["last_maa_restart"]["ok"])

    def test_restart_skipped_when_maa_closed(self):
        watcher = self.fake_watcher(delay=0)
        watcher.pending_restart_at = dt("2026-12-01 10:00:00")
        watcher.pending_restart_version = "v6.24.0"
        watcher.dry_run = False
        watcher._maa_running = lambda: False
        watcher._save_state = lambda *args, **kwargs: None
        with mock.patch.object(mn, "restart_maa") as restart:
            watcher._check_pending_restart(dt("2026-12-01 10:00:01"))
        restart.assert_not_called()
        self.assertIsNone(watcher.pending_restart_at)

    def test_restart_payload_mentions_restart(self):
        cfg = mn.deep_merge(
            mn.DEFAULT_CONFIG,
            {"notify": {"provider": "feishu", "webhook": "https://example.invalid"}},
        )
        payload = mn.build_update_payload(self.app_update(), cfg)
        content = payload["card"]["elements"][0]["text"]["content"]
        self.assertIn("需要重启 MAA", content)
        self.assertIn("自动重启", content)
        cfg["policy"]["auto_restart_maa_on_update"] = True
        payload = mn.build_update_payload(self.app_update(), cfg)
        content = payload["card"]["elements"][0]["text"]["content"]
        self.assertIn("自动重启", content)

    def test_bark_update_payload_has_group(self):
        cfg = mn.deep_merge(
            mn.DEFAULT_CONFIG,
            {"notify": {"provider": "bark", "webhook": "https://example.invalid"}},
        )
        payload = mn.build_update_payload(self.app_update(), cfg)
        self.assertIn("group", payload)


class TestTaskMapping(unittest.TestCase):
    def test_two_fights_are_distinct_instances(self):
        run = mn.Run.create(
            "2026-11-23T07:02", dt("2026-11-23 07:02"), expected_fight_twice()
        )
        for event in [
            ev("2026-11-23 07:02:10", "开始任务：开始唤醒"),
            ev("2026-11-23 07:02:30", "完成任务：开始唤醒"),
            ev("2026-11-23 07:02:35", "开始任务：自动公招"),
            ev("2026-11-23 07:03:00", "完成任务：自动公招"),
            ev("2026-11-23 07:10:41", "开始任务：刷理智"),
            ev("2026-11-23 07:11:01", "任务出错：刷理智"),
            ev("2026-11-23 07:11:02", "开始任务：刷理智"),
            ev("2026-11-23 07:12:00", "开始行动1次，-21理智 理智：4/208"),
            ev("2026-11-23 07:38:40", "完成任务：刷理智 理智：4/208"),
            ev("2026-11-23 07:38:41", "开始任务：收取信用及购物"),
            ev("2026-11-23 07:39:00", "完成任务：收取信用及购物"),
            ev("2026-11-23 07:39:01", "开始任务：领取奖励"),
            ev("2026-11-23 07:39:10", "完成任务：领取奖励"),
            ev("2026-11-23 07:39:11", "开始任务：更换主题"),
            ev("2026-11-23 07:39:30", "完成任务：更换主题"),
            ev("2026-11-23 07:39:31", "任务已全部完成！"),
        ]:
            run.handle_event(event)

        fight_pr, fight_17 = [item for item in run.tasks if item.key == "fight"]
        self.assertEqual(fight_pr.display, "刷理智（PR-A-1）")
        self.assertEqual(fight_pr.state, "error")
        self.assertEqual(fight_17.display, "刷理智（1-7）")
        self.assertEqual(fight_17.state, "completed")
        self.assertEqual(run.classify(), "partial")
        counts = run.counts()
        self.assertEqual(counts["total"], 7)
        self.assertEqual(counts["completed"], 6)
        self.assertEqual(counts["failed"], 1)

    def test_single_fight_retry_counts_as_recovered(self):
        expected = [mn.ExpectedTask("fight", "刷理智", "刷理智（1-7）", "1-7")]
        run = mn.Run.create("2026-11-23T07:02", dt("2026-11-23 07:02"), expected)
        for event in [
            ev("2026-11-23 07:10:41", "开始任务：刷理智"),
            ev("2026-11-23 07:11:01", "任务出错：刷理智"),
            ev("2026-11-23 07:11:02", "开始任务：刷理智"),
            ev("2026-11-23 07:12:00", "开始行动1次，-21理智 理智：4/208"),
            ev("2026-11-23 07:38:40", "完成任务：刷理智"),
            ev("2026-11-23 07:38:41", "任务已全部完成！"),
        ]:
            run.handle_event(event)
        task = run.tasks[0]
        self.assertEqual(task.state, "completed")
        self.assertTrue(task.had_error)
        self.assertEqual(len(task.attempts), 2)
        self.assertEqual(run.classify(), "success")

    def test_fight_completed_without_battle_is_not_success(self):
        expected = [mn.ExpectedTask("fight", "刷理智", "刷理智（PR-C-1）", "PR-C-1")]
        run = mn.Run.create("2026-12-23T12:06", dt("2026-12-23 12:06"), expected)
        run.handle_event(ev("2026-12-23 12:19:58", "开始任务：刷理智"))
        run.handle_event(ev("2026-12-23 12:20:57", "完成任务：刷理智 理智：0/208"))
        self.assertEqual(run.tasks[0].state, "error")
        self.assertIn("未实际作战", run.tasks[0].reason)
        self.assertEqual(run.classify(), "failed")
        self.assertEqual(run.counts()["completed"], 0)

    def test_fight_completed_after_battle_stays_completed(self):
        expected = [mn.ExpectedTask("fight", "刷理智", "刷理智（1-7）", "1-7")]
        run = mn.Run.create("2026-12-23T12:06", dt("2026-12-23 12:06"), expected)
        run.handle_event(ev("2026-12-23 12:19:58", "开始任务：刷理智"))
        run.handle_event(ev("2026-12-23 12:20:10", "开始行动1次，-21理智 理智：4/208"))
        run.handle_event(ev("2026-12-23 12:20:57", "完成任务：刷理智 理智：4/208"))
        self.assertEqual(run.tasks[0].state, "completed")
        self.assertEqual(run.classify(), "success")

    def test_all_tasks_error_is_failed_not_success(self):
        run = mn.Run.create(
            "2026-07-22T11:53", dt("2026-07-22 11:53"), expected_fight_twice()
        )
        for name in ("开始唤醒", "自动公招", "基建换班", "刷理智", "收取信用及购物", "领取奖励"):
            run.handle_event(ev("2026-07-22 12:01:00", "开始任务：%s" % name))
            run.handle_event(ev("2026-07-22 12:01:10", "任务出错：%s" % name))
        run.handle_event(ev("2026-07-22 12:02:23", "任务已全部完成！"))
        self.assertEqual(run.classify(), "failed")
        self.assertEqual(run.counts()["completed"], 0)

    def test_subtask_completion_is_ignored(self):
        expected = [mn.ExpectedTask("mall", "收取信用及购物", "收取信用及购物")]
        run = mn.Run.create("2026-11-23T07:02", dt("2026-11-23 07:02"), expected)
        run.handle_event(ev("2026-11-23 07:38:41", "开始任务：收取信用及购物"))
        run.handle_event(ev("2026-11-23 07:39:03", "完成任务：访问好友"))
        self.assertEqual(run.tasks[0].state, "running")
        run.handle_event(ev("2026-11-23 07:39:52", "完成任务：收取信用及购物"))
        self.assertEqual(run.tasks[0].state, "completed")

    def test_stopped_after_all_done_is_still_success(self):
        run = mn.Run.create(
            "2026-08-03T19:39", dt("2026-08-03 19:39"), expected_fight_twice()
        )
        for task in run.tasks:
            task.begin(dt("2026-08-03 20:00"))
            task.complete(dt("2026-08-03 20:01"))
        run.handle_event(ev("2026-08-03 20:05:54", "任务已全部完成！"))
        run.handle_event(ev("2026-08-03 20:05:54", "已停止"))
        self.assertFalse(run.stopped)
        self.assertEqual(run.classify(), "success")

    def test_real_all_done_then_stopped_log(self):
        run = mn.Run.create(
            "2026-08-03T19:39", dt("2026-08-03 19:39"), expected_fight_twice()
        )
        for task in run.tasks:
            task.begin(dt("2026-08-03 19:40"))
            task.complete(dt("2026-08-03 20:00"))
        run.handle_event(ev("2026-08-03 20:05:53", "开始任务：CloseDown"))
        run.handle_event(ev("2026-08-03 20:05:54", "完成任务：CloseDown"))
        run.handle_event(ev("2026-08-03 20:05:54", "任务已全部完成！"))
        run.handle_event(ev("2026-08-03 20:05:54", "已停止"))
        self.assertEqual(run.classify(), "success")


class TestFailureModes(unittest.TestCase):
    def test_connection_failure(self):
        run = mn.Run.create(
            "2026-11-20T20:57", dt("2026-11-20 20:57"), expected_fight_twice()
        )
        run.handle_event(ev("2026-11-20 20:57:24", "正在连接……"))
        run.handle_event(ev("2026-11-20 20:57:25", "StartTasksFailed: connectFailed"))
        self.assertEqual(run.classify(), "failed")
        self.assertEqual(run.start_failed_reason, "连接模拟器失败")

    def test_cancel(self):
        run = mn.Run.create(
            "2026-11-23T19:01", dt("2026-11-23 19:01"), expected_fight_twice()
        )
        run.handle_event(ev("2026-11-23 19:01:03", "开始任务：开始唤醒"))
        run.handle_event(ev("2026-11-23 19:05:00", "已停止"))
        self.assertEqual(run.classify(), "cancelled")


class TestStageClosedReason(unittest.TestCase):
    """MAA 关卡未开放时的失败原因与飞书文案。"""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix="maa-stage-closed-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        log = tmp / "asst.log"
        lines = [
            "[2026-12-23 12:19:56.000][ERR][Px1][Tx1] "
            "init_count medicine reduce icon analyze failed"
        ]
        for index in range(6):
            lines.append(
                '[2026-12-23 12:20:%02d.000][INF][Px1][Tx1] '
                '{"class":"asst::ProcessTask","cur_task":"PR-A-1@StagePR-A",'
                '"details":{"cur_retry":%d,"retry_times":20,'
                '"to_be_recognized":["PR-A-1@Stage"]}}'
                % (10 + index, index)
            )
        log.write_text("\n".join(lines), encoding="utf-8")
        self.log = log
        self.cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {})
        self.cfg["maa"]["asst_log"] = str(log)
        self.cfg["maa"]["asst_bak_log"] = str(tmp / "missing.log")
        self.cfg["feishu"]["webhook"] = "https://example.invalid/hook"
        self.ts = dt("2026-12-23 12:20:23")

    def test_retry_loop_beats_stale_medicine_error(self):
        finder = mn.ReasonFinder(self.cfg)
        self.assertEqual(finder.find(self.ts), mn.UNKNOWN_REASON)
        self.assertEqual(finder.find(self.ts, "PR-A-1"), mn.STAGE_CLOSED_REASON)

    def test_known_error_label_still_wins(self):
        with self.log.open("a", encoding="utf-8") as fh:
            fh.write(
                "\n[2026-12-23 12:20:20.000][ERR][Px1][Tx1] "
                "Sub error and not ignored StageResource"
            )
        finder = mn.ReasonFinder(self.cfg)
        self.assertEqual(finder.find(self.ts, "PR-A-1"), "关卡识别失败")

    def test_run_passes_fight_stage_to_reason_finder(self):
        finder = mock.Mock()
        finder.find.return_value = mn.STAGE_CLOSED_REASON
        run = mn.Run.create(
            "2026-12-23T12:06", dt("2026-12-23 12:06"), expected_fight_twice()
        )
        run.handle_event(ev("2026-12-23 12:14:15", "开始任务：刷理智"), finder)
        run.handle_event(ev("2026-12-23 12:20:23", "任务出错：刷理智"), finder)
        finder.find.assert_called_once_with(self.ts, "PR-A-1")
        self.assertEqual(run.tasks[2].reason, mn.STAGE_CLOSED_REASON)

    def test_card_and_text_mention_closed_stage(self):
        run = mn.Run.create(
            "2026-12-23T12:06", dt("2026-12-23 12:06"), expected_fight_twice()
        )
        run.tasks[2].begin(dt("2026-12-23 12:14:15"))
        run.tasks[2].fail(self.ts, mn.STAGE_CLOSED_REASON)
        run.status = "partial"
        run.end_time = dt("2026-12-23 12:22:08")
        report = mn.build_report(run, self.cfg)
        content = mn.build_feishu_payload(report, self.cfg)["card"]["elements"][0][
            "text"
        ]["content"]
        self.assertIn("刷理智（PR-A-1）：关卡今日未开放", content)
        self.assertIn("**提示**", content)
        self.assertIn("备选关卡", content)
        self.assertIn("提示：", mn.build_text_report(report))


class TestReportAndCard(unittest.TestCase):
    def cfg(self):
        cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {})
        cfg["feishu"]["webhook"] = "https://example.invalid/hook"
        return cfg

    def test_card_payload(self):
        run = mn.Run.create(
            "2026-11-23T07:02", dt("2026-11-23 07:02"), expected_fight_twice()
        )
        for task in run.tasks:
            task.begin(dt("2026-11-23 07:02"))
            task.complete(dt("2026-11-23 07:03"))
        run.tasks[2].fail(dt("2026-11-23 07:11"), "关卡识别失败")
        run.end_time = dt("2026-11-23 07:40")
        run.status = "partial"
        report = mn.build_report(run, self.cfg())
        payload = mn.build_feishu_payload(report, self.cfg())
        self.assertEqual(payload["msg_type"], "interactive")
        self.assertEqual(payload["card"]["header"]["template"], "orange")
        self.assertIn("MAA", payload["card"]["header"]["title"]["content"])
        self.assertIn("关卡识别失败", payload["card"]["elements"][0]["text"]["content"])

    def test_format_duration(self):
        self.assertEqual(mn.fmt_duration(38), "38s")
        self.assertEqual(mn.fmt_duration(2304), "38m24s")
        self.assertEqual(mn.fmt_duration(3960), "1h06m")

    def test_skipped_task_label(self):
        """按周期跳过的任务不是 0s，显示「任务跳过」。"""
        run = mn.Run.create(
            "2026-11-23T07:02", dt("2026-11-23 07:02"), expected_fight_twice()
        )
        for index, task in enumerate(run.tasks):
            task.begin(dt("2026-11-23 07:02"))
            task.complete(
                dt("2026-11-23 07:02") if index == 0 else dt("2026-11-23 07:03")
            )
        run.tasks[0].skipped = True
        run.end_time = dt("2026-11-23 07:40")
        run.status = "success"
        report = mn.build_report(run, self.cfg())
        text = mn.build_text_report(report)
        state_line = next(line for line in text.splitlines() if "开始唤醒" in line)
        self.assertTrue(state_line.startswith("⏭️"))
        self.assertIn("任务跳过", state_line)
        self.assertNotIn("0s", state_line)
        self.assertIn("（含 1 个跳过）", text)
        payload = mn.build_feishu_payload(report, self.cfg())
        content = payload["card"]["elements"][0]["text"]["content"]
        state_line = next(line for line in content.splitlines() if "开始唤醒" in line)
        self.assertTrue(state_line.startswith("⏭️"))
        self.assertIn("任务跳过", state_line)
        self.assertIn("（含 1 个跳过）", content)

    def test_zero_duration_is_shown(self):
        """0 秒任务（如协议空间按周期跳过）也要显示耗时，不能静默省略。"""
        run = mn.Run.create(
            "2026-11-23T07:02", dt("2026-11-23 07:02"), expected_fight_twice()
        )
        for index, task in enumerate(run.tasks):
            task.begin(dt("2026-11-23 07:02"))
            task.complete(
                dt("2026-11-23 07:02") if index == 0 else dt("2026-11-23 07:03")
            )
        run.end_time = dt("2026-11-23 07:40")
        run.status = "success"
        report = mn.build_report(run, self.cfg())
        self.assertIn("0s", mn.build_text_report(report))
        payload = mn.build_feishu_payload(report, self.cfg())
        self.assertIn("0s", payload["card"]["elements"][0]["text"]["content"])

    def test_card_copy_labels_are_clear(self):
        run = mn.Run.create(
            "2026-12-23T12:06", dt("2026-12-23 12:06"), expected_fight_twice()
        )
        for task in run.tasks:
            task.begin(dt("2026-12-23 12:06"))
            task.complete(dt("2026-12-23 12:07"))
        run.tasks[2].state = "error"
        run.tasks[2].reason = "关卡识别失败"
        run.sanity_start = "125/208"
        run.sanity_end = "0/208"
        run.status = "partial"
        run.end_time = dt("2026-12-23 12:22")
        report = mn.build_report(run, self.cfg())
        content = mn.build_feishu_payload(report, self.cfg())["card"]["elements"][0][
            "text"
        ]["content"]
        self.assertIn("**运行时段**", content)
        self.assertIn("**理智**：开始 125/208 → 结束 0/208", content)
        self.assertNotIn("**失败任务**", content)
        self.assertNotIn("**未执行**", content)
        self.assertIn("部分任务未完成", mn.report_headline(report))
        self.assertEqual(mn.STATUS_META["timeout"][1], "运行超时")

    def test_optional_failure_is_called_out(self):
        run = mn.Run.create(
            "2026-12-23T12:06",
            dt("2026-12-23 12:06"),
            expected_fight_twice(),
            optional_labels=["刷理智（PR-A-1）"],
        )
        for task in run.tasks:
            task.begin(dt("2026-12-23 12:06"))
            task.complete(dt("2026-12-23 12:07"))
        run.tasks[2].state = "error"
        run.tasks[2].reason = "关卡识别失败"
        run.status = "success"
        run.end_time = dt("2026-12-23 12:22")
        report = mn.build_report(run, self.cfg())
        content = mn.build_feishu_payload(report, self.cfg())["card"]["elements"][0][
            "text"
        ]["content"]
        self.assertIn("**可选任务失败**：刷理智（PR-A-1）", content)


class TestAutoStartWindow(unittest.TestCase):
    def test_auto_start_due(self):
        schedule = [(7, 2), (19, 1)]
        self.assertIsNone(mn.auto_start_due(dt("2026-11-24 06:56:59"), schedule, 5))
        self.assertEqual(
            mn.auto_start_due(dt("2026-11-24 06:57:00"), schedule, 5)[1],
            "2026-11-24T07:02",
        )
        self.assertEqual(
            mn.auto_start_due(dt("2026-11-24 07:01:59"), schedule, 5)[1],
            "2026-11-24T07:02",
        )
        self.assertIsNone(mn.auto_start_due(dt("2026-11-24 07:02:00"), schedule, 5))
        self.assertEqual(
            mn.auto_start_due(dt("2026-11-24 18:56:30"), schedule, 5)[1],
            "2026-11-24T19:01",
        )


class TestAutoControlBehavior(unittest.TestCase):
    def fake_watcher(self):
        cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {})
        cfg["policy"]["auto_start_maa"] = True
        cfg["policy"]["auto_quit_maa"] = True
        cfg["policy"]["auto_start_lead_minutes"] = 5
        cfg["policy"]["auto_quit_delay_seconds"] = 0
        watcher = object.__new__(mn.Watcher)
        watcher.cfg = cfg
        watcher.dry_run = False
        watcher.schedule = [(7, 2)]
        watcher.state = {}
        watcher.active = None
        watcher.last_auto_check = 0.0
        watcher.pending_quit_at = None
        watcher.pending_quit_slot = ""
        return watcher

    def test_auto_start_once_in_window(self):
        watcher = self.fake_watcher()
        opened = []
        watcher._maa_running = lambda: False
        watcher._open_maa = lambda: opened.append(True) or True
        watcher._check_auto_start(dt("2026-11-24 06:58:00"))
        self.assertEqual(opened, [True])
        self.assertIn("2026-11-24T07:02", watcher.state["auto_started"])
        watcher._check_auto_start(dt("2026-11-24 06:58:10"))
        self.assertEqual(len(opened), 1)

    def test_auto_start_skips_if_already_running(self):
        watcher = self.fake_watcher()
        opened = []
        watcher._maa_running = lambda: True
        watcher._open_maa = lambda: opened.append(True) or True
        watcher._check_auto_start(dt("2026-11-24 06:58:00"))
        self.assertEqual(opened, [])

    def test_pending_quit_fires(self):
        watcher = self.fake_watcher()
        quit_called = []
        watcher._maa_running = lambda: True
        watcher._quit_maa = lambda: quit_called.append(True)
        watcher.pending_quit_at = dt("2026-11-24 07:45:00")
        watcher.pending_quit_slot = "2026-11-24T07:02"
        watcher._check_pending_quit(dt("2026-11-24 07:45:01"))
        self.assertEqual(quit_called, [True])
        self.assertIsNone(watcher.pending_quit_at)

    def test_no_webhook_skips_notification(self):
        cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {})
        cfg["notify"]["webhook"] = ""
        cfg["feishu"]["webhook"] = ""
        watcher = object.__new__(mn.Watcher)
        watcher.cfg = cfg
        watcher.feishu_ready = mn.feishu_configured(cfg)
        self.assertFalse(watcher._should_notify({"status": "success"}))
        self.assertFalse(watcher._should_notify({"status": "failed"}))

    def test_no_webhook_still_allows_auto_control(self):
        watcher = self.fake_watcher()
        watcher.feishu_ready = False
        opened = []
        watcher._maa_running = lambda: False
        watcher._open_maa = lambda: opened.append(True) or True
        watcher._check_auto_start(dt("2026-11-24 06:58:00"))
        self.assertEqual(opened, [True])


class TestConfiguredSchedule(unittest.TestCase):
    def test_config_schedule_times_wins(self):
        cfg = mn.load_config(ROOT / "config.example.json")
        cfg["maa"]["schedule_times"] = ["08:30", "20:15"]
        self.assertEqual(mn.read_schedule(cfg), [(8, 30), (20, 15)])

    def test_parse_schedule_times(self):
        self.assertEqual(
            mn.parse_schedule_times(["07:02", "19:01", "bad", "25:00", "07:02"]),
            [(7, 2), (19, 1)],
        )


class TestSchedulePlist(unittest.TestCase):
    def test_read_schedule_from_prefs_plist(self):
        cfg = mn.load_config(ROOT / "config.example.json")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prefs.plist"
            value = json.dumps(
                [
                    {"hour": 7, "minute": 2, "isEnabled": True},
                    {"hour": 19, "minute": 1, "isEnabled": True},
                    {"hour": 12, "minute": 0, "isEnabled": False},
                ]
            )
            path.write_bytes(
                plistlib.dumps({"MAAScheduledDailyTaskTimer": value})
            )
            cfg["maa"]["schedule_plist"] = str(path)
            self.assertEqual(mn.read_schedule(cfg), [(7, 2), (19, 1)])


class TestLegacyNotifyConfig(unittest.TestCase):
    def test_feishu_config_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({
                "feishu": {
                    "webhook": "https://example.invalid/hook",
                    "secret": "s",
                    "keyword": "MAA",
                    "notify_on_success": False,
                }
            }))
            cfg = mn.load_config(path)
            notify = mn.get_notify(cfg)
            self.assertEqual(notify["provider"], "feishu")
            self.assertEqual(notify["webhook"], "https://example.invalid/hook")
            self.assertFalse(notify["notify_on_success"])


class TestNotificationProviders(unittest.TestCase):
    def report(self):
        run = mn.Run.create(
            "2026-11-23T07:02", dt("2026-11-23 07:02"), expected_fight_twice()
        )
        for task in run.tasks:
            task.begin(dt("2026-11-23 07:02"))
            task.complete(dt("2026-11-23 07:03"))
        run.end_time = dt("2026-11-23 07:40")
        run.status = "success"
        return mn.build_report(run, mn.deep_merge(mn.DEFAULT_CONFIG, {}))

    def test_generic_payload(self):
        cfg = mn.deep_merge(
            mn.DEFAULT_CONFIG,
            {"notify": {"provider": "generic", "webhook": "https://example.invalid/hook"}},
        )
        payload = mn.build_feishu_payload(self.report(), cfg)
        self.assertEqual(payload["status"], "success")
        self.assertIn("report", payload)
        self.assertIn("MAA", payload["title"])

    def test_bark_payload(self):
        cfg = mn.deep_merge(
            mn.DEFAULT_CONFIG,
            {"notify": {"provider": "bark", "webhook": "https://example.invalid/key"}},
        )
        payload = mn.build_feishu_payload(self.report(), cfg)
        self.assertEqual(payload["group"], "MAA")
        self.assertIn("body", payload)

    def test_provider_alias(self):
        cfg = mn.deep_merge(
            mn.DEFAULT_CONFIG,
            {"notify": {"provider": "企业微信", "webhook": "https://example.invalid/hook"}},
        )
        self.assertEqual(mn.get_notify(cfg)["provider"], "wecom")


class TestRealLogs(unittest.TestCase):
    def setUp(self):
        self.cfg = mn.load_config(ROOT / "config.example.json")
        self.gui = mn.expand_path(self.cfg["maa"]["gui_log"])

    def historical_cfg(self):
        """2026-11-23 时任务列表只有两个刷理智，避免被本机当前配置影响。"""
        tmp = Path(tempfile.mkdtemp(prefix="maa-plist-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        tasks = [
            {"enabled": True, "task": {"startup": {"_0": {}}}},
            {"enabled": True, "task": {"recruit": {"_0": {}}}},
            {"enabled": True, "task": {"infrast": {"_0": {}}}},
            {"enabled": True, "task": {"fight": {"_0": {"stage": "PR-A-1"}}}},
            {"enabled": True, "task": {"fight": {"_0": {"stage": "1-7"}}}},
            {"enabled": True, "task": {"mall": {"_0": {}}}},
            {"enabled": True, "task": {"award": {"_0": {}}}},
            {"enabled": True, "task": {"switchTheme": {"_0": {"themes": ["齐聚"]}}}},
        ]
        path = tmp / "Default.plist"
        path.write_bytes(plistlib.dumps(tasks))
        cfg = mn.deep_merge(mn.DEFAULT_CONFIG, self.cfg)
        cfg["maa"]["daily_tasks_plist"] = str(path)
        return cfg

    def _asst_error_available(self) -> bool:
        """本机 asst 日志是否还保留 2026-11-23 07:0x 的错误行。"""
        for key in ("asst_log", "asst_bak_log"):
            path = mn.expand_path(self.cfg["maa"][key])
            if not path.exists():
                continue
            for line in mn.read_tail_lines(path):
                if (
                    mn.ASST_ERR_RE.match(line)
                    and "2026-11-23 07:0" in line
                ):
                    return True
        return False

    def test_replay_2026_11_23_0702(self):
        if not self.gui.exists():
            self.skipTest("本机没有 MAA gui.log")
        if "2026-11-23 07:02" not in self.gui.read_text(errors="replace"):
            self.skipTest("本机日志不包含 2026-11-23 07:02")
        if not self._asst_error_available():
            self.skipTest("本机 asst 日志已轮转，无法校验失败原因")
        start = dt("2026-11-23 07:02")
        end = dt("2026-11-23 07:45")
        report = mn.replay_run(self.historical_cfg(), start, end, "07:02")
        self.assertIsNotNone(report)
        assert report is not None
        self.assertEqual(report["status"], "partial")
        task_map = {item["display"]: item for item in report["tasks"]}
        self.assertEqual(task_map["刷理智（PR-A-1）"]["state"], "error")
        self.assertEqual(task_map["刷理智（1-7）"]["state"], "completed")
        reason = task_map["刷理智（PR-A-1）"]["reason"]
        if not reason:
            self.skipTest("本机 asst 日志已轮转，无法校验失败原因")
        self.assertIn("关卡识别失败", reason)

    @unittest.skipUnless(mn.MAA_DAILY_PLIST.exists(), "本机没有 MAA 任务清单")
    def test_expected_tasks_from_real_plist(self):
        tasks = mn.load_expected_tasks(self.cfg)
        fights = [item for item in tasks if item.key == "fight"]
        details = [item.detail for item in fights]
        if "PR-A-1" not in details or "1-7" not in details:
            self.skipTest("本机 MAA 任务列表不含 PR-A-1 / 1-7")
        self.assertGreaterEqual(len(fights), 2)
        self.assertFalse(any(item.key == "closedown" for item in tasks))


if __name__ == "__main__":
    unittest.main()


class TestScreenWake(unittest.TestCase):
    def test_wake_window_lead_and_grace(self):
        schedule = [(7, 2)]
        self.assertIsNotNone(mn.wake_window_for(schedule, dt("2026-11-24 07:01:05"), 60, 30))
        self.assertIsNone(mn.wake_window_for(schedule, dt("2026-11-24 07:00:55"), 60, 30))
        self.assertIsNotNone(mn.wake_window_for(schedule, dt("2026-11-24 07:31:00"), 60, 30))
        self.assertIsNone(mn.wake_window_for(schedule, dt("2026-11-24 07:32:01"), 60, 30))

    def test_wake_window_cross_midnight(self):
        # 前一天 23:59 的宽限期跨到第二天凌晨
        self.assertIsNotNone(
            mn.wake_window_for([(23, 59)], dt("2026-11-25 00:20:00"), 60, 30)
        )
        self.assertIsNone(
            mn.wake_window_for([(23, 59)], dt("2026-11-25 00:30:10"), 60, 30)
        )

    def test_screen_state_text(self):
        self.assertEqual(mn.screen_state_text({"locked": True}), "已锁定")
        self.assertEqual(mn.screen_state_text({"display_asleep": True}), "显示器睡眠")
        self.assertEqual(mn.screen_state_text({"display_asleep": False}), "已唤醒")
        self.assertEqual(mn.screen_state_text({}), "未知")

    def test_policy_defaults(self):
        policy = mn.DEFAULT_CONFIG["policy"]
        self.assertTrue(policy["wake_screen"])
        self.assertEqual(policy["wake_lead_seconds"], 60)
        self.assertTrue(policy["keep_awake"])
        self.assertEqual(policy["keep_awake_max_minutes"], 240)


class TestKeepAwake(unittest.TestCase):
    class FakeProc:
        pid = 4321

        def __init__(self):
            self.rc = None
            self.terminated = False

        def poll(self):
            return self.rc

        def terminate(self):
            self.terminated = True
            self.rc = 0

        def wait(self, timeout=None):
            return 0

        def kill(self):
            self.rc = -9

    def test_start_and_stop(self):
        proc = self.FakeProc()
        with mock.patch.object(mn, "CAFFEINATE_BIN", sys.executable):
            with mock.patch.object(mn.subprocess, "Popen", return_value=proc) as popen:
                keeper = mn.KeepAwake()
                self.assertTrue(keeper.start())
                self.assertTrue(keeper.active)
                args = popen.call_args[0][0]
                self.assertIn("-dims", args)
                self.assertIn("-w", args)
                keeper.stop()
                self.assertFalse(keeper.active)
                self.assertTrue(proc.terminated)

    def test_start_missing_caffeinate(self):
        with mock.patch.object(mn, "CAFFEINATE_BIN", "/nonexistent/caffeinate"):
            keeper = mn.KeepAwake()
            self.assertFalse(keeper.start())
            self.assertFalse(keeper.active)


class TestWatcherWake(unittest.TestCase):
    class FakeKeeper:
        def __init__(self):
            self.active = False
            self.starts = 0
            self.stops = 0

        def start(self):
            self.starts += 1
            self.active = True
            return True

        def stop(self):
            self.stops += 1
            self.active = False

    def fake_watcher(self, **policy):
        cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {"policy": policy})
        watcher = object.__new__(mn.Watcher)
        watcher.cfg = cfg
        watcher.project = "maa"
        watcher.dry_run = False
        watcher.schedule = [(7, 2)]
        watcher.active = None
        watcher.keeper = self.FakeKeeper()
        watcher.state = {"handled_slots": {}}
        watcher.awake_until = None
        watcher.awake_capped = False
        watcher.prestart_woken = set()
        now = dt("2026-11-24 07:01:10")
        watcher.last_wake_attempt = now.timestamp()
        return watcher

    def test_watcher_initializes_prestart_woken(self):
        cfg = mn.deep_merge(mn.DEFAULT_CONFIG, {})
        with mock.patch.object(mn, "load_expected_tasks", return_value=[]):
            with mock.patch.object(mn, "read_schedule", return_value=[(7, 2)]):
                with mock.patch.object(
                    mn,
                    "load_state",
                    return_value={"installed_at": "2026-11-24T00:00:00"},
                ):
                    with mock.patch.object(mn, "GuiTail"):
                        with mock.patch.object(mn, "ReasonFinder"):
                            with mock.patch.object(
                                mn, "check_maa_access", return_value=(True, "", "")
                            ):
                                watcher = mn.Watcher(cfg, Path("config.json"))
        self.assertEqual(watcher.prestart_woken, set())

    def test_starts_in_window_and_stops_after(self):
        watcher = self.fake_watcher()
        with mock.patch.object(mn, "screen_state", return_value={"locked": False, "awake": True}):
            watcher._check_wake(dt("2026-11-24 07:01:10"))
        self.assertEqual(watcher.keeper.starts, 1)
        self.assertIsNotNone(watcher.awake_until)
        watcher._check_wake(dt("2026-11-24 07:40:00"))
        self.assertEqual(watcher.keeper.stops, 1)

    def test_stops_once_run_finished_inside_grace(self):
        """运行 07:15 结束、grace 到 07:32，不能把屏幕占到 07:32。"""
        watcher = self.fake_watcher()
        with mock.patch.object(mn, "screen_state", return_value={"locked": False, "awake": True}):
            watcher._check_wake(dt("2026-11-24 07:01:10"))
            watcher.active = SimpleNamespace(slot_key="2026-11-24T07:02")
            watcher._check_wake(dt("2026-11-24 07:10:00"))
            self.assertTrue(watcher.keeper.active)
            watcher.active = None
            watcher.state["handled_slots"]["2026-11-24T07:02"] = "sent"
            watcher._check_wake(dt("2026-11-24 07:15:10"))
        self.assertEqual(watcher.keeper.stops, 1)
        self.assertFalse(watcher.keeper.active)

    def test_wake_before_slot_once(self):
        watcher = self.fake_watcher()
        with mock.patch.object(mn, "wake_display", return_value=True) as wake:
            with mock.patch.object(
                mn, "screen_state", return_value={"locked": False, "awake": True}
            ):
                watcher._check_wake(dt("2026-11-24 07:01:55"))
                watcher._check_wake(dt("2026-11-24 07:01:56"))
        self.assertEqual(wake.call_count, 1)

    def test_keeps_awake_during_manual_run(self):
        watcher = self.fake_watcher()
        watcher.active = SimpleNamespace(slot_key="manual")
        with mock.patch.object(mn, "screen_state", return_value={"locked": False, "awake": True}):
            watcher._check_wake(dt("2026-11-24 12:00:00"))
        self.assertEqual(watcher.keeper.starts, 1)

    def test_keeps_awake_past_grace_while_run_active(self):
        watcher = self.fake_watcher()
        with mock.patch.object(mn, "screen_state", return_value={"locked": False, "awake": True}):
            watcher._check_wake(dt("2026-11-24 07:01:10"))
        # 07:32 是 slot + grace，窗口结束；但运行仍在，不能释放。
        watcher.active = SimpleNamespace(slot_key="2026-11-24T07:02")
        with mock.patch.object(mn, "screen_state", return_value={"locked": False, "awake": True}):
            watcher._check_wake(dt("2026-11-24 07:40:00"))
        self.assertEqual(watcher.keeper.stops, 0)
        self.assertTrue(watcher.keeper.active)

    def test_long_run_keeps_awake_past_grace(self):
        """复现 2026-12-05：15:05 的跑批到 16:06 才结束，15:35 不能释放保活。"""
        watcher = self.fake_watcher()
        watcher.schedule = [(15, 5)]
        watcher.active = SimpleNamespace(slot_key="2026-12-05T15:05")
        awake = {"locked": False, "awake": True}
        with mock.patch.object(mn, "screen_state", return_value=awake):
            watcher._check_wake(dt("2026-12-05 15:04:04"))
            watcher.last_wake_attempt = 0
            watcher._check_wake(dt("2026-12-05 15:35:00"))
        self.assertGreaterEqual(watcher.keeper.starts, 1)
        self.assertTrue(watcher.keeper.active)
        self.assertEqual(watcher.keeper.stops, 0)
        # 运行结束、窗口也早已结束时才释放。
        watcher.active = None
        watcher._check_wake(dt("2026-12-05 16:06:00"))
        self.assertEqual(watcher.keeper.stops, 1)

    def test_disabled_stops_keeper(self):
        watcher = self.fake_watcher(wake_screen=False)
        watcher.keeper.active = True
        watcher._check_wake(dt("2026-11-24 07:01:10"))
        self.assertEqual(watcher.keeper.stops, 1)

    def test_cap_releases_and_does_not_restart(self):
        watcher = self.fake_watcher()
        watcher.keeper.active = True
        watcher.awake_until = dt("2026-11-24 07:01:00")
        watcher._check_wake(dt("2026-11-24 07:01:10"))
        self.assertEqual(watcher.keeper.stops, 1)
        self.assertTrue(watcher.awake_capped)
        watcher._check_wake(dt("2026-11-24 07:01:20"))
        self.assertEqual(watcher.keeper.starts, 0)


class TestGuiTailRotation(unittest.TestCase):
    def test_rotation_drains_unread_tail(self):
        """轮转（rename 成 .bak + 新文件）时不能丢掉旧文件末尾没读的部分。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "maafw.log"
            path.write_text("a\nb\n", encoding="utf-8")
            tail = mn.GuiTail(path)
            self.assertEqual(tail.read_new(), ["a", "b"])
            # 追加两条但还没读，日志就轮转了
            with path.open("a", encoding="utf-8") as fh:
                fh.write("c\n")
            path.rename(Path(tmp) / "maafw.bak.log")
            path.write_text("d\n", encoding="utf-8")
            self.assertEqual(tail.read_new(), ["c", "d"])

    def test_truncate_resets_from_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gui.log"
            path.write_text("a\nb\n", encoding="utf-8")
            tail = mn.GuiTail(path)
            self.assertEqual(tail.read_new(), ["a", "b"])
            path.write_text("c\n", encoding="utf-8")
            self.assertEqual(tail.read_new(), ["c"])

    def test_truncate_recovers_tail_from_backup(self):
        """原地截断时从 .bak.*.log.gz 补回 last_ts 之后、live 文件里已被截掉的行。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "maafw.log"
            path.write_text(
                "[2026-12-14 12:53:32.000][INF] a\n"
                "[2026-12-14 12:53:33.000][INF] b\n",
                encoding="utf-8",
            )
            tail = mn.GuiTail(path)
            self.assertEqual(len(tail.read_new()), 2)
            # 轮转备份：b 已读过，done 是截断前最后一条、没读到
            backup = Path(tmp) / "maafw.bak.2026.12.14-12.53.34.319.log.gz"
            with gzip.open(backup, "wt", encoding="utf-8") as fh:
                fh.write("[2026-12-14 12:53:33.000][INF] b\n")
                fh.write("[2026-12-14 12:53:34.318][INF] done\n")
            # live 文件被原地截断后重新写入
            path.write_text("[2026-12-14 12:53:35.000][INF] next\n", encoding="utf-8")
            self.assertEqual(
                tail.read_new(),
                [
                    # 同毫秒的 b 也会被补读（重复行由事件去重兜底），
                    # 这样 12:37:43.915 的信用点购物完成事件才不会丢。
                    "[2026-12-14 12:53:33.000][INF] b",
                    "[2026-12-14 12:53:34.318][INF] done",
                    "[2026-12-14 12:53:35.000][INF] next",
                ],
            )

    def test_truncate_recovers_same_timestamp_lines(self):
        """与 last_ts 同毫秒的事件（信用点购物完成事件）不能被过滤掉。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "maafw.log"
            path.write_text(
                "[2026-12-15 12:37:43.915][INF] task end: CreditShoppingMain\n",
                encoding="utf-8",
            )
            tail = mn.GuiTail(path)
            self.assertEqual(
                tail.read_new(),
                ["[2026-12-15 12:37:43.915][INF] task end: CreditShoppingMain"],
            )
            backup = Path(tmp) / "maafw.bak.2026.12.15-12.37.43.916.log.gz"
            with gzip.open(backup, "wt", encoding="utf-8") as fh:
                fh.write(
                    "[2026-12-15 12:37:43.915][INF] task end: CreditShoppingMain\n"
                )
                fh.write(
                    "[2026-12-15 12:37:43.915][INF] !!!OnEventNotify!!! "
                    "Tasker.Task.Succeeded CreditShoppingMain\n"
                )
            path.write_text(
                "[2026-12-15 12:37:44.000][INF] next\n", encoding="utf-8"
            )
            self.assertIn(
                "[2026-12-15 12:37:43.915][INF] !!!OnEventNotify!!! "
                "Tasker.Task.Succeeded CreditShoppingMain",
                tail.read_new(),
            )

    def test_truncate_survives_partial_gzip_backup(self):
        """轮转时 .gz 备份可能还没写完，补读失败不能把 watcher 打挂。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "maafw.log"
            path.write_text(
                "[2026-12-15 12:00:00.000][INF] a\n"
                "[2026-12-15 12:00:00.100][INF] b\n",
                encoding="utf-8",
            )
            tail = mn.GuiTail(path)
            self.assertEqual(len(tail.read_new()), 2)
            backup = Path(tmp) / "maafw.bak.2026.12.15-12.00.01.log.gz"
            with gzip.open(backup, "wt", encoding="utf-8") as fh:
                fh.write("[2026-12-15 12:00:01.000][INF] done\n")
            data = backup.read_bytes()
            backup.write_bytes(data[:-5])
            path.write_text("[2026-12-15 12:00:02.000][INF] next\n", encoding="utf-8")
            self.assertEqual(
                tail.read_new(), ["[2026-12-15 12:00:02.000][INF] next"]
            )

    def test_truncate_recovers_out_of_order_lines(self):
        """行时间戳交错时，last_ts 之前几秒内、但实际未读的事件也要补回来。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "maafw.log"
            path.write_text(
                "[2026-12-16 12:38:42.797][INF] leave\n", encoding="utf-8"
            )
            tail = mn.GuiTail(path)
            self.assertEqual(tail.read_new(), ["[2026-12-16 12:38:42.797][INF] leave"])
            backup = Path(tmp) / "maafw.bak.2026.12.16-12.38.42.798.log.gz"
            with gzip.open(backup, "wt", encoding="utf-8") as fh:
                fh.write(
                    "[2026-12-16 12:38:42.787][INF] !!!OnEventNotify!!! "
                    "Tasker.Task.Failed AutoStockStapleSchedule\n"
                )
                fh.write("[2026-12-16 12:38:42.797][INF] leave\n")
            path.write_text(
                "[2026-12-16 12:38:43.000][INF] next\n", encoding="utf-8"
            )
            recovered = tail.read_new()
            self.assertIn(
                "[2026-12-16 12:38:42.787][INF] !!!OnEventNotify!!! "
                "Tasker.Task.Failed AutoStockStapleSchedule",
                recovered,
            )

    def test_truncate_waits_for_backup_completion(self):
        """轮转的 gz 还没写完时补读失败，不丢事件，下个 tick 备份写完后再补回。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "maafw.log"
            path.write_text(
                "[2026-12-17 12:40:15.900][INF] a\n"
                "[2026-12-17 12:40:16.000][INF] b\n",
                encoding="utf-8",
            )
            tail = mn.GuiTail(path)
            self.assertEqual(len(tail.read_new()), 2)
            backup = Path(tmp) / "maafw.bak.2026.12.17-12.40.16.380.log.gz"
            with gzip.open(backup, "wt", encoding="utf-8") as fh:
                fh.write("[2026-12-17 12:40:16.100][INF] done\n")
            data = backup.read_bytes()
            backup.write_bytes(data[:-8])  # 去掉 gzip 尾部，模拟还在压缩
            path.write_text(
                "[2026-12-17 12:40:16.500][INF] next\n", encoding="utf-8"
            )
            first = tail.read_new()
            self.assertNotIn("[2026-12-17 12:40:16.100][INF] done", first)
            with gzip.open(backup, "wt", encoding="utf-8") as fh:
                fh.write("[2026-12-17 12:40:16.100][INF] done\n")
            second = tail.read_new()
            self.assertIn("[2026-12-17 12:40:16.100][INF] done", second)

    def test_truncate_recovers_backup_tail_when_cutoff_late(self):
        """cutoff 落在备份事件之后时，靠最后 300 行兜底把完成事件捞回来。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "maafw.log"
            path.write_text(
                "[2026-12-18 12:54:05.900][INF] live-late\n", encoding="utf-8"
            )
            tail = mn.GuiTail(path)
            self.assertEqual(
                tail.read_new(), ["[2026-12-18 12:54:05.900][INF] live-late"]
            )
            backup = Path(tmp) / "maafw.bak.2026.12.18-12.54.05.886.log.gz"
            with gzip.open(backup, "wt", encoding="utf-8") as fh:
                fh.write("[2026-12-18 12:54:05.800][INF] old\n")
                fh.write(
                    "[2026-12-18 12:54:05.885][INF] "
                    "complete-AutoEssenceSchedule\n"
                )
            path.write_text(
                "[2026-12-18 12:54:05.950][INF] next\n", encoding="utf-8"
            )
            self.assertIn(
                "[2026-12-18 12:54:05.885][INF] complete-AutoEssenceSchedule",
                tail.read_new(),
            )

    def test_truncate_waits_for_tmp_backup_to_be_renamed(self):
        """MaaFramework 先写 .gz.<ts>.tmp 再改名；不要读 .tmp，也不丢轮转事件。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "maafw.log"
            path.write_text(
                "[2026-12-19 12:39:40.380][INF] x\n"
                "[2026-12-19 12:39:40.388][INF] y\n",
                encoding="utf-8",
            )
            tail = mn.GuiTail(path)
            tail.read_new()
            stamp = "2026.12.19-12.39.40.688"
            tmp_file = (
                Path(tmp)
                / ("maafw.bak.%s.log.gz.2026.12.19-12.39.40.876.tmp" % stamp)
            )
            final = Path(tmp) / ("maafw.bak.%s.log.gz" % stamp)
            with gzip.open(tmp_file, "wt", encoding="utf-8") as fh:
                fh.write("[2026-12-19 12:39:40.687][INF] Outpost done\n")
            path.write_text(
                "[2026-12-19 12:39:40.900][INF] next\n", encoding="utf-8"
            )
            first = tail.read_new()
            self.assertNotIn("[2026-12-19 12:39:40.687][INF] Outpost done", first)
            tmp_file.rename(final)
            second = tail.read_new()
            self.assertIn("[2026-12-19 12:39:40.687][INF] Outpost done", second)

    def test_seek_end_ignores_existing_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gui.log"
            path.write_text("old\n", encoding="utf-8")
            tail = mn.GuiTail(path)
            tail.seek_end()
            self.assertEqual(tail.read_new(), [])
            with path.open("a", encoding="utf-8") as fh:
                fh.write("new\n")
            self.assertEqual(tail.read_new(), ["new"])

    def test_restored_ident_mismatch_reads_from_start(self):
        """watcher 重启后从 state 恢复的 ident 已过期、又没有旧 fd 时，从头读。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "maafw.log"
            path.write_text("a\n", encoding="utf-8")
            tail = mn.GuiTail(path)
            tail.ident = (0, 0)
            tail.offset = 100
            self.assertEqual(tail.read_new(), ["a"])
