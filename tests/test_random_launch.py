#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""随机拉起（random_launch）的回归测试。

只依赖标准库：
    PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s tests -v
"""

import sys
import unittest
from datetime import datetime
from pathlib import Path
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


def make_cfg(**overrides):
    return mn.deep_merge(mn.DEFAULT_CONFIG, overrides)


def fake_watcher(cls=mn.Watcher, **attrs):
    watcher = object.__new__(cls)
    watcher.cfg = make_cfg()
    watcher.dry_run = False
    watcher.state = {"handled_slots": {}}
    watcher.base_schedule = [(7, 0)]
    watcher.schedule = [(7, 0)]
    watcher.active = None
    watcher.last_random_write_check = 0.0
    watcher.last_random_sync_check = 0.0
    for key, value in attrs.items():
        setattr(watcher, key, value)
    return watcher


class TestRandomOffset(unittest.TestCase):
    def test_offset_within_window(self):
        for day in range(1, 29):
            for hour, minute in [(0, 10), (7, 0), (12, 30), (23, 50)]:
                offset = mn.random_launch_offset(
                    "2026-12-%02d" % day, "maa", hour, minute
                )
                self.assertGreaterEqual(offset, -mn.RANDOM_LAUNCH_WINDOW_MINUTES)
                self.assertLessEqual(offset, mn.RANDOM_LAUNCH_WINDOW_MINUTES)

    def test_offset_stable_within_day(self):
        first = mn.random_launch_offset("2026-12-21", "maa", 7, 0)
        for _ in range(5):
            self.assertEqual(first, mn.random_launch_offset("2026-12-21", "maa", 7, 0))

    def test_offset_varies_across_days_and_slots(self):
        days = {
            mn.random_launch_offset("2026-12-%02d" % day, "maa", 7, 0)
            for day in range(1, 29)
        }
        self.assertGreater(len(days), 1)
        slots = {
            mn.random_launch_offset("2026-12-21", "maa", hour, 0)
            for hour in range(24)
        }
        self.assertGreater(len(slots), 1)
        self.assertNotEqual(
            mn.random_launch_offset("2026-12-21", "maa", 7, 0),
            mn.random_launch_offset("2026-12-21", "maaend", 7, 0),
        )

    def test_disabled_returns_base(self):
        base = [(7, 0), (19, 1)]
        self.assertEqual(mn.apply_random_launch(base, "2026-12-21", "maa", False), base)

    def test_multiple_slots_independent_sorted_deduped(self):
        base = [(7, 0), (7, 20), (19, 1)]
        for day in range(1, 29):
            day_str = "2026-12-%02d" % day
            effective = mn.apply_random_launch(base, day_str, "maa", True)
            self.assertEqual(effective, sorted(set(effective)))
            self.assertLessEqual(len(effective), len(base))
            for hour, minute in effective:
                # 每个生效时间都必须落在某个基准时间的 ±30 分钟窗口内
                self.assertTrue(
                    any(
                        abs((hour * 60 + minute) - (bh * 60 + bm))
                        <= mn.RANDOM_LAUNCH_WINDOW_MINUTES
                        for bh, bm in base
                    )
                )

    def test_midnight_clamped(self):
        for day in range(1, 29):
            day_str = "2026-12-%02d" % day
            early = mn.apply_random_launch([(0, 10)], day_str, "maa", True)
            late = mn.apply_random_launch([(23, 50)], day_str, "maa", True)
            self.assertGreaterEqual(early[0][0] * 60 + early[0][1], 0)
            self.assertLessEqual(late[0][0] * 60 + late[0][1], 23 * 60 + 59)

    def test_enabled_flag(self):
        self.assertFalse(mn.random_launch_enabled(make_cfg(), "maa"))
        self.assertTrue(
            mn.random_launch_enabled(make_cfg(maa={"random_launch": True}), "maa")
        )
        for mode, expected in [("launch", True), ("direct", True), ("monitor", False)]:
            cfg = make_cfg(maaend={"random_launch": True, "start_mode": mode})
            self.assertEqual(mn.random_launch_enabled(cfg, "maaend"), expected)


class TestEffectiveSchedule(unittest.TestCase):
    def test_maa_configured_base(self):
        cfg = make_cfg(maa={"schedule_times": ["07:00", "19:01"], "random_launch": True})
        now = dt("2026-12-21 06:00:00")
        expected = mn.apply_random_launch([(7, 0), (19, 1)], "2026-12-21", "maa", True)
        self.assertEqual(mn.effective_schedule_for(cfg, "maa", {}, now), expected)
        cfg_off = make_cfg(maa={"schedule_times": ["07:00", "19:01"]})
        self.assertEqual(
            mn.effective_schedule_for(cfg_off, "maa", {}, now), [(7, 0), (19, 1)]
        )

    def test_maa_stored_marker_wins(self):
        cfg = make_cfg(maa={"schedule_times": ["07:00"], "random_launch": True})
        state = {
            "random_schedule_written": {
                "enabled": True,
                "slots": ["06:41"],
                "date": "2026-12-20",
            }
        }
        now = dt("2026-12-21 06:00:00")
        self.assertEqual(mn.effective_schedule_for(cfg, "maa", state, now), [(6, 41)])

    def test_maa_base_snapshot_prevents_drift(self):
        cfg = make_cfg(maa={"random_launch": True})
        state = {"random_base_schedule": ["07:00", "19:01"]}
        with mock.patch.object(mn, "read_schedule", return_value=[(6, 41)]):
            self.assertEqual(mn.maa_base_schedule(cfg, state), [(7, 0), (19, 1)])

    def test_maaend_direct_uses_daily_random(self):
        cfg = make_cfg(
            maaend={"schedule_times": ["07:05"], "random_launch": True, "start_mode": "direct"}
        )
        state = {"random_schedule_synced": {"enabled": True, "slots": ["06:40"]}}
        now = dt("2026-12-21 06:00:00")
        expected = mn.apply_random_launch([(7, 5)], "2026-12-21", "maaend", True)
        self.assertEqual(mn.effective_schedule_for(cfg, "maaend", state, now), expected)

    def test_maaend_launch_stored_marker_wins(self):
        cfg = make_cfg(
            maaend={"schedule_times": ["07:05"], "random_launch": True, "start_mode": "launch"}
        )
        state = {"random_schedule_synced": {"enabled": True, "slots": ["06:40"]}}
        now = dt("2026-12-21 06:00:00")
        self.assertEqual(mn.effective_schedule_for(cfg, "maaend", state, now), [(6, 40)])


class TestWatcherEffective(unittest.TestCase):
    def test_date_rollover_rerolls(self):
        watcher = fake_watcher(cfg=make_cfg(maa={"random_launch": True}))
        day1 = mn.apply_random_launch([(7, 0)], "2026-12-21", "maa", True)
        watcher.schedule = day1
        watcher._update_effective_schedule(dt("2026-12-22 00:00:05"))
        day2 = mn.apply_random_launch([(7, 0)], "2026-12-22", "maa", True)
        self.assertEqual(watcher.schedule, day2)

    def test_toggle_off_restores_base(self):
        watcher = fake_watcher(cfg=make_cfg(maa={"random_launch": True}))
        watcher._update_effective_schedule(dt("2026-12-21 06:00:00"))
        watcher.cfg = make_cfg()
        watcher._update_effective_schedule(dt("2026-12-21 06:00:02"))
        self.assertEqual(watcher.schedule, [(7, 0)])

    def test_toggle_off_pending_writeback_follows_stored(self):
        # 关闭开关但基准尚未写回 MAA（MAA 一直在运行）：
        # 监控必须继续跟随已存储的随机值，避免误报漏跑
        watcher = fake_watcher(cfg=make_cfg())
        watcher.state["random_schedule_written"] = {
            "enabled": True,
            "slots": ["06:41"],
        }
        watcher._update_effective_schedule(dt("2026-12-21 06:00:00"))
        self.assertEqual(watcher.schedule, [(6, 41)])

    def test_stored_schedule_wins_until_write(self):
        watcher = fake_watcher(cfg=make_cfg(maa={"random_launch": True}))
        watcher.state["random_schedule_written"] = {
            "enabled": True,
            "slots": ["06:41"],
        }
        watcher._update_effective_schedule(dt("2026-12-21 06:00:00"))
        self.assertEqual(watcher.schedule, [(6, 41)])

    def test_slot_for_event_picks_nearest_unhandled(self):
        watcher = fake_watcher()
        watcher.schedule = [(6, 40), (6, 50)]
        slot, key, _late = watcher._slot_for_event(dt("2026-12-21 06:52:00"))
        self.assertEqual(key, "2026-12-21T06:50")
        watcher.state["handled_slots"]["2026-12-21T06:50"] = "sent"
        slot, key, _late = watcher._slot_for_event(dt("2026-12-21 06:52:00"))
        self.assertEqual(key, "2026-12-21T06:40")


class TestMaaRandomWrite(unittest.TestCase):
    def test_writes_when_idle(self):
        watcher = fake_watcher(cfg=make_cfg(maa={"random_launch": True}))
        now = dt("2026-12-21 00:05:00")
        expected = mn.apply_random_launch([(7, 0)], "2026-12-21", "maa", True)
        with mock.patch.object(watcher, "_maa_running", return_value=False):
            with mock.patch.object(watcher, "_save_state"):
                with mock.patch.object(mn, "write_maa_schedule") as write:
                    watcher._check_random_schedule_write(now)
                    write.assert_called_once_with(
                        watcher.cfg, expected, restart=False, require_idle=True
                    )
                    # 同一天第二次 tick 不重复写
                    watcher._check_random_schedule_write(dt("2026-12-21 00:06:00"))
                    self.assertEqual(write.call_count, 1)
        marker = watcher.state["random_schedule_written"]
        self.assertTrue(marker["enabled"])
        self.assertEqual(marker["slots"], ["%02d:%02d" % s for s in expected])

    def test_skips_when_running(self):
        watcher = fake_watcher(cfg=make_cfg(maa={"random_launch": True}))
        with mock.patch.object(watcher, "_maa_running", return_value=True):
            with mock.patch.object(mn, "write_maa_schedule") as write:
                watcher._check_random_schedule_write(dt("2026-12-21 00:05:00"))
                write.assert_not_called()
        self.assertNotIn("random_schedule_written", watcher.state)

    def test_dry_run_does_not_write(self):
        watcher = fake_watcher(cfg=make_cfg(maa={"random_launch": True}), dry_run=True)
        with mock.patch.object(watcher, "_maa_running", return_value=False):
            with mock.patch.object(mn, "write_maa_schedule") as write:
                watcher._check_random_schedule_write(dt("2026-12-21 00:05:00"))
                write.assert_not_called()
        self.assertTrue(watcher.state["random_schedule_written"]["dry_run"])

    def test_failure_retries_after_throttle(self):
        watcher = fake_watcher(cfg=make_cfg(maa={"random_launch": True}))
        with mock.patch.object(watcher, "_maa_running", return_value=False):
            with mock.patch.object(watcher, "_save_state"):
                with mock.patch.object(
                    mn, "write_maa_schedule", side_effect=RuntimeError("boom")
                ) as write:
                    watcher._check_random_schedule_write(dt("2026-12-21 00:05:00"))
                    watcher._check_random_schedule_write(dt("2026-12-21 00:06:00"))
                    self.assertEqual(write.call_count, 1)
                    watcher._check_random_schedule_write(dt("2026-12-21 00:11:00"))
                    self.assertEqual(write.call_count, 2)
        self.assertNotIn("random_schedule_written", watcher.state)

    def test_disable_restores_base_and_clears_snapshot(self):
        watcher = fake_watcher(cfg=make_cfg(maa={"random_launch": True}))
        watcher.state["random_schedule_written"] = {
            "enabled": True,
            "slots": ["06:41"],
        }
        watcher.state["random_base_schedule"] = ["07:00"]
        watcher.cfg = make_cfg()
        with mock.patch.object(watcher, "_maa_running", return_value=False):
            with mock.patch.object(watcher, "_save_state"):
                with mock.patch.object(mn, "write_maa_schedule") as write:
                    watcher._check_random_schedule_write(dt("2026-12-21 10:00:00"))
                    write.assert_called_once_with(
                        watcher.cfg, [(7, 0)], restart=False, require_idle=True
                    )
        self.assertFalse(watcher.state["random_schedule_written"]["enabled"])
        self.assertNotIn("random_base_schedule", watcher.state)

    def test_disabled_without_marker_does_nothing(self):
        watcher = fake_watcher()
        with mock.patch.object(mn, "write_maa_schedule") as write:
            watcher._check_random_schedule_write(dt("2026-12-21 10:00:00"))
            write.assert_not_called()

    def test_dry_run_marker_does_not_block_real_write(self):
        # dry-run 留下的同日标记不能阻止真实 watcher 写入
        watcher = fake_watcher(cfg=make_cfg(maa={"random_launch": True}))
        expected = mn.apply_random_launch([(7, 0)], "2026-12-21", "maa", True)
        watcher.state["random_schedule_written"] = {
            "enabled": True,
            "slots": ["%02d:%02d" % s for s in expected],
            "dry_run": True,
        }
        with mock.patch.object(watcher, "_maa_running", return_value=False):
            with mock.patch.object(watcher, "_save_state"):
                with mock.patch.object(mn, "write_maa_schedule") as write:
                    watcher._check_random_schedule_write(dt("2026-12-21 00:05:00"))
                    write.assert_called_once()
        self.assertNotIn("dry_run", watcher.state["random_schedule_written"])

    def test_disable_with_dry_run_marker_clears_without_write(self):
        watcher = fake_watcher(cfg=make_cfg())
        watcher.state["random_schedule_written"] = {
            "enabled": True,
            "slots": ["06:41"],
            "dry_run": True,
        }
        watcher.state["random_base_schedule"] = ["07:00"]
        with mock.patch.object(watcher, "_save_state"):
            with mock.patch.object(mn, "write_maa_schedule") as write:
                watcher._check_random_schedule_write(dt("2026-12-21 10:00:00"))
                write.assert_not_called()
        self.assertNotIn("random_schedule_written", watcher.state)
        self.assertNotIn("random_base_schedule", watcher.state)

    def test_write_maa_schedule_require_idle_rejects_running(self):
        cfg = make_cfg()
        with mock.patch.object(mn, "maa_process_running", return_value=True):
            with mock.patch.object(mn, "write_json_atomic"):
                with mock.patch.object(
                    mn.subprocess, "check_output", side_effect=RuntimeError("skip")
                ):
                    with mock.patch.object(mn.subprocess, "run") as run:
                        with self.assertRaises(RuntimeError):
                            mn.write_maa_schedule(
                                cfg, [(7, 0)], restart=False, require_idle=True
                            )
                        run.assert_not_called()


class TestMaaEndRandom(unittest.TestCase):
    def fake_end(self, mode="direct", random_launch=True, **attrs):
        cfg = make_cfg(
            maaend={"start_mode": mode, "random_launch": random_launch}
        )
        defaults = dict(
            cfg=cfg,
            instance_name="全套日常",
            direct_triggered=set(),
            pending_start=None,
            last_trigger=None,
            pretask_started_at=None,
        )
        defaults.update(attrs)
        return fake_watcher(mn.MaaEndWatcher, **defaults)

    def test_direct_trigger_follows_effective_slot(self):
        watcher = self.fake_end()
        watcher.base_schedule = [(7, 0)]
        watcher.schedule = [(6, 41)]
        with mock.patch.object(watcher, "_save_state"):
            with mock.patch.object(watcher, "_direct_launch", return_value=True) as launch:
                # 生效 slot 06:41 + 65s 延迟后触发
                watcher._check_direct_trigger(dt("2026-12-21 06:42:10"))
                launch.assert_called_once()
                # 基准时间 07:00 不再重复触发
                watcher._check_direct_trigger(dt("2026-12-21 07:01:10"))
                self.assertEqual(launch.call_count, 1)

    def test_direct_trigger_not_before_effective_slot(self):
        watcher = self.fake_end()
        watcher.schedule = [(6, 41)]
        with mock.patch.object(watcher, "_direct_launch", return_value=True) as launch:
            watcher._check_direct_trigger(dt("2026-12-21 06:41:30"))
            launch.assert_not_called()

    def test_launch_syncs_when_idle(self):
        watcher = self.fake_end(mode="launch")
        watcher.base_schedule = [(7, 5)]
        now = dt("2026-12-21 00:05:00")
        expected = mn.apply_random_launch([(7, 5)], "2026-12-21", "maaend", True)
        with mock.patch.object(watcher, "_save_state"):
            with mock.patch.object(
                mn, "sync_maaend_schedule", return_value=(True, "ok")
            ) as sync:
                watcher._check_random_schedule_sync(now)
                sync.assert_called_once_with(
                    watcher.cfg, expected, instance_name="全套日常", restart=False
                )
        self.assertTrue(watcher.state["random_schedule_synced"]["enabled"])

    def test_launch_sync_defers_when_running(self):
        watcher = self.fake_end(mode="launch")
        with mock.patch.object(
            mn, "sync_maaend_schedule", return_value=(False, "MaaEnd 正在运行")
        ):
            watcher._check_random_schedule_sync(dt("2026-12-21 00:05:00"))
        self.assertNotIn("random_schedule_synced", watcher.state)

    def test_launch_dry_run_does_not_sync(self):
        watcher = self.fake_end(mode="launch", dry_run=True)
        with mock.patch.object(mn, "sync_maaend_schedule") as sync:
            watcher._check_random_schedule_sync(dt("2026-12-21 00:05:00"))
            sync.assert_not_called()
        self.assertTrue(watcher.state["random_schedule_synced"]["dry_run"])

    def test_launch_dry_run_marker_does_not_block_real_sync(self):
        watcher = self.fake_end(mode="launch")
        watcher.base_schedule = [(7, 5)]
        expected = mn.apply_random_launch([(7, 5)], "2026-12-21", "maaend", True)
        watcher.state["random_schedule_synced"] = {
            "enabled": True,
            "slots": ["%02d:%02d" % s for s in expected],
            "dry_run": True,
        }
        with mock.patch.object(watcher, "_save_state"):
            with mock.patch.object(
                mn, "sync_maaend_schedule", return_value=(True, "ok")
            ) as sync:
                watcher._check_random_schedule_sync(dt("2026-12-21 00:05:00"))
                sync.assert_called_once()
        self.assertNotIn("dry_run", watcher.state["random_schedule_synced"])

    def test_launch_disable_with_dry_run_marker_clears_without_sync(self):
        watcher = self.fake_end(mode="launch", random_launch=False)
        watcher.state["random_schedule_synced"] = {
            "enabled": True,
            "slots": ["06:40"],
            "dry_run": True,
        }
        with mock.patch.object(watcher, "_save_state"):
            with mock.patch.object(mn, "sync_maaend_schedule") as sync:
                watcher._check_random_schedule_sync(dt("2026-12-21 10:00:00"))
                sync.assert_not_called()
        self.assertNotIn("random_schedule_synced", watcher.state)

    def test_monitor_mode_ignores_random(self):
        watcher = self.fake_end(mode="monitor")
        self.assertFalse(watcher._random_launch_enabled())
        with mock.patch.object(mn, "sync_maaend_schedule") as sync:
            watcher._check_random_schedule_sync(dt("2026-12-21 00:05:00"))
            sync.assert_not_called()

    def test_launch_effective_follows_stored_until_sync(self):
        watcher = self.fake_end(mode="launch")
        watcher.base_schedule = [(7, 5)]
        watcher.state["random_schedule_synced"] = {
            "enabled": True,
            "slots": ["06:40"],
        }
        watcher._update_effective_schedule(dt("2026-12-21 06:00:00"))
        self.assertEqual(watcher.schedule, [(6, 40)])

    def test_direct_effective_uses_daily_random(self):
        watcher = self.fake_end(mode="direct")
        watcher.base_schedule = [(7, 5)]
        watcher.state["random_schedule_synced"] = {
            "enabled": True,
            "slots": ["06:40"],
        }
        watcher._update_effective_schedule(dt("2026-12-21 06:00:00"))
        expected = mn.apply_random_launch([(7, 5)], "2026-12-21", "maaend", True)
        self.assertEqual(watcher.schedule, expected)


if __name__ == "__main__":
    unittest.main()