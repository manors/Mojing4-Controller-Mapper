import os
import tempfile
import unittest

from config_manager import ConfigManager, format_steps
from protocol import Mojing4State, parse_mojing4_packet
from state_machine import (
    MODE_KEYMAP,
    MODE_MOUSE,
    ControllerStateMachine,
    classify_direction,
    compute_mouse_velocity,
)


class TestProtocol(unittest.TestCase):
    def test_captured_packets(self):
        # Center idle
        st = parse_mojing4_packet(bytes.fromhex("a1 c4 c0 80 00 00 00 00 00 00 00 04 00 09 08 0e"))
        self.assertEqual((st.x, st.y, st.ok, st.back, st.menu), (128, 128, False, False, False))

        # OK pressed
        st = parse_mojing4_packet(bytes.fromhex("a1 c4 a0 60 e0 e0 e0 80 02 00 00 02 02 0f 08 0e"))
        self.assertEqual((st.x, st.y, st.ok, st.back, st.menu), (128, 128, True, False, False))

        # Back pressed
        st = parse_mojing4_packet(bytes.fromhex("a1 c4 c0 80 00 00 20 40 00 02 00 04 02 0b 08 0e"))
        self.assertEqual((st.x, st.y, st.ok, st.back, st.menu), (128, 128, False, True, False))

        # Menu pulse
        st = parse_mojing4_packet(bytes.fromhex("a1 c4 80 c1 e0 20 60 80 00 00 00 06 06 0f 08 0e"))
        self.assertEqual((st.x, st.y, st.ok, st.back, st.menu), (128, 128, False, False, True))

        # Full Up (y=0) - task-83 packet 195
        st = parse_mojing4_packet(bytes.fromhex("a1 c4 80 00 00 20 40 40 00 00 00 00 04 0c 08 0a"))
        self.assertEqual((st.x, st.y), (128, 0))

        # Full Down (y=255) - task-83 packet 203
        st = parse_mojing4_packet(bytes.fromhex("a1 c4 80 38 40 60 c0 40 01 01 01 01 05 0d 08 1e"))
        self.assertEqual((st.x, st.y), (128, 255))

        # Full Left (x=0) - task-83 packet 211
        st = parse_mojing4_packet(bytes.fromhex("a1 c4 a0 40 40 a0 40 40 00 00 00 00 04 05 08 0c"))
        self.assertEqual((st.x, st.y), (0, 128))

        # Full Right (x=255) - task-83 packet 219
        st = parse_mojing4_packet(bytes.fromhex("a1 c4 f8 20 00 e0 c0 40 08 08 08 08 0c 0d 08 0c"))
        self.assertEqual((st.x, st.y), (255, 128))


class TestStateMachine(unittest.TestCase):
    def test_menu_toggles_mode_and_resets(self):
        sm = ControllerStateMachine(initial_mode=MODE_MOUSE)
        # Hold OK, then Menu B -> C while OK is still held; Menu C resets state
        sm.update(Mojing4State(128, 128, ok=True, back=False, menu=False), 1.0)
        self.assertEqual(sm.update(Mojing4State(128, 128, ok=True, back=False, menu=True), 1.1), [])
        evs = sm.update(Mojing4State(128, 128, ok=True, back=False, menu=False), 1.27)
        self.assertEqual(evs, [("mode_changed", MODE_KEYMAP)])
        self.assertEqual(sm.mode, MODE_KEYMAP)
        self.assertFalse(sm._ok_pressed)

    def test_release_trigger_immune_to_xy_jitter(self):
        sm = ControllerStateMachine(initial_mode=MODE_KEYMAP)
        # Press OK, jitter X/Y several times while OK=1 -> must NOT trigger yet
        self.assertEqual(sm.update(Mojing4State(128, 128, ok=True, back=False, menu=False), 1.00), [])
        self.assertEqual(sm.update(Mojing4State(130, 127, ok=True, back=False, menu=False), 1.02), [])
        self.assertEqual(sm.update(Mojing4State(129, 129, ok=True, back=False, menu=False), 1.04), [])
        # Release OK -> triggers once
        evs = sm.update(Mojing4State(128, 128, ok=False, back=False, menu=False), 1.10)
        self.assertEqual(evs, [("trigger", "ok")])

    def test_4_directions_and_debounce_cooldown(self):
        self.assertEqual(classify_direction(128, 128), None)
        self.assertEqual(classify_direction(128, 0), "up")
        self.assertEqual(classify_direction(128, 255), "down")
        self.assertEqual(classify_direction(0, 128), "left")
        self.assertEqual(classify_direction(255, 128), "right")
        # Diagonals map cleanly to nearest 90-deg axis
        self.assertIn(classify_direction(255, 0), ("up", "right"))

        sm = ControllerStateMachine(
            initial_mode=MODE_KEYMAP,
            dir_threshold=45,
            debounce_ms=35,
            cooldown_ms=120,
            repeat_delay_ms=250,
            repeat_interval_ms=33,
        )
        # Brief 10ms glitch should NOT latch
        sm.update(Mojing4State(128, 0, False, False, False), 1.000)
        evs = sm.update(Mojing4State(128, 128, False, False, False), 1.010)
        self.assertEqual(evs, [])

        # Hold UP >= 35ms -> latches and triggers immediately, repeats after repeat_delay_ms at repeat_interval_ms
        sm.update(Mojing4State(128, 0, False, False, False), 2.000)
        evs_latch = sm.tick(2.040)
        self.assertEqual(evs_latch, [("trigger", "up")])
        self.assertEqual(sm.active_dir, "up")
        # Before initial repeat delay (250ms) -> no trigger
        self.assertEqual(sm.tick(2.200), [])
        # After initial repeat delay (2.040 + 0.250 = 2.290) -> 1st repeat
        self.assertEqual(sm.tick(2.295), [("trigger", "up")])
        # Next repeat after 33ms (2.295 + 0.033 = 2.328) -> fast repeat
        self.assertEqual(sm.tick(2.330), [("trigger", "up")])
        # Release -> stops cleanly without extra trigger
        evs_rel = sm.update(Mojing4State(128, 128, False, False, False), 2.360)
        self.assertEqual(evs_rel, [])
        self.assertIsNone(sm.active_dir)

    def test_mouse_velocity_curve(self):
        # Within center deadzone (60) -> 0
        self.assertEqual(
            compute_mouse_velocity(170, 128, center_deadzone=60, edge_deadzone=0, max_speed=50.0, super_rate=0.75, expo=0.40),
            (0.0, 0.0),
        )
        # Just outside center deadzone -> very gentle Betaflight Super Rate speed
        vx_small, vy_small = compute_mouse_velocity(
            200, 128, center_deadzone=60, edge_deadzone=0, max_speed=50.0, super_rate=0.75, expo=0.40
        )
        self.assertGreater(vx_small, 0.0)
        self.assertLess(vx_small, 2.5)
        self.assertAlmostEqual(vy_small, 0.0, places=5)
        # Within edge deadzone (r >= 127 - 15 = 112) -> clamped to max_speed
        vx_edge, vy_edge = compute_mouse_velocity(
            245, 128, center_deadzone=60, edge_deadzone=15, max_speed=50.0, super_rate=0.75, expo=0.40
        )
        self.assertAlmostEqual(vx_edge, 50.0, places=3)
        self.assertAlmostEqual(vy_edge, 0.0, places=5)


class TestConfigManager(unittest.TestCase):
    def test_profile_matching_and_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ConfigManager(os.path.join(tmp, "config.json"))
            cfg.add_app_profile("Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
            matched = cfg.match_profile(r"c:\program files\google\chrome\application\CHROME.EXE")
            self.assertEqual(matched["name"], "Chrome")
            fallback = cfg.match_profile(r"C:\Windows\notepad.exe")
            self.assertEqual(fallback["name"], cfg.data["default_profile"]["name"])
            self.assertEqual(matched["mode"], "mouse")
            matched["mode"] = "keymap"
            cfg.save()
            cfg2 = ConfigManager(os.path.join(tmp, "config.json"))
            self.assertEqual(cfg2.match_profile(r"C:\Program Files\Google\Chrome\Application\chrome.exe")["mode"], "keymap")

    def test_format_steps(self):
        steps = [{"type": "key", "keys": ["ctrl", "c"]}, {"type": "mouse", "button": "left_click"}]
        self.assertEqual(format_steps(steps, "en"), "CTRL+C → Left Click")
        self.assertEqual(format_steps(steps, "zh"), "CTRL+C → 鼠标左键")
        seq = [
            {"type": "key_down", "key": "ctrl"},
            {"type": "key_down", "key": "a"},
            {"type": "key_up", "key": "a"},
            {"type": "key_down", "key": "b"},
            {"type": "key_up", "key": "b"},
            {"type": "key_up", "key": "ctrl"},
        ]
        self.assertEqual(format_steps(seq, "en"), "CTRL↓ → A↓ → A↑ → B↓ → B↑ → CTRL↑")
        mseq = [
            {"type": "mouse_down", "button": "left"},
            {"type": "mouse_up", "button": "left"},
        ]
        self.assertEqual(format_steps(mseq, "en"), "Left↓ → Left↑")
        self.assertEqual(format_steps(mseq, "zh"), "左键↓ → 左键↑")


if __name__ == "__main__":
    unittest.main()
