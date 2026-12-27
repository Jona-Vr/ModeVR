"""Tests locaux, sans modifier la configuration réelle du PC ou du casque."""
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import mode_vr as vr


class ModeVRTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.reg = {}
        self.names = {"client.exe": {1}}
        self.now = 0
        self.enterContext(patch.multiple(
            vr, OPTIONS={"cooler", "power", "quiet"}, ROOT=root, SETTINGS=root / "steamvr.vrsettings", STATE=root / "session.json",
            STOP=root / "stop", ALYX_VIDEO=root / "video.txt", COMPOSITOR_LOG=root / "vrcompositor.txt",
            processes=lambda: self.names,
            reg_read=lambda path, key: self.reg.get((path, key)),
            reg_write=lambda path, key, value: self.reg.__setitem__((path, key), value)))
        self.enterContext(patch.object(vr.time, "sleep", self.advance))
        self.enterContext(patch.object(vr.time, "monotonic", lambda: self.now))
        self.enterContext(patch.object(vr, "notice"))
        self.enterContext(patch.object(vr.logging, "info"))
        self.enterContext(patch.object(vr, "link_log", return_value=None))
        self.enterContext(patch.object(vr.logging, "exception"))
        vr.SETTINGS.write_text('{"steamvr":{"enableHomeApp":true},"steam.app.546560":{"DominantHand":1}}')

    def advance(self, seconds):
        self.now += seconds

    def fake_cooler(self, token, directory, result=0):
        # Autre processus, vrais objets de synchronisation Windows, aucun accès MSI.
        source = r"""
import ctypes as ct, mmap, sys, struct
k = ct.WinDLL('kernel32', use_last_error=True)
k.OpenMutexW.restype = k.OpenEventW.restype = ct.c_void_p
name = 'Local\\ModeVRCommunity.Cooler.' + sys.argv[1]
lock = k.OpenMutexW(0x100000, False, name)
ready = k.OpenEventW(2, False, name + '.ready')
assert lock and ready
with mmap.mmap(-1, 24, tagname=name+'.rpm') as out:
    struct.pack_into('<iiii', out, 0, 2300, 2400, 6000, 5900)
    if sys.argv[2] == '0':
        assert k.SetEvent(ct.c_void_p(ready))
        assert k.WaitForSingleObject(ct.c_void_p(lock), 8000) == 0
sys.exit(int(sys.argv[2]))
"""
        child = subprocess.Popen([sys.executable, "-I", "-c", source, token, str(result)],
                                 creationflags=vr.HIDDEN)
        self.addCleanup(child.wait, timeout=10)
        vr.KERNEL.OpenProcess.restype = vr.wt.HANDLE
        return vr.KERNEL.OpenProcess(0x101000, False, child.pid)

    def test_cooling_release_and_speed_report(self):
        cooling = vr.Cooling()
        self.addCleanup(cooling.stop)
        with patch.object(vr, "launch_cooler", self.fake_cooler):
            cooling.start()
            self.assertIsNotNone(cooling.process)
            self.assertEqual(cooling.rpm(8), "6000 / 5900 tr/min")
            cooling.stop()
            self.assertIn("désactivation confirmée", cooling.status)
            self.assertIsNone(cooling.process)
            vr.notice.assert_not_called()

    def test_cooling_already_on_and_unavailable(self):
        for code, expected in [(10, "déjà actif"), (34, "non confirmée"), (21, "à vérifier")]:
            cooling = vr.Cooling()
            with patch.object(vr, "launch_cooler", lambda token, directory: self.fake_cooler(token, directory, code)):
                cooling.start()
                self.assertIsNone(cooling.process)
                self.assertIn(expected, cooling.status)
                cooling.stop()
                if code == 10:
                    vr.notice.assert_not_called()

    def test_cooling_user_declined_and_game_running(self):
        with patch.object(vr, "launch_cooler", side_effect=vr.ct.WinError(1223)) as launch:
            cooling = vr.Cooling()
            cooling.start()
            self.assertIn("refusée", cooling.status)
            self.assertIsNone(cooling.lock)
            self.names["hlvr.exe"] = {1}
            vr.Cooling().start()
            launch.assert_called_once()

    def test_isolated_cooling_test_does_not_change_session(self):
        with patch.object(vr, "launch_cooler", self.fake_cooler), patch.object(vr, "restore") as restore, \
                patch.object(vr, "prepare_stream") as prepare, patch.object(vr, "launch") as launch:
            vr.main("testcooler")
            self.assertIn("6000 / 5900", vr.notice.call_args.args[0])
            self.assertFalse(vr.STATE.exists())
            self.assertFalse(self.reg)
            restore.assert_not_called()
            prepare.assert_not_called()
            launch.assert_not_called()
        with patch.object(vr, "launch_cooler") as fan:
            vr.save({"quiet": "avant"})
            vr.main("testcooler")
            self.assertEqual(json.loads(vr.STATE.read_bytes()), {"quiet": "avant"})
            fan.assert_not_called()

    def test_cooling_return_on_link_timeout_cancel_or_error(self):
        with patch.object(vr, "Cooling") as helper, patch.object(vr, "silence_notifications"), \
                patch.object(vr, "configure_power"), \
                patch.object(vr, "thermal_counters"), patch.object(vr, "prepare_stream"), \
                patch.object(vr, "wait_for_link", side_effect=[False, RuntimeError("essai")]):
            vr.main("start")
            vr.main("steamlink")
            helper.return_value.start.side_effect = vr.STOP.touch
            vr.main("start")
            self.assertEqual(helper.return_value.stop.call_count, 3)
            self.assertFalse(vr.STATE.exists())
            self.assertFalse(vr.STOP.exists())
            vr.main("restore")
            self.assertEqual(helper.return_value.start.call_count, 3)

    def test_cooling_on_normal_and_manual_vr_exit(self):
        with patch.object(vr, "Cooling") as helper, patch.object(vr, "silence_notifications"), \
                patch.object(vr, "configure_power"), \
                patch.object(vr, "thermal_counters"), patch.object(vr, "prepare_stream"), \
                patch.object(vr, "wait_for_link", return_value=True), \
                patch.object(vr, "configure", return_value=True), patch.object(vr, "window_guard"), \
                patch.object(vr, "prevent_restarts"), patch.object(vr, "silent_session") as game, \
                patch.object(vr, "after_session") as report:
            vr.main("start")
            game.side_effect = vr.STOP.touch
            vr.main("steamlink")
            self.assertEqual(helper.return_value.start.call_count, 2)
            self.assertEqual(helper.return_value.stop.call_count, 2)
            report.assert_called_once()

    def test_quiet_profile_late_confirmation_and_restore(self):
        calls = ["normal", "normal", "normal", vr.QUIET, vr.QUIET, vr.QUIET, "normal"]
        with patch.object(vr, "quiet_profile", side_effect=calls) as profile, \
                patch.object(vr, "set_windows_toasts",
                             lambda on: vr.reg_write(vr.PUSH, "ToastEnabled", int(on))):
            self.assertTrue(vr.silence_notifications({}))
            self.assertEqual(self.now, 0.1 + 0.2)
            self.assertTrue(vr.restore())
            self.assertEqual([a.args for a in profile.call_args_list if a.args],
                             [(vr.QUIET,), ("normal",)])
            self.assertIsNone(vr.reg_read(vr.PUSH, "ToastEnabled"))
            self.assertIsNone(vr.reg_read(vr.RUN_ONCE, "ModeVRCommunity_Retour"))

    def test_failed_quiet_profile_keeps_boost_and_enters_vr(self):
        events = []
        with patch.object(vr, "launch_cooler", self.fake_cooler), \
                patch.object(vr, "quiet_profile", return_value="normal"), \
                patch.object(vr, "set_windows_toasts",
                             lambda on: vr.reg_write(vr.PUSH, "ToastEnabled", int(on))), \
                patch.object(vr, "thermal_counters"), \
                patch.object(vr, "configure_power", side_effect=lambda state: events.append("power")), \
                patch.object(vr, "wait_for_link", side_effect=lambda sl, msg: events.append(msg) or True), \
                patch.object(vr, "configure", return_value=True), patch.object(vr, "window_guard"), \
                patch.object(vr, "prevent_restarts"), patch.object(vr, "after_session"), \
                patch.object(vr, "silent_session", side_effect=lambda: events.append((
                    vr.reg_read(vr.PUSH, "ToastEnabled"), vr.reg_read(vr.REMOTE, "EncodeWidth"),
                    vr.steam_value(vr.APP, vr.RESOLUTION)))):
            vr.main("start")
            self.assertEqual(events[0], "power")
            self.assertIn("activation confirmée", events[1])
            self.assertEqual(events[2], (0, 3456, 75))
            self.assertFalse(vr.STATE.exists())
            self.assertIsNone(vr.reg_read(vr.PUSH, "ToastEnabled"))
            self.assertIsNone(vr.reg_read(vr.REMOTE, "EncodeWidth"))
            vr.notice.assert_not_called()

    def test_windows_notification_services_unavailable(self):
        with patch.object(vr, "quiet_profile", side_effect=OSError("indisponible")), \
                patch.object(vr, "set_windows_toasts", side_effect=RuntimeError("indisponible")):
            self.assertFalse(vr.silence_notifications({}))
            self.assertTrue(vr.restore())
            self.assertFalse(vr.STATE.exists())

    def test_muted_notifications_and_manual_choice_preserved(self):
        vr.reg_write(vr.PUSH, "ToastEnabled", 0)
        with patch.object(vr, "quiet_profile", side_effect=["avant", vr.QUIET, "manuel"]) as profile, \
                patch.object(vr, "set_windows_toasts") as toast:
            self.assertTrue(vr.silence_notifications({}))
            self.assertTrue(vr.restore())
            self.assertEqual(profile.call_count, 3)
            toast.assert_not_called()

    def test_video_roundtrip(self):
        data = (b'"video.cfg"\r\n{\r\n\t"setting.r_texture_stream_max_resolution"\t"4096"\r\n'
                b'\t"setting.snd_steamaudio_reverb_order" "1"\r\n'
                b'\t"setting.volume_fog_depth"\t"96"\r\n'
                b'\t"setting.cl_particle_fallback_multiplier"\t"1.250000"\r\n}\r\n')
        vr.ALYX_VIDEO.write_bytes(data)
        state = {}
        vr.set_alyx_video(state)
        self.assertIn(b'"2048"', vr.ALYX_VIDEO.read_bytes())
        self.assertEqual(len(state["alyx_video"]), 3)
        self.assertTrue(vr.restore())
        self.assertEqual(vr.ALYX_VIDEO.read_bytes(), data)

    def test_video_lower_and_manual_values(self):
        original = (b'"setting.r_texture_stream_max_resolution" "1024"\n'
                    b'"setting.volume_fog_depth" "96"\n"setting.vr_aoproxy_enable" "1"\n')
        patched, undo = vr.video_patch(original)
        self.assertIn(b'"1024"', patched)
        manual = patched.replace(b'"64"', b'"48"')
        restored, _ = vr.video_patch(manual, undo)
        self.assertEqual(restored, original.replace(b'"96"', b'"48"'))

    def test_no_write_to_running_game_and_deferred_restore(self):
        source = b'"setting.r_texture_stream_max_resolution" "4096"\n'
        vr.ALYX_VIDEO.write_bytes(source)
        self.names["hlvr.exe"] = {1}
        vr.set_alyx_video({})
        self.assertEqual(vr.ALYX_VIDEO.read_bytes(), source)
        del self.names["hlvr.exe"]
        vr.prepare_stream({})
        self.names["hlvr.exe"] = {1}

        def finish_game():
            self.assertIsNone(vr.reg_read(vr.REMOTE, "EncodeWidth"))
            self.assertIn(b'"2048"', vr.ALYX_VIDEO.read_bytes())
            self.names.pop("hlvr.exe")

        with patch.object(vr, "wait_for_alyx_shutdown", finish_game):
            self.assertTrue(vr.restore(wait_video=True))
        self.assertEqual(vr.ALYX_VIDEO.read_bytes(), source)

    def test_steam_link_bypasses_meta(self):
        state = {}
        vr.prepare_stream(state, steam_link=True)
        self.assertNotIn("link_width", state)
        self.assertEqual(vr.steam_value(vr.APP, vr.RESOLUTION), vr.ALYX_SCALE)
        self.names["vrserver.exe"] = {2}
        with patch.object(vr, "launch") as launch, patch.object(vr, "link_ready") as ready:
            self.assertTrue(vr.wait_for_link(True))
            launch.assert_not_called()
            ready.assert_not_called()
        del self.names["vrserver.exe"]
        self.assertTrue(vr.restore())

    def test_after_session_counts_only_new_steam_events(self):
        vr.COMPOSITOR_LOG.write_bytes(
            b"Sat Dec 26 2026 10:30:28.546 [Info] - Failed Watchdog timeout in thread Render\n"
            b"Sat Dec 26 2026 13:29:24.351 [Error] - Aborting GetDeltas(Compositor) disjoint!\n"
            b"Sat Dec 26 2026 13:29:26.486 [Warning] - WaitForAcquire timed out\n")
        started = datetime(2026, 12, 26, 13)
        self.assertEqual(vr.compositor_events(started)[:3], (1, 0, 1))
        self.assertEqual(vr.compositor_events(started.replace(hour=10))[:3], (1, 1, 1))

    def test_link_report_uses_actual_width_and_only_current_session(self):
        path = vr.ROOT / "Service_test.txt"
        path.write_bytes(
            b"26/12 13:15:00.010 setGpuStreamChannelParms(width=3200, height=1800)\n"
            b"bad event=oculus_pc_xrs_stats_event encode_width=5555, encoder_backups=9999\n"
            b"26/12 15:02:05.463 event=oculus_pc_xrs_stats_event encode_width=4096, encoder_backups=38\n"
            b"26/12 15:03:12.174 event=oculus_pc_xrs_stats_event encode_width=4096, encoder_backups=447\n"
            b"26/12 15:04:00.000 event=oculus_pc_xrs_stats_event encode_width=999, encoder_backups=999\n")
        with patch.object(vr, "link_log", return_value=path):
            report = vr.link_session_summary(datetime(2026, 12, 26, 14, 57), datetime(2026, 12, 26, 15, 3, 32))
        self.assertIn("4096", report[0])
        self.assertIn("3456", report[1])
        self.assertIn("447", report[2])
        self.assertIn("15:03:12", report[2])
        self.assertNotIn("3200", str(report))
        self.assertNotIn("999", str(report))

    def test_steam_link_report_does_not_read_meta(self):
        started = datetime.now() - vr.timedelta(seconds=90)
        with patch.object(vr, "thermal_counters", return_value=None), patch.object(vr, "link_log") as link:
            vr.after_session(started, None, "test", steam_link=True)
            link.assert_not_called()

    def test_after_session_skips_game_and_handles_reset(self):
        started = datetime.now() - vr.timedelta(seconds=300)
        report = vr.ROOT / "Derniere-session-VR.txt"
        with patch.object(vr, "thermal_counters", return_value=(2, 0, 10000000)) as read:
            self.names["hlvr.exe"] = {1}
            vr.after_session(started, (100, 0, 0))
            read.assert_not_called()
            del self.names["hlvr.exe"]
            vr.after_session(started, (100, 0, 0))
        content = report.read_text(encoding="utf-8-sig")
        self.assertIn("réinitialisé", content)
        self.assertIn("10.0 s", content)

    def test_slow_connection(self):
        with patch.object(vr, "link_ready", lambda _: self.now >= 190):
            self.assertTrue(vr.wait_for_link())
            self.assertGreaterEqual(self.now, 190)

    def test_no_link_and_manual_cancel(self):
        with patch.object(vr, "link_ready", return_value=False):
            self.assertFalse(vr.wait_for_link())
            self.assertEqual(self.now, 600)
            vr.STOP.touch()
            self.assertFalse(vr.wait_for_link())
            self.assertEqual(self.now, 600)

    def test_progress(self):
        lines = [b"26/12 09:36:29.056 Total frames submitted to ULL: 1,",
                 b"26/12 09:36:34.065 Total frames submitted to ULL: 352,"]
        now = datetime(2026, 12, 26, 9, 36, 35)
        self.assertTrue(vr.video_progress(lines, now))
        self.assertFalse(vr.video_progress(lines[:1], now))
        self.assertFalse(vr.video_progress(lines + [b"WinUsb_Initialize("], now))
        self.assertFalse(vr.video_progress(lines, now.replace(minute=37)))

    def test_prepare_and_restore(self):
        before = json.loads(vr.SETTINGS.read_bytes())
        state = {}
        vr.prepare_stream(state)
        vr.configure_steam(state)
        self.assertEqual(vr.reg_read(vr.REMOTE, "EncodeWidth"), 3456)
        self.assertEqual(vr.steam_value(vr.APP, vr.RESOLUTION), 75)
        self.assertFalse(vr.steam_value("steamvr", vr.HOME_APP))
        self.assertTrue(vr.restore())
        self.assertIsNone(vr.reg_read(vr.REMOTE, "EncodeWidth"))
        self.assertEqual(json.loads(vr.SETTINGS.read_bytes()), before)

    def test_lower_settings_kept(self):
        vr.reg_write(vr.REMOTE, "EncodeWidth", 3200)
        vr.write_steam(vr.APP, vr.RESOLUTION, 65)
        vr.prepare_stream({})
        self.assertEqual(vr.reg_read(vr.REMOTE, "EncodeWidth"), 3200)
        self.assertEqual(vr.steam_value(vr.APP, vr.RESOLUTION), 65)
        self.assertTrue(vr.restore())

    def test_manual_changes_survive(self):
        vr.prepare_stream({})
        vr.reg_write(vr.REMOTE, "EncodeWidth", 3664)
        vr.write_steam(vr.APP, vr.RESOLUTION, 85)
        self.assertTrue(vr.restore())
        self.assertEqual(vr.reg_read(vr.REMOTE, "EncodeWidth"), 3664)
        self.assertEqual(vr.steam_value(vr.APP, vr.RESOLUTION), 85)

    def test_old_session(self):
        vr.write_steam(vr.APP, vr.RESOLUTION, 80)
        vr.save({"scale": None})
        self.assertTrue(vr.restore())
        self.assertIsNone(vr.steam_value(vr.APP, vr.RESOLUTION))

    def test_power_error_restores_only_temporary_copy(self):
        active = "381b4222-f694-41f0-9685-ff5bb260df2e"
        state = {}
        calls = []

        def fake(args):
            calls.append(args)
            if "PROCFREQMAX1" in args:
                raise OSError("Unrecognized")
            return state["vr_power"]["temporary"]

        with patch.object(vr, "run", fake), patch.object(vr, "power_plan", return_value=active):
            with self.assertRaises(OSError):
                vr.configure_power(state)
            self.assertTrue(vr.restore())
        self.assertEqual(calls[-1], [vr.POWERCFG, "/delete", state["vr_power"]["temporary"]])
        self.assertFalse(any("/setactive" in c for c in calls))

    def test_link_does_not_count_old_or_partial_lines_twice(self):
        class Clock(datetime):
            @classmethod
            def now(cls):
                return cls(2026, 12, 26, 9, 45, 54)

        path = vr.ROOT / "Service_test.txt"
        path.write_bytes(b"old Dropping frame 1 due to encoder backup\n"
                         b"26/12 09:45:23.003 setGpuStreamChannelParms(width=3456, height=1856)\n"
                         b"26/12 09:45:47.928 Total frames submitted to ULL: 38659,\n")
        with patch.object(vr, "link_log", return_value=path), patch.object(vr, "datetime", Clock):
            link = vr.LinkStats()
            self.assertEqual(link.sample(), [3456, "", ""])
            with path.open("ab") as out:
                out.write(b"26/12 09:45:52.937 Total frames submitted to ULL: 38941,\nDropping frame 2")
            self.assertEqual(link.sample(), [3456, 56.3, 0])
            with path.open("ab") as out:
                out.write(b" due to encoder backup\n")
            self.assertEqual(link.sample(), [3456, "", 1])
            self.assertEqual(link.sample(), [3456, "", 0])

    def test_previous_stream_not_used(self):
        path = vr.ROOT / "Service_test.txt"
        stamp = (datetime.now() - vr.timedelta(minutes=3)).strftime("%d/%m %H:%M:%S.000").encode()
        path.write_bytes(stamp + b" setGpuStreamChannelParms(width=4096, height=2208)\n"
                         + stamp + b" Total frames submitted to ULL: 38659,\n")
        with patch.object(vr, "link_log", return_value=path):
            link = vr.LinkStats()
            self.assertEqual(link.sample(), ["", "", ""])
            self.assertEqual(link.sample(), ["", "", ""])

    def test_year_boundary(self):
        lines = [b"31/12 23:59:57.000 Total frames submitted to ULL: 123,",
                 b"01/01 00:00:02.000 Total frames submitted to ULL: 483,"]
        self.assertTrue(vr.video_progress(lines, datetime(2027, 1, 1, 0, 0, 3)))

    def test_quiet_session_survives_steamvr_restart_without_measurements(self):
        sleeps = []

        def names():
            if self.now < 20:
                return {"vrserver.exe": {1}}
            if 56 <= self.now < 1477:
                return {"vrserver.exe": {2}, "hlvr.exe": {3}}
            return {}

        def wait(ids):
            sleeps.append(ids)
            self.advance(20 if 1 in ids else 1421)

        with patch.object(vr, "processes", names), patch.object(vr, "wait_for_vr_exit", wait), \
                patch.object(vr, "LinkStats") as link, \
                patch.object(vr, "run") as run:
            vr.silent_session()
            link.assert_not_called()
            run.assert_not_called()
        self.assertEqual(sleeps, [{1}, {2, 3}])
        self.assertEqual(self.now, 1477 + vr.RESTART_GRACE)
        self.assertFalse(list(vr.ROOT.glob("VR-*.csv")))

    def test_quiet_session_manual_stop(self):
        self.names["vrserver.exe"] = {1}
        with patch.object(vr, "wait_for_vr_exit", lambda ids: vr.STOP.touch()):
            vr.silent_session()
        self.assertEqual(self.now, 0)

    def test_guard_does_not_target_unrelated_executables(self):
        self.assertEqual(vr.background_target(vr.ONEDRIVE), "onedrive.exe")
        self.assertEqual(vr.background_target(vr.OVERWOLF.parent / "1.0/Overwolf.exe"), "overwolf.exe")
        for path in (vr.ROOT / "OneDrive.exe", vr.ROOT / "Overwolf.exe", vr.OVERWOLF.parent / "other.exe",
                     vr.LINK, vr.OPENVR, vr.ROOT / "msedge.exe"):
            self.assertIsNone(vr.background_target(path))

    def test_launch_protection_released_on_error(self):
        exe = vr.ROOT / "studio64.exe"
        exe.write_bytes(b"fixture")
        with patch.object(vr, "paused_programs", return_value=[exe]):
            with self.assertRaisesRegex(RuntimeError, "fin du test"):
                with vr.prevent_restarts():
                    with self.assertRaises(PermissionError):
                        exe.read_bytes()
                    raise RuntimeError("fin du test")
            self.assertEqual(exe.read_bytes(), b"fixture")

    def test_base_profile_never_asks_for_elevation_or_closes_apps(self):
        self.names.update({"onedrive.exe": {55}, "overwolf.exe": {27}, "studio64.exe": {33}})
        with patch.object(vr, "OPTIONS", set()), patch.object(vr, "Cooling") as cooling, \
                patch.object(vr, "Nvidia") as nv, patch.object(vr, "configure_power") as power, \
                patch.object(vr, "silence_notifications") as quiet, patch.object(vr, "run") as run, \
                patch.object(vr, "close_background") as close, patch.object(vr, "guard_windows") as guard, \
                patch.object(vr, "wait_for_link", return_value=True), patch.object(vr, "thermal_counters"), \
                patch.object(vr, "silent_session") as game, patch.object(vr, "after_session"):
            self.assertEqual(list(vr.paused_programs()), [])
            vr.main("steamlink")
            game.assert_called_once()
            for fn in (cooling.return_value.start, power, nv, quiet, run, close, guard):
                fn.assert_not_called()
            self.assertFalse(vr.STATE.exists())

    def test_steam_extra_library_and_missing_game(self):
        steam, lib = vr.ROOT / "Steam", vr.ROOT / "Other Lib"
        (steam / "steamapps").mkdir(parents=True)
        game = lib / "steamapps/common/Test/settings"
        game.parent.mkdir(parents=True)
        game.touch()
        (steam / "steamapps/libraryfolders.vdf").write_text('"path"     ' + json.dumps(str(lib)),
                                                            encoding="utf-8")
        self.assertEqual(vr.game_path(steam, "Test/settings"), game)
        self.assertEqual(vr.game_path(steam, "missing"), steam / "steamapps/common/missing")

    def test_unsupported_msi_cannot_build_or_prompt(self):
        with patch.object(vr, "msi_supported", return_value=False), \
                patch.object(vr, "run") as run, patch.object(vr, "launch_cooler") as launch:
            with self.assertRaises(ValueError):
                vr.build_cooler(vr.ROOT)
            self.assertEqual(vr.dispatch(["testcooler"]), 1)
            run.assert_not_called()
            launch.assert_not_called()

    def test_preflight_has_no_side_effects_and_blocks_running_game(self):
        self.names["hlvr.exe"] = {1}
        with patch.object(vr, "start_logging") as start, patch.object(vr, "main") as main:
            self.assertTrue(vr.preflight())
            self.assertEqual(vr.dispatch(["start"]), 1)
            self.assertEqual(vr.dispatch(["start", "unknown"]), 2)
            start.assert_not_called()
            main.assert_not_called()
            self.assertFalse(self.reg)
            self.assertFalse(vr.STATE.exists())

    def test_setup_fails_closed_for_unknown_steam_format(self):
        vr.SETTINGS.write_bytes(b'{"steamvr":[]}')
        self.assertTrue(any("SteamVR" in issue for issue in vr.preflight()))
        self.assertEqual(vr.SETTINGS.read_bytes(), b'{"steamvr":[]}')

    def test_read_only_menu_does_not_preselect_extras(self):
        import tkinter as tk
        real_root = tk.Tk
        def hidden_root():
            window = real_root()
            window.withdraw()
            return window
        def inspect(window):
            window.update_idletasks()
            def widgets(parent):
                for child in parent.winfo_children():
                    yield child
                    yield from widgets(child)
            try:
                options = [w for w in widgets(window) if isinstance(w, tk.Checkbutton)]
                self.assertEqual(len(options), 7)
                self.assertFalse(any(int(window.getvar(w.cget("variable"))) for w in options))
                self.assertLess(window.winfo_reqheight(), window.winfo_screenheight())
                self.assertLess(window.winfo_reqwidth(), window.winfo_screenwidth())
            finally:
                window.destroy()
        with patch.object(tk, "Tk", hidden_root), patch.object(real_root, "mainloop", inspect), \
                patch.object(vr, "msi_supported", return_value=False), patch.object(vr.subprocess, "Popen") as run:
            vr.menu()
            run.assert_not_called()


class EventTests(unittest.TestCase):
    def test_notifications_stop_and_exit(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(vr, "ROOT", Path(temp)), \
                patch.object(vr, "STOP", Path(temp) / "stop"):
            with subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(1)"],
                                  creationflags=vr.HIDDEN) as child:
                signal = vr.threading.Timer(0.10, vr.STOP.touch)
                signal.start()
                try:
                    vr.wait_for_vr_exit([child.pid])
                    self.assertTrue(vr.STOP.exists())
                    self.assertIsNone(child.poll())
                    vr.STOP.unlink()
                    vr.wait_for_vr_exit([child.pid])
                    self.assertEqual(child.wait(timeout=2), 0)
                finally:
                    signal.cancel()

    def test_real_window_event_is_delivered_once(self):
        # Lancer une fenêtre invisible et simuler le chemin du programme ciblé.
        source = """
import ctypes as c, time
user = c.windll.user32
user.CreateWindowExW.restype = c.c_void_p
hwnd = user.CreateWindowExW(0, 'STATIC', 'ModeVR test', 0, 0, 0, 0, 0, None, None, None, None)
assert hwnd
time.sleep(2.2)
user.DestroyWindow(c.c_void_p(hwnd))
"""
        examine = vr.window_program

        def fake(hwnd):
            pid, path = examine(hwnd)
            return (pid, vr.ONEDRIVE) if path == Path(sys.executable) else (None, None)

        with patch.object(vr, "window_program", fake), patch.object(vr, "close_background") as close, \
                patch.object(vr, "OPTIONS", {"onedrive.exe"}), vr.window_guard():
            with subprocess.Popen([sys.executable, "-I", "-c", source], creationflags=vr.HIDDEN) as child:
                self.assertEqual(child.wait(timeout=10), 0)
                close.assert_called_once_with(child.pid, "onedrive.exe")


if __name__ == "__main__":
    unittest.main()
