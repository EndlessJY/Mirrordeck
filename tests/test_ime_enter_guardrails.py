from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parent.parent


class ImeEnterGuardrailTests(unittest.TestCase):
    def test_server_paste_waits_for_finish_before_next_key(self):
        controller = (
            ROOT
            / "vendor/scrcpy-source/server/src/main/java/com/genymobile/scrcpy/control/Controller.java"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "pressReleaseKeycode(KeyEvent.KEYCODE_PASTE, Device.INJECT_MODE_WAIT_FOR_FINISH);",
            controller,
        )
        self.assertNotIn(
            "pressReleaseKeycode(KeyEvent.KEYCODE_PASTE, Device.INJECT_MODE_ASYNC);",
            controller,
        )

    def test_send_enter_releases_ctrl_and_meta_and_defers_after_paste(self):
        input_mgr = (
            ROOT / "vendor/scrcpy-source/app/src/input_manager.c"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "sc_lanadb_send_enter(bool release_ctrl, bool release_meta)",
            input_mgr,
        )
        self.assertIn('push_keycode(im, AKEYCODE_META_LEFT, false, 0, "META_LEFT");', input_mgr)
        self.assertIn('push_keycode(im, AKEYCODE_META_RIGHT, false, 0, "META_RIGHT");', input_mgr)
        self.assertIn('push_keycode(im, AKEYCODE_CTRL_LEFT, false, 0, "CTRL_LEFT");', input_mgr)
        self.assertIn('push_keycode(im, AKEYCODE_CTRL_RIGHT, false, 0, "CTRL_RIGHT");', input_mgr)
        self.assertIn("sc_lanadb_ms_since_last_paste()", input_mgr)
        self.assertIn("MIRRORDECK_ENTER_AFTER_PASTE_MS", input_mgr)

    def test_titlebar_enter_interceptor_respects_ime_composing_and_modifier_mask(self):
        titlebar = (
            ROOT / "vendor/scrcpy-source/app/src/sys/macos/titlebar.m"
        ).read_text(encoding="utf-8")
        self.assertIn("sc_lanadb_is_ime_composing()", titlebar)
        self.assertIn("hasMarkedText", titlebar)
        self.assertIn(
            "sc_lanadb_send_enter(held == NSEventModifierFlagControl,\n"
            "                                     held == NSEventModifierFlagCommand);",
            titlebar,
        )


if __name__ == "__main__":
    unittest.main()
