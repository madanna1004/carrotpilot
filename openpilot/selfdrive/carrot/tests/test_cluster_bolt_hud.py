"""The HUD beside phone navigation as this car's owner chose it (2026-12-22 to 24): the square camera sign, a lost phone
link that keeps the driving view, blind spots beside the map and for at least two seconds, and a map that starts at a key
frame when the HUD wakes in the middle of the video. No window, no GPU."""
import sys
import types
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cluster"))
import cluster_navi_source as source_mod  # noqa: E402
import cluster_renderer as renderer_mod  # noqa: E402
import cluster_route_replay as replay  # noqa: E402
from cluster_models import NaviItemMeta, NaviSpeedInfo  # noqa: E402
from cluster_navi import camera_ring_level, speed_camera_ahead  # noqa: E402

Renderer = renderer_mod.ClusterUiRenderer


# --- the camera sign -------------------------------------------------------------------------------------------------

def speed(**kw):
  return NaviSpeedInfo(meta=NaviItemMeta(sequence=1, source_timestamp_ms=0, received_mono_s=0.0), current_kph=0.0, **kw)


@pytest.mark.parametrize("info, sign", [
  (None, None),
  (speed(), None),
  (speed(sdi_type=1, sdi_distance_m=300, sdi_speed_limit_kph=50), (50, 300, False)),
  (speed(sdi_type=1, sdi_distance_m=1200, sdi_speed_limit_kph=50), None),  # beyond 1 km
  # a speed bump (22) or a camera without a limit is skipped; the secondary camera then decides
  (speed(sdi_type=22, sdi_distance_m=80, sdi_speed_limit_kph=30, secondary_sdi_type=0, secondary_sdi_distance_m=400,
         secondary_sdi_speed_limit_kph=60), (60, 400, False)),
  (speed(sdi_type=17, sdi_distance_m=123), None),
  (speed(sdi_type=2, sdi_distance_m=3000, sdi_speed_limit_kph=100), (100, 3000, True)),
  # TMAP's section codes 86/87; inside a section the distance to its end is the block's (2026-12-27)
  (speed(sdi_type=86, sdi_distance_m=297, sdi_speed_limit_kph=60, sdi_block_distance_m=3226), (60, 297, True)),
  (speed(sdi_type=4, sdi_distance_m=0, sdi_speed_limit_kph=60, sdi_block_distance_m=3119), (60, 3119, True)),
  (speed(sdi_type=87, sdi_distance_m=289, sdi_speed_limit_kph=60, sdi_block_distance_m=289), (60, 289, True)),
  (speed(sdi_type=1, sdi_distance_m=0, sdi_speed_limit_kph=60, sdi_block_distance_m=300), None),
  (speed(sdi_type=1, sdi_distance_m=200, sdi_speed_limit_kph=50, section_active=True, section_speed_limit_kph=80,
         section_remaining_distance_m=4200.0), (80, 4200, True)),
])
def test_which_camera_the_sign_shows(info, sign):
  assert speed_camera_ahead(info) == sign


def test_the_ring_warns_from_85_percent():
  assert [camera_ring_level(v, 50) for v in (40, 43, 51)] == ["normal", "warn", "over"]


def drawn_sign(monkeypatch, speed_text, connected=True, held=None, **camera):
  renderer = object.__new__(Renderer)
  texts, squares = [], []
  renderer._measure_text = lambda text, size, *a: (len(text) * size * 0.5, size)
  renderer._draw_text = lambda text, x, y, size, color, **kw: texts.append((text, x, y))
  renderer._current_theme = lambda: NS(text=(255, 255, 255))
  monkeypatch.setattr(renderer_mod, "rl_color", lambda color: color)
  monkeypatch.setattr(renderer_mod.rl, "draw_rectangle_rounded", lambda rect, *a: squares.append(rect))
  monkeypatch.setattr(renderer_mod.rl, "draw_rectangle_rec", lambda *a: None)
  state = NS(speed_kph=float(speed_text), navi_dashboard=NS(connected=connected), navi_live=NS(speed=speed(**camera)))
  if held is not None:   # carrotMan's sign: type, distance, limit
    state.safety_sign_type, state.safety_sign_distance_m, state.safety_sign_limit_kph = held
  renderer._draw_yeppeuni_camera_sign(state, speed_text, 100.0, 136.0, 118.0)
  return texts, squares


def test_the_sign_stands_one_centimetre_right_of_the_speed(monkeypatch):
  camera = {"sdi_type": 1, "sdi_distance_m": 640, "sdi_speed_limit_kph": 60}
  lefts = {}
  for text in ("7", "48", "104"):
    texts, squares = drawn_sign(monkeypatch, text, **camera)
    assert [t[0] for t in texts] == ["60", "640m"]
    lefts[text] = squares[1].x
  two_digits = 100.0 + 2 * 118.0 * 0.5
  assert lefts["48"] - two_digits == pytest.approx(renderer_mod.YEPPEUNI_CAMERA_GAP_PX)
  assert lefts["7"] == lefts["48"]  # it does not jump while the car slows down
  assert lefts["104"] - lefts["48"] == pytest.approx(118.0 * 0.5)


def test_a_section_held_in_a_tunnel_keeps_its_sign(monkeypatch):
  end_camera = {"sdi_type": 1, "sdi_distance_m": 640, "sdi_speed_limit_kph": 60}
  for camera in ({}, end_camera):   # the phone reports nothing, or the end as a plain camera
    texts, _ = drawn_sign(monkeypatch, "48", held=(4, 650, 70), **camera)
    assert [t[0] for t in texts] == ["70", "650m"]
  running = {"sdi_type": 4, "sdi_distance_m": 0, "sdi_speed_limit_kph": 60, "sdi_block_distance_m": 640}
  assert [t[0] for t in drawn_sign(monkeypatch, "48", held=(4, 650, 70), **running)[0]] == ["60", "640m"], "the phone's own first"
  assert [t[0] for t in drawn_sign(monkeypatch, "48", held=(9, 650, None), **end_camera)[0]] == ["60", "640m"]
  assert drawn_sign(monkeypatch, "48", held=(9, 650, None)) == drawn_sign(monkeypatch, "48", held=(4, 0, 70)) == ([], [])


def test_no_sign_without_the_phone_or_a_camera(monkeypatch):
  assert drawn_sign(monkeypatch, "48", connected=False, sdi_type=1, sdi_distance_m=640, sdi_speed_limit_kph=60) == ([], [])
  assert drawn_sign(monkeypatch, "48") == ([], [])


# --- the driving view and the phone link -----------------------------------------------------------------------------

def view(onroad=True, connected=False, dashboard=True):
  return NS(onroad=onroad, external_nav_active=False, navi_live=None, gear_text="D",
            navi_dashboard=NS(connected=connected) if dashboard else None)


def wanted(*states):
  me = NS(screen_mode=0, _navi_live_panel_visible=Renderer._navi_live_panel_visible)
  return [Renderer._navi_split_wanted(me, state) for state in states]


def test_the_plain_dashboard_stays_without_navigation():
  assert wanted(view(), view(dashboard=False)) == [False, False]


def test_a_lost_link_keeps_the_driving_view_until_the_drive_ends():
  assert wanted(view(connected=True), view(), view(dashboard=False), view(onroad=False), view()) == [True, True, True, False, False]


def test_parked_navigation_does_not_stick():
  assert wanted(view(onroad=False, connected=True), view(onroad=False), view()) == [True, False, False]


def test_a_lost_link_shows_the_panel_and_park_still_shows_the_trip():
  me = NS(screen_mode=0, _navi_live_panel_visible=Renderer._navi_live_panel_visible, _navi_this_drive=True)
  driving, parked = view(), view()
  parked.gear_text = "P"
  assert Renderer._effective_screen_mode(me, driving) == renderer_mod.CLUSTER_SCREEN_MODE_DEFAULT
  assert Renderer._effective_screen_mode(me, parked) == renderer_mod.CLUSTER_SCREEN_MODE_TRIP_REPORT


# --- blind spots -----------------------------------------------------------------------------------------------------

def edges(monkeypatch, left, right, *place):
  rects = []
  monkeypatch.setattr(renderer_mod.rl, "draw_rectangle", lambda x, y, w, h, color: rects.append((x, w)))
  me = NS(_current_theme=lambda: NS(is_dark=True), _ambient_bsm_updated_at=None, _ambient_bsm_left_opacity=1.0 if left else 0.0,
          _ambient_bsm_right_opacity=1.0 if right else 0.0)
  me._draw_ambient_bsm_edge = types.MethodType(Renderer._draw_ambient_bsm_edge, me)
  Renderer._draw_ambient_bsm_edges(me, NS(left_blindspot=left, right_blindspot=right), *place)
  return rects


def test_blind_spot_edges_stay_on_the_driving_side(monkeypatch):
  width = renderer_mod.CAMERA_BACKGROUND_W
  for x0 in (0.0, renderer_mod.NAVI_LIVE_PANEL_W):
    place = (x0, width, renderer_mod.SPLIT_BSM_W)
    left, right = edges(monkeypatch, True, False, *place), edges(monkeypatch, False, True, *place)
    assert min(x for x, _ in left) == x0
    assert max(x + w for x, w in left) < x0 + width * 0.2
    assert min(x for x, _ in right) > x0 + width * 0.8
    assert max(x + w for x, w in right) <= x0 + width + 3
    assert len(left) < 60  # fewer rectangles than on the plain dashboard
  assert edges(monkeypatch, False, False, *place) == []


def test_plain_dashboard_edges_are_unchanged(monkeypatch):
  left, right = edges(monkeypatch, True, False), edges(monkeypatch, False, True)
  assert (min(x for x, _ in left), len(left)) == (0, 70)
  assert max(x + w for x, w in right) == renderer_mod.DESIGN_WIDTH


EDGE_NEAR = {"center": 0.0, "width": 3.4, "left_road_edge_offset": -0.6, "right_road_edge_offset": 0.6}
EDGE_FAR = {"center": 0.0, "width": 3.4, "left_road_edge_offset": -2.5, "right_road_edge_offset": 2.5}


def beside(lanes, left=False, right=False, state=None):
  found = replay.RouteLogParser()._detected_vehicles_from_current_state(state or NS(), 100.0, lanes, None, "off", left, right)
  return [v.label for v in found]


def test_the_side_sensor_wins_over_the_road_edge():
  for lanes in (EDGE_NEAR, EDGE_FAR):
    assert beside(lanes, left=True) == ["LR"]
    assert beside(lanes, right=True) == ["RR"]
    assert beside(lanes, left=True, right=True) == ["LR", "RR"]
    assert beside(lanes) == []


def test_a_measured_car_beyond_the_road_edge_is_still_left_out():
  rear = NS(leftRearLongDist=6.0, leftRearLatDist=3.4)
  assert beside(EDGE_NEAR, left=True, state=rear) == []
  assert beside(EDGE_FAR, left=True, state=rear) == ["LR"]


@pytest.mark.parametrize("signals, first, last", [
  (((1.0, 1.6),), 1.0, 2.9),              # too short to notice: two seconds
  (((1.0, 5.0),), 1.0, 4.9),              # a long one ends with the signal
  (((1.0, 1.3), (1.6, 1.9), (3.0, 3.2)), 1.0, 4.9),
])
def test_how_long_the_car_beside_is_shown(signals, first, last):
  hold = replay.ShortSignalHold()
  shown = [i / 10 for i in range(80) if hold.update(any(a <= i / 10 < b for a, b in signals), i / 10)]
  assert (shown[0], shown[-1], len(shown)) == (first, last, round((last - first) * 10) + 1)


def test_no_signal_shows_no_car():
  hold = replay.ShortSignalHold()
  assert not hold.update(False, 0.5)
  assert hold.update(True, 100.0)
  assert not hold.update(False, 40.0)  # a replay that jumps back


# --- the map when the HUD wakes in the middle of the video -----------------------------------------------------------

KEY, DELTA, CONFIG = b"\0\0\0\1\x65key", b"\0\0\0\1\x41delta", b"\0\0\0\1\x67sps\0\0\1\x68pps"


class Map:
  """carrotNaviMedia messages into the HUD's map source, with the decoder's requests recorded."""
  def __init__(self, monkeypatch):
    self.asked, self.sequence, self.messages = [], 0, []
    monkeypatch.setattr(source_mod, "request_media_bootstrap", lambda: self.asked.append(True))
    bus = NS(sub_sock=lambda *a, **kw: object(), drain_sock=lambda socket: [self.messages.pop(0) for _ in list(self.messages)])
    self.source = source_mod.NaviIpcMediaSource(bus)
    self.decoded = []
    self.source._h264_worker = NS(submit=lambda r: self.decoded.append((r.sequence, r.keyframe, r.config_payload)),
                                  poll=lambda: (), discard=lambda key: None, reset=lambda: None, close=lambda: None)

  def send(self, message_type, payload=b"", kind="render", name="map_main", flags=0, sequence=None):
    self.sequence += 1
    self.messages.append(NS(carrotNaviMedia=NS(
      schemaVersion=1, sessionId="s", kind=kind, name=name, sequence=self.sequence if sequence is None else sequence,
      present=message_type != 4, reason="", messageType=message_type, payload=payload, formatOrReason=3 if kind == "render" else 1,
      flags=flags, width=960, height=540)))

  def frames(self):
    self.source.update(NS(session_id="s"))
    done, self.decoded = self.decoded, []
    return done


def test_the_hud_asks_for_what_it_missed(monkeypatch):
  assert Map(monkeypatch).asked == [True]


def test_joined_in_the_middle_waits_for_a_key_frame_with_its_configuration(monkeypatch):
  m = Map(monkeypatch)
  m.send(3, DELTA)
  m.send(3, DELTA)
  assert m.frames() == []
  m.send(2, CONFIG, kind="web_render")                  # published again on request
  m.send(3, KEY, kind="web_render", flags=1)            # the old key frame: the frames since then are gone
  m.send(3, DELTA)
  assert m.frames() == []
  m.send(3, KEY, flags=1)
  m.send(3, DELTA)
  assert m.frames() == [(6, True, CONFIG), (7, False, CONFIG)]


def test_a_key_frame_before_its_configuration_does_not_start_the_map(monkeypatch):
  m = Map(monkeypatch)
  m.send(3, KEY, flags=1)
  m.frames()
  m.send(2, CONFIG, kind="web_render")
  m.send(3, DELTA)
  assert m.frames() == []
  m.send(3, KEY)                                        # without the flag: known by its content
  assert m.frames() == [(4, True, CONFIG)]


def test_a_running_map_is_left_alone_when_carrot_web_joins(monkeypatch):
  m = Map(monkeypatch)
  m.send(2, CONFIG)
  m.send(3, KEY, flags=1)
  m.frames()
  m.send(2, CONFIG, kind="web_render", sequence=1)
  m.send(3, KEY, kind="web_render", flags=1, sequence=2)
  m.send(3, DELTA)
  assert m.frames() == [(5, False, CONFIG)]


def test_a_cleared_map_starts_again_at_a_key_frame(monkeypatch):
  m = Map(monkeypatch)
  m.send(2, CONFIG)
  m.send(3, KEY, flags=1)
  m.send(4)
  m.frames()
  m.send(3, DELTA)
  assert m.frames() == []
  m.send(3, KEY, flags=1)
  assert [frame[1] for frame in m.frames()] == [True]


def test_a_missed_picture_is_filled_in_and_a_newer_one_kept(monkeypatch):
  m = Map(monkeypatch)
  m.send(1, b"old", kind="web_image", name="tbt_next", sequence=3)
  m.frames()
  media = lambda: {f.key: f.data for f in m.source._projected_media()}
  assert media() == {"image:tbt_next": b"old"}
  m.send(1, b"new", kind="image", name="tbt_next", sequence=4)
  m.send(1, b"old", kind="web_image", name="tbt_next", sequence=3)
  m.frames()
  assert media() == {"image:tbt_next": b"new"}
