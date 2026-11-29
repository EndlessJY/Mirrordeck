import ctypes
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent
IME_AREA_C = ROOT / "vendor/scrcpy-source/app/src/ime_area.c"
SCRCPY_SRC = ROOT / "vendor/scrcpy-source/app/src"


class ScImeFRect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("w", ctypes.c_float),
        ("h", ctypes.c_float),
    ]


class ScImeRect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("w", ctypes.c_int),
        ("h", ctypes.c_int),
    ]


class ScImeAnchor(ctypes.Structure):
    _fields_ = [
        ("has_click", ctypes.c_bool),
        ("rx", ctypes.c_float),
        ("ry", ctypes.c_float),
    ]


class ImeAreaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        lib_path = Path(cls._tmpdir.name) / "libime_area.dylib"
        subprocess.run(
            [
                "cc",
                "-shared",
                "-fPIC",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                f"-I{SCRCPY_SRC}",
                str(IME_AREA_C),
                "-lm",
                "-o",
                str(lib_path),
            ],
            check=True,
        )
        cls.lib = ctypes.CDLL(str(lib_path))
        cls.lib.sc_ime_anchor_record_click.argtypes = [
            ctypes.POINTER(ScImeAnchor),
            ctypes.c_float,
            ctypes.c_float,
            ScImeFRect,
        ]
        cls.lib.sc_ime_anchor_record_click.restype = ctypes.c_bool

        cls.lib.sc_ime_compute_text_input_area.argtypes = [
            ctypes.POINTER(ScImeAnchor),
            ctypes.c_int,
            ctypes.c_int,
            ScImeFRect,
            ctypes.POINTER(ScImeRect),
        ]
        cls.lib.sc_ime_compute_text_input_area.restype = ctypes.c_bool

    @classmethod
    def tearDownClass(cls):
        cls._tmpdir.cleanup()

    def assert_rect_inside(self, rect: ScImeRect, w: int, h: int):
        self.assertGreaterEqual(rect.x, 0)
        self.assertGreaterEqual(rect.y, 0)
        self.assertGreater(rect.w, 0)
        self.assertGreater(rect.h, 0)
        self.assertLessEqual(rect.x + rect.w, w)
        self.assertLessEqual(rect.y + rect.h, h)

    def test_default_position_is_near_top_center(self):
        anchor = ScImeAnchor(False, 0.0, 0.0)
        out = ScImeRect()
        ok = self.lib.sc_ime_compute_text_input_area(
            ctypes.byref(anchor), 400, 880, ScImeFRect(0, 0, 400, 880), ctypes.byref(out)
        )
        self.assertTrue(ok)
        self.assert_rect_inside(out, 400, 880)
        # Near top (y around 8% of 880 = 70), horizontally balanced
        self.assertEqual(out.x, 72)
        self.assertEqual(out.y, 70)
        self.assertEqual(out.w, 1)
        self.assertEqual(out.h, 24)

    def test_click_records_ratio_and_follows_bottom_input(self):
        anchor = ScImeAnchor(False, 0.0, 0.0)
        content = ScImeFRect(0, 0, 400, 880)
        recorded = self.lib.sc_ime_anchor_record_click(
            ctypes.byref(anchor), 200.0, 800.0, content
        )
        self.assertTrue(recorded)
        self.assertTrue(anchor.has_click)
        self.assertAlmostEqual(anchor.rx, 0.5, places=4)
        self.assertAlmostEqual(anchor.ry, 800.0 / 880.0, places=4)

        out = ScImeRect()
        ok = self.lib.sc_ime_compute_text_input_area(
            ctypes.byref(anchor), 400, 880, content, ctypes.byref(out)
        )
        self.assertTrue(ok)
        self.assert_rect_inside(out, 400, 880)
        self.assertEqual(out.x, 200)
        self.assertEqual(out.y, 788)  # 800 - 24/2

    def test_click_outside_letterbox_content_is_ignored(self):
        anchor = ScImeAnchor(False, 0.0, 0.0)
        content = ScImeFRect(50, 20, 300, 600)
        self.assertFalse(
            self.lib.sc_ime_anchor_record_click(ctypes.byref(anchor), 10.0, 100.0, content)
        )
        self.assertFalse(
            self.lib.sc_ime_anchor_record_click(ctypes.byref(anchor), 350.0, 100.0, content)
        )
        self.assertFalse(
            self.lib.sc_ime_anchor_record_click(ctypes.byref(anchor), 100.0, 19.0, content)
        )
        self.assertFalse(
            self.lib.sc_ime_anchor_record_click(ctypes.byref(anchor), 100.0, 620.0, content)
        )
        self.assertFalse(anchor.has_click)

    def test_resize_and_rotation_recompute_from_saved_ratio(self):
        anchor = ScImeAnchor(False, 0.0, 0.0)
        # Click bottom-left quadrant in portrait 400x800
        self.assertTrue(
            self.lib.sc_ime_anchor_record_click(
                ctypes.byref(anchor), 100.0, 600.0, ScImeFRect(0, 0, 400, 800)
            )
        )
        # Resize to 600x1200 with 40px horizontal letterbox
        out_scaled = ScImeRect()
        self.assertTrue(
            self.lib.sc_ime_compute_text_input_area(
                ctypes.byref(anchor),
                680,
                1200,
                ScImeFRect(40, 0, 600, 1200),
                ctypes.byref(out_scaled),
            )
        )
        self.assert_rect_inside(out_scaled, 680, 1200)
        self.assertEqual(out_scaled.x, 40 + 150)  # 40 + 0.25 * 600
        self.assertEqual(out_scaled.y, 900 - 12)  # 0.75 * 1200 - 12

        # Rotate to landscape 800x400
        out_rot = ScImeRect()
        self.assertTrue(
            self.lib.sc_ime_compute_text_input_area(
                ctypes.byref(anchor),
                800,
                400,
                ScImeFRect(0, 0, 800, 400),
                ctypes.byref(out_rot),
            )
        )
        self.assert_rect_inside(out_rot, 800, 400)
        self.assertEqual(out_rot.x, 200)  # 0.25 * 800
        self.assertEqual(out_rot.y, 300 - 12)  # 0.75 * 400 - 12

    def test_edge_clamping_keeps_area_within_window_margins(self):
        content = ScImeFRect(0, 0, 400, 880)
        out = ScImeRect()

        # Top-left corner click
        anchor_tl = ScImeAnchor(True, 0.0, 0.0)
        self.assertTrue(
            self.lib.sc_ime_compute_text_input_area(
                ctypes.byref(anchor_tl), 400, 880, content, ctypes.byref(out)
            )
        )
        self.assert_rect_inside(out, 400, 880)
        self.assertEqual(out.x, 16)
        self.assertEqual(out.y, 16)

        # Bottom-right corner click (and out-of-range ratios > 1.0)
        anchor_br = ScImeAnchor(True, 1.5, 1.5)
        self.assertTrue(
            self.lib.sc_ime_compute_text_input_area(
                ctypes.byref(anchor_br), 400, 880, content, ctypes.byref(out)
            )
        )
        self.assert_rect_inside(out, 400, 880)
        self.assertEqual(out.x, 400 - 16 - 1)
        self.assertEqual(out.y, 880 - 24 - 24)

    def test_tiny_and_invalid_windows_never_overflow(self):
        anchor = ScImeAnchor(True, 0.9, 0.9)
        out = ScImeRect()

        # Invalid window sizes return False
        self.assertFalse(
            self.lib.sc_ime_compute_text_input_area(
                ctypes.byref(anchor), 0, 800, ScImeFRect(0, 0, 0, 800), ctypes.byref(out)
            )
        )
        self.assertFalse(
            self.lib.sc_ime_compute_text_input_area(
                ctypes.byref(anchor), 400, -1, ScImeFRect(0, 0, 400, 800), ctypes.byref(out)
            )
        )

        # Tiny windows stay strictly inside bounds
        for w, h in [(1, 1), (4, 4), (16, 20), (30, 30)]:
            ok = self.lib.sc_ime_compute_text_input_area(
                ctypes.byref(anchor), w, h, ScImeFRect(0, 0, 0, 0), ctypes.byref(out)
            )
            self.assertTrue(ok)
            self.assert_rect_inside(out, w, h)

    def test_wiring_guardrails_in_screen_and_input_manager(self):
        screen_c = (SCRCPY_SRC / "screen.c").read_text(encoding="utf-8")
        input_c = (SCRCPY_SRC / "input_manager.c").read_text(encoding="utf-8")

        self.assertIn("SDL_SetTextInputArea(screen->window, &area, 0)", screen_c)
        self.assertIn("sc_screen_update_text_input_area(screen);", screen_c)
        self.assertIn("sc_screen_record_ime_click(im->screen, event->x, event->y);", input_c)
        # Updating the text input area must never stop/restart text input
        self.assertNotIn("SDL_StopTextInput", screen_c)


if __name__ == "__main__":
    unittest.main()
