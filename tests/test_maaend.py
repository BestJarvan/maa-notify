#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""终末地（MaaEnd/MXU）解析层测试。"""

import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import maa_notify as mn  # noqa: E402


def dt(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


class MaaEndProjectFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        macos = self.root / "MaaEnd.app/Contents/MacOS"
        (macos / "tasks").mkdir(parents=True)
        (macos / "locales/interface").mkdir(parents=True)

        (macos / "interface.json").write_text(
            json.dumps(
                {
                    "name": "MaaEnd",
                    "version": "v3.3.0",
                    "resource": [{"name": "官服", "hash": "abc123"}],
                    "import": ["tasks/VisitFriends.json", "tasks/Credit.json"],
                    "task": [],
                }
            ),
            encoding="utf-8",
        )
        (macos / "tasks/VisitFriends.json").write_text(
            """{
  "task": [
    {
      "name": "VisitFriends",
      "label": "$task.VisitFriends.label",
      "entry": "VisitFriendsMain"
    }
  ]
}""",
            encoding="utf-8",
        )
        # JSONC：行内注释、尾逗号、URL 字符串
        (macos / "tasks/Credit.json").write_text(
            """{
  "task": [
    {
      "name": "CreditShoppingN2",
      "label": "$task.CreditShopping.label",
      "entry": "CreditShoppingMain", // 实际入口
    },
    {
      "name": "Closed",
      "label": "$task.Closed.label",
      "entry": "CloseGamePlayCover",
      "url": "https://example.com/a//b",
    },
  ],
}""",
            encoding="utf-8",
        )
        (macos / "locales/interface/zh_cn.json").write_text(
            json.dumps(
                {
                    "task.VisitFriends.label": "🤝拜访好友",
                    "task.CreditShopping.label": "信用点购物",
                    "task.Closed.label": "关闭游戏",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        self.mxu = self.root / "mxu"
        (self.mxu / "config").mkdir(parents=True)
        (self.mxu / "config/mxu-MaaEnd.json").write_text(
            json.dumps(
                {
                    "version": "1.0",
                    "lastActiveInstanceId": "inst1",
                    "instances": [
                        {
                            "id": "inst1",
                            "name": "全套日常",
                            "controllerName": "PlayCover",
                            "tasks": [
                                {"taskName": "__MXU_PRETASK__LaunchGamePlayCover", "enabled": True},
                                {"taskName": "VisitFriends", "enabled": True},
                                {
                                    "taskName": "CreditShoppingN2",
                                    "enabled": False,
                                    "enabledByController": {"PlayCover": True, "ADB": False},
                                },
                                {"taskName": "Closed", "enabled": True},
                                {"taskName": "RemovedTask", "enabled": True},
                            ],
                        },
                        {
                            "id": "inst2",
                            "name": "快速日常",
                            "controllerName": "ADB",
                            "tasks": [{"taskName": "VisitFriends", "enabled": False}],
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        self.cfg = mn.deep_merge(
            mn.DEFAULT_CONFIG,
            {
                "maaend": {
                    "app_path": str(self.root / "MaaEnd.app"),
                    "mxu_data_dir": str(self.mxu),
                }
            },
        )
        self.project = mn.MaaEndProject(self.cfg)

    def tearDown(self):
        self.tmp.cleanup()

    def test_discovers_interface_and_config(self):
        self.assertEqual(len(self.project.tasks), 3)
        self.assertIsNotNone(self.project.config_path)
        self.assertEqual(self.project.config_path.name, "mxu-MaaEnd.json")

    def test_labels_resolved_and_emoji_stripped(self):
        self.assertEqual(self.project.label_for_entry("VisitFriendsMain"), "拜访好友")
        self.assertEqual(self.project.label_for_entry("CreditShoppingMain"), "信用点购物")
        self.assertEqual(self.project.label_for_entry("Unknown"), "Unknown")

    def test_effective_tasks_follow_controller(self):
        instance = self.project.instance("全套日常")
        names = self.project.effective_task_names(instance)
        self.assertIn("VisitFriends", names)
        self.assertIn("CreditShoppingN2", names)  # enabled=false，但 PlayCover 覆盖为 true
        self.assertNotIn("__MXU_PRETASK__LaunchGamePlayCover", names)
        quick = self.project.instance("快速日常")
        self.assertNotIn("VisitFriends", self.project.effective_task_names(quick))

    def test_expected_tasks_use_entries_and_filter_closedown(self):
        instance = self.project.instance("全套日常")
        tasks = self.project.expected_tasks(instance)
        self.assertEqual(
            [(item.key, item.display) for item in tasks],
            [
                ("VisitFriendsMain", "拜访好友"),
                ("CreditShoppingMain", "信用点购物"),
                ("CloseGamePlayCover", "关闭游戏"),
                ("RemovedTask", "RemovedTask"),
            ],
        )
        filtered = self.project.expected_tasks(instance, include_closedown=False)
        self.assertNotIn("CloseGamePlayCover", [item.key for item in filtered])

    def test_instance_lookup_by_id_and_default(self):
        self.assertEqual(self.project.instance("inst2").name, "快速日常")
        self.assertEqual(self.project.instance().name, "全套日常")
        self.assertIsNone(self.project.instance("不存在"))


class TestMaaEndAppLog(unittest.TestCase):
    def test_run_start_and_task_specs(self):
        event = mn.parse_maaend_app_line(
            "2026-12-02 22:45:16 INFO  [MAA] 启动任务, 实例: etylril , 任务数: 21 , cwd: /Applications/MaaEnd.app/Contents/MacOS"
        )
        self.assertEqual(event.kind, "run_start")
        self.assertEqual(event.data["instance_id"], "etylril")
        self.assertEqual(event.data["count"], 21)

        spec = mn.parse_maaend_app_line(
            "2026-12-02 22:45:16 DEBUG [MAA]   任务[3]: entry=CreditShoppingMain, pipelineOverride=[{\"a\":1}]"
        )
        self.assertEqual(spec.kind, "task_spec")
        self.assertEqual(spec.data, {"index": 3, "entry": "CreditShoppingMain"})

    def test_start_failed(self):
        event = mn.parse_maaend_app_line(
            "2026-12-02 22:44:30 WARN  [Task] 实例 全套日常: 任务启动失败: 请先连接设备并加载资源，或在连接面板保存设备配置"
        )
        self.assertEqual(event.kind, "start_failed")
        self.assertEqual(event.data["instance"], "全套日常")
        self.assertIn("请先连接设备", event.data["reason"])

    def test_pretask_started(self):
        event = mn.parse_maaend_app_line(
            "2026-12-07 21:18:03 INFO  [Task] 实例 配置 1: 执行预任务: agent/go-service"
        )
        self.assertEqual(event.kind, "pretask_started")
        self.assertEqual(event.data["source"], "agent/go-service")

    def test_run_done_and_stopped(self):
        done = mn.parse_maaend_app_line(
            "2026-12-02 22:45:18 DEBUG [App] 收到 state-changed，已刷新运行时状态, kind: tasks-completed"
        )
        self.assertEqual(done.kind, "run_done")
        stopped = mn.parse_maaend_app_line(
            "2026-12-02 22:45:16 INFO  [Task] [task-stop#etylril] 停止任务"
        )
        self.assertEqual(stopped.kind, "run_stopped")

    def test_update_and_schedule_trigger(self):
        update = mn.parse_maaend_app_line(
            "2026-12-02 22:17:17 INFO  [App] 更新检查完成: 最新版本=v3.3.0, 有更新=true"
        )
        self.assertEqual(update.kind, "update")
        self.assertTrue(update.data["has_update"])
        self.assertEqual(update.data["version"], "v3.3.0")
        trigger = mn.parse_maaend_app_line(
            "2026-12-02 07:05:00 INFO  [Task] [调度器] 准时触发: 时间槽 07:05, 实例 \"全套日常\", 策略 \"早班\""
        )
        self.assertEqual(trigger.kind, "schedule_trigger")


class TestMaaEndCoreLog(unittest.TestCase):
    PREFIX = (
        "[2026-12-02 22:45:15.828][INF][Px54826][Tx57120][EventDispatcher.hpp][L77]"
        "[void MaaNS::EventDispatcher::notify(void *, std::string_view, const json::value &)] "
    )

    def line(self, message: str, details: str) -> str:
        return (
            self.PREFIX
            + "!!!OnEventNotify!!! [handle=true] [msg=%s] [details=%s]" % (message, details)
        )

    def test_task_started(self):
        event = mn.parse_maaend_core_line(
            self.line(
                "Tasker.Task.Starting",
                '{"task_id":1,"entry":"VisitFriendsMain","uuid":"u","hash":"h"}',
            )
        )
        self.assertEqual(event.kind, "task_started")
        self.assertEqual(event.data["entry"], "VisitFriendsMain")
        self.assertEqual(event.data["task_id"], 1)

    def test_task_failed_with_reason(self):
        event = mn.parse_maaend_core_line(
            self.line(
                "Tasker.Task.Failed",
                '{"task_id":2,"entry":"AutoCollectSchedule","reason":"recognition_timeout"}',
            )
        )
        self.assertEqual(event.kind, "task_failed")
        self.assertEqual(event.data["reason"], "recognition_timeout")

    def test_succeeded_cancelled(self):
        event = mn.parse_maaend_core_line(
            self.line(
                "Tasker.Task.Succeeded",
                '{"task_id":3,"entry":"CloseGamePlayCover","reason":"cancelled"}',
            )
        )
        self.assertEqual(event.kind, "task_completed")
        self.assertEqual(event.data["reason"], "cancelled")

    def test_ignores_other_events(self):
        self.assertIsNone(
            mn.parse_maaend_core_line(
                self.line("Resource.Loading.Succeeded", '{"res_id":1,"status":3000}')
            )
        )

    def test_core_error(self):
        text = (
            "[2026-12-02 22:45:18.076][ERR][Px54826][Tx30657][Controller.cpp][L42]"
            "[bool MaaNS::Controller::screencap()] screencap failed: status 0"
        )
        event = mn.parse_maaend_core_line(text)
        self.assertEqual(event.kind, "core_error")
        self.assertIn("screencap failed", event.data["message"])


if __name__ == "__main__":
    unittest.main()
