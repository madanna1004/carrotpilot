"""The parked HUD follows the comma's screen, the HUD's window leaves that screen alone, and the phone's direct Wi-Fi
link is refused (2026-12-24). No window, no GPU, no USB."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from openpilot.common import comma_screen
from openpilot.selfdrive.carrot import cluster_autorun, wifi_direct
from openpilot.selfdrive.ui import ui_state as ui_module

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cluster"))
import cluster_renderer as renderer_mod  # noqa: E402
import main as hud_main  # noqa: E402

rl = renderer_mod.rl


class TestCommaScreen(unittest.TestCase):
  def setUp(self):
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    self.panel = Path(folder.name)
    for name, value in (("NOTE_PATH", str(self.panel / "note")), ("PANEL", str(self.panel))):
      guard = mock.patch.object(comma_screen, name, value)
      guard.start()
      self.addCleanup(guard.stop)

  def set_panel(self, power, brightness):
    (self.panel / "bl_power").write_text(f"{power}\n")
    (self.panel / "brightness").write_text(f"{brightness}\n")

  def read_panel(self):
    return tuple((self.panel / name).read_text().strip() for name in ("bl_power", "brightness"))

  def test_without_a_note_the_hud_stays_on(self):
    self.assertTrue(comma_screen.lit())
    (self.panel / "note").write_text("")
    self.assertTrue(comma_screen.lit())

  def test_the_note_is_what_the_ui_said_last(self):
    for on in (False, True, True, False):
      comma_screen.note(on)
      self.assertEqual(comma_screen.lit(), on)
    self.assertEqual([p.name for p in self.panel.iterdir()], ["note"])  # nothing left beside it

  def test_opening_a_window_does_not_change_the_panel(self):
    comma_screen.note(True)
    self.set_panel(0, 818)
    with comma_screen.keep_panel():
      self.set_panel(0, 664)  # what raylib does
    self.assertEqual(self.read_panel(), ("0", "818"))

  def test_a_dark_panel_stays_dark(self):
    comma_screen.note(False)
    self.set_panel(4, 0)
    with comma_screen.keep_panel():
      self.set_panel(0, 664)
    self.assertEqual(self.read_panel(), ("4", "0"))

  def test_the_ui_falls_asleep_while_the_window_opens(self):
    comma_screen.note(True)
    self.set_panel(0, 818)
    with comma_screen.keep_panel():
      comma_screen.note(False)
      self.set_panel(4, 0)
      self.set_panel(0, 664)
    self.assertEqual(self.read_panel(), ("4", "0"))

  def test_the_panel_is_put_back_when_the_window_fails(self):
    comma_screen.note(True)
    self.set_panel(0, 818)
    with self.assertRaises(RuntimeError), comma_screen.keep_panel():
      self.set_panel(0, 664)
      raise RuntimeError("no window")
    self.assertEqual(self.read_panel(), ("0", "818"))

  def test_no_panel_here(self):
    with comma_screen.keep_panel():
      pass
    self.assertEqual(list(self.panel.iterdir()), [])


class TestDirectLink(unittest.TestCase):
  def test_command(self):
    asked = []

    def run(command, **kw):
      asked.append((command, kw["timeout"]))
      return NS(stdout="OK\n")

    self.assertTrue(wifi_direct.refuse(run))
    self.assertEqual(asked, [(("wpa_cli", "-i", "wlan0", "set", "tdls_disabled", "1"), 3)])

  def test_a_refusal_that_fails_is_only_false(self):
    self.assertFalse(wifi_direct.refuse(lambda *a, **k: NS(stdout="FAIL\n")))
    for error in (FileNotFoundError(), subprocess.TimeoutExpired("wpa_cli", 3)):
      self.assertFalse(wifi_direct.refuse(mock.Mock(side_effect=error)))


class FakeParams:
  def __init__(self, debug=1, onroad=False, layout=1):
    self.values = {"ClusterHudDebug": debug, "ClusterHudDisplayMode": layout, "ClusterHud": 1}
    self.onroad = onroad

  def get_int(self, name):
    return self.values[name]

  def get(self, name, **kw):
    return self.values.get(name)

  def get_bool(self, name):
    return {"IsOnroad": self.onroad, "IsOffroad": not self.onroad}.get(name, False)


class TestOutput(unittest.TestCase):
  """The HUD's two switches: the one that starts it and the one that stops it while it runs."""
  def answers(self, lit, **kw):
    params = FakeParams(**kw)
    running = hud_main.ClusterHudOutputGateParamReader.__new__(hud_main.ClusterHudOutputGateParamReader)
    running._params = params
    with mock.patch.object(comma_screen, "lit", lambda: lit):
      start, stay = cluster_autorun._hud_output_allowed(params), running.allowed()
    self.assertEqual(start, stay)
    return stay

  def test_parked_it_follows_the_comma_screen(self):
    self.assertTrue(self.answers(lit=True))
    self.assertFalse(self.answers(lit=False))

  def test_driving_it_is_on_even_with_the_comma_screen_off(self):
    self.assertTrue(self.answers(lit=False, onroad=True))
    self.assertTrue(self.answers(lit=False, onroad=True, debug=0))

  def test_the_other_settings_mean_what_they_did(self):
    self.assertFalse(self.answers(lit=True, debug=0))  # off while parked
    self.assertFalse(self.answers(lit=True, layout=0))  # off
    self.assertFalse(self.answers(lit=True, layout=0, onroad=True))


class TestUiNote(unittest.TestCase):
  """The UI says when its screen sleeps: 30 s after the last touch while parked, and never on its own while driving."""
  def setUp(self):
    self.notes, self.now = [], 1000.0
    self.state = NS(params=None, started=True, ignition=True, light_sensor=-1, projection_read_only=False,
                    sm=NS(valid={}, alive={}))
    for guard in (mock.patch.object(ui_module, "ui_state", self.state), mock.patch.object(ui_module, "PC", False),
                  mock.patch.object(ui_module.HARDWARE, "set_display_power"),
                  mock.patch.object(ui_module.HARDWARE, "set_screen_brightness"),
                  mock.patch.object(ui_module.gui_app, "set_should_render"),
                  mock.patch.object(ui_module.time, "monotonic", lambda: self.now),
                  mock.patch.object(comma_screen, "note", self.notes.append)):
      guard.start()
      self.addCleanup(guard.stop)
    ui_module.gui_app._mouse_events = []
    self.device = ui_module.Device()
    self.device._door_wake = NS(poll=lambda offroad: False)

  def run_for(self, seconds):
    for _ in range(int(seconds)):
      self.now += 1.0
      self.device.update()

  def test_a_drive_and_the_time_after_it(self):
    self.run_for(120)
    self.assertEqual(self.notes, [True])
    self.state.started = self.state.ignition = False
    self.run_for(25)
    self.assertEqual(self.notes, [True])
    self.run_for(10)
    self.assertEqual(self.notes, [True, False])
    self.run_for(1800)
    self.assertEqual(self.notes, [True, False])
    self.state.ignition = self.state.started = True
    self.run_for(2)
    self.assertEqual(self.notes, [True, False, True])


class TestWindow(unittest.TestCase):
  def test_the_hud_window_leaves_the_comma_screen_alone(self):
    order = []

    class Keep:
      def __enter__(self):
        order.append("keep")

      def __exit__(self, *error):
        order.append("put back")

    renderer = renderer_mod.ClusterUiRenderer.__new__(renderer_mod.ClusterUiRenderer)
    renderer._window_open, renderer.profile_enabled, renderer.target_fps = False, False, 0
    renderer.width, renderer.height, renderer.title = 1920, 480, "HUD"
    with mock.patch.object(renderer_mod.comma_screen, "keep_panel", Keep), \
         mock.patch.object(renderer_mod.cluster_fastray, "install"), \
         mock.patch.object(rl, "init_window", lambda *a: order.append("open"), create=True), \
         mock.patch.object(rl, "is_window_ready", lambda: False, create=True), \
         mock.patch.object(rl, "close_window", lambda: order.append("close"), create=True):
      with self.assertRaises(RuntimeError):
        renderer.open()
      renderer._window_open, renderer._close_resources = True, lambda: None
      renderer.close()
    self.assertEqual(order, ["keep", "open", "put back", "keep", "close", "put back"])


if __name__ == "__main__":
  unittest.main()
