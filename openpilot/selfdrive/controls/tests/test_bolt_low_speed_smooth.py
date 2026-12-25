"""BoltLowSpeedSmooth (carrot web, default on, 2026-12-26, Bolt No-ACC without NNFF): below 31 km/h (none from 40), while
the request and the wheel are near straight ahead, 40% comes off the P/I error. Off must be the current computation
exactly; on, it must change nothing in a turn, with the wheel far out (the end of a turn), from 40 km/h, on another car, with NNFF or with the linear torque (ChevroletSteerFF 3); it may
only shrink the correction, never raise it or turn it round; read like TurnExitDamp (stored true only, a failed read
keeps the last state, 1 s fade)."""
import json
import math
import re
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.controls.lib import latcontrol_torque as lt
from openpilot.selfdrive.controls.tests.test_traverse_error_blend import make
from openpilot.selfdrive.controls.tests.test_traverse_low_speed_smooth import Stand

ROOT = Path(__file__).resolve().parents[3]
BOLT = "CHEVROLET_BOLT_CC"


def build(on=False, name=BOLT, nnff=False, steer_ff=0):
  lc, CP, CI = make(name, nnff, steer_ff)
  lc.params = Stand(lc.params, {lt.BOLT_LOW_SPEED_PARAM: on, lt.TURN_EXIT_DAMP_PARAM: False})
  on = on is True and lc.bolt_low_car
  lc.bolt_low_on = on
  lc.bolt_low_frames = lt.CURVE_SMOOTH_FADE_FRAMES if on else 0
  lc.bolt_low_share = 1.0 if on else 0.0
  lc.turn_exit_on, lc.turn_exit_frames, lc.turn_exit_share = False, 0, 0.0
  return lc, CP


def run(lc, CP, v_kph, path, values=None, active=True):
  """Per update: (torque, pid_log.error, p, i, f, switch fade). path: (wheel deg, requested wheel deg), left positive."""
  from openpilot.cereal import car, log
  from opendbc.car.vehicle_model import VehicleModel
  VM = VehicleModel(CP.as_reader())
  params = log.LiveParametersData.new_message()
  v = v_kph / 3.6
  out = []
  for k, (ang, want) in enumerate(path):
    if values is not None:
      lc.params.values[lt.BOLT_LOW_SPEED_PARAM] = values[k]
    curvature = -VM.calc_curvature(math.radians(want), v, 0.0)
    model = NS(orientation=NS(x=[0.0] * 33, y=[0.0] * 33), acceleration=NS(y=[curvature * v ** 2] * 33))
    CS = car.CarState.new_message(vEgo=v, steeringAngleDeg=ang)
    torque, _, pid_log = lc.update(active, CS, VM, params, False, curvature, NS(angularVelocity=[], orientationNED=[]),
                                   False, model_data=model)
    out.append((torque, pid_log.error, pid_log.p, pid_log.i, pid_log.f, lc.bolt_low_share))
  return out


def one(on, v_kph, ang, want, **kw):
  lc, CP = build(on, **kw)
  return run(lc, CP, v_kph, [(ang, want)])[0]


def wobble(n=300, amp=5.0, centre=-5.0, period=50):
  """The wheel swinging about a steady request near straight ahead, 2 Hz, as on 12/06."""
  return [(centre + amp * math.sin(2 * math.pi * k / period), -3.0) for k in range(n)]


def same(a, b):
  return [x[:5] for x in a] == [y[:5] for y in b]


def test_registered_on_by_default():
  keys = (ROOT / "common/params_keys.h").read_text(encoding="utf-8")
  assert re.search(r'\{"BoltLowSpeedSmooth", \{PERSISTENT, BOOL, "1"\}\}', keys)
  catalog = json.loads((ROOT / "selfdrive/carrot_settings.json").read_text(encoding="utf-8"))
  item = next(p for p in catalog["params"] if p["name"] == "BoltLowSpeedSmooth")
  assert (item["default"], item["min"], item["max"], item["control"], item["egroup"]) == (1, 0, 1, "toggle", "LAT_TQ")
  assert "gm" not in item["hidden_brands"]
  assert [w["when"] for w in item["inactive_when"]] == [{"vehicle": "car", "ne": BOLT}, {"ref": "nnff_steering"},
                                                        {"param": "ChevroletSteerFF", "eq": 3}]
  menu = json.dumps(catalog["menu"], ensure_ascii=False)
  assert '"TurnExitDamp", "BoltLowSpeedSmooth"' in menu   # listed next to the others
  assert lt.BOLT_LOW_SPEED_PARAM == "BoltLowSpeedSmooth" and lt.BOLT_LOW_SPEED_CARS == (BOLT,)


@pytest.mark.parametrize("v, setpoint, measurement, expect", [
  (0.0, 0.0, 0.0, 0.4), (5.0, 0.0, 0.0, 0.4), (5.0, 0.5, 1.0, 0.4), (5.0, -0.5, -1.0, 0.4), (5.0, 0.75, 0.0, 0.2),
  (5.0, -0.75, 0.0, 0.2), (5.0, 1.0, 0.0, 0.0), (5.0, -3.0, 0.0, 0.0), (5.0, 0.0, 1.5, 0.2), (5.0, 0.0, -1.5, 0.2),
  (5.0, 0.0, 2.0, 0.0), (5.0, 0.0, -9.0, 0.0), (8.5, 0.0, 0.0, 0.4), (9.75, 0.0, 0.0, 0.2), (9.75, 0.75, 1.5, 0.05),
  (11.0, 0.0, 0.0, 0.0), (30.0, 0.0, 0.0, 0.0), (float("nan"), 0.0, 0.0, 0.0), (5.0, float("nan"), 0.0, 0.0),
  (5.0, 0.0, float("nan"), 0.0), (5.0, float("inf"), 0.0, 0.0), (5.0, 0.0, float("-inf"), 0.0),
])
def test_the_cut(v, setpoint, measurement, expect):
  assert lt.bolt_low_speed_cut(v, setpoint, measurement) == pytest.approx(expect, abs=1e-12)


def test_the_cut_never_jumps():
  a = np.arange(-3, 3, 0.001)
  for v in (0.0, 5.0, 9.0, 10.9, 11.1):
    for c in (np.array([lt.bolt_low_speed_cut(v, x, 0.3) for x in a]), np.array([lt.bolt_low_speed_cut(v, 0.3, x) for x in a])):
      assert c.min() >= 0.0 and c.max() <= lt.BOLT_LOW_SPEED_CUT and np.abs(np.diff(c)).max() < 0.001


@pytest.mark.parametrize("v_kph", [10, 19, 25, 30, 35, 45, 70])
def test_off_is_the_current_computation_exactly(monkeypatch, v_kph):
  off = run(*build(False), v_kph, wobble())
  monkeypatch.setattr(lt, "BOLT_LOW_SPEED_CUT", 0.0)
  lc, CP = build(True)
  assert same(off, run(lc, CP, v_kph, wobble()))


@pytest.mark.parametrize("v_kph", [10, 15, 19, 25, 30])
@pytest.mark.parametrize("d", [-8.0, -4.0, -1.0, 1.0, 4.0, 8.0])
def test_near_straight_ahead_forty_percent_comes_off(v_kph, d):
  off, on = one(False, v_kph, d, 0.0), one(True, v_kph, d, 0.0)
  assert on[1] == pytest.approx(0.6 * off[1], rel=1e-5)
  assert on[4] == off[4]   # the feed-forward and its friction stay
  assert abs(off[1]) > 0.01


@pytest.mark.parametrize("v_kph", [10, 15, 19, 25, 30, 38])
@pytest.mark.parametrize("want", [-300.0, -90.0, -30.0, -15.0, 15.0, 30.0, 90.0, 300.0])
@pytest.mark.parametrize("d", [-6.0, 6.0])
def test_a_turn_is_untouched(v_kph, want, d):
  assert one(False, v_kph, want + d, want)[:5] == one(True, v_kph, want + d, want)[:5]


@pytest.mark.parametrize("v_kph", [10, 15, 19, 25, 30, 38])
@pytest.mark.parametrize("ang", [-300.0, -90.0, -40.0, -26.0, 26.0, 40.0, 90.0, 300.0])
def test_a_wheel_far_out_comes_back_with_all_of_it(v_kph, ang):
  """The end of a turn: straight ahead asked for, the wheel still far out."""
  for want in (-4.0, 0.0, 4.0):
    assert one(False, v_kph, ang, want)[:5] == one(True, v_kph, ang, want)[:5]


@pytest.mark.parametrize("v_kph", [10, 19, 30])
def test_further_off_never_gets_less_and_never_more_steeply_than_off(v_kph):
  """No spot where the fade makes the correction fall, or rise faster per degree than it does at its steepest without it."""
  angles = [float(a) for a in range(-30, 31)]
  for want in (-6.0, 0.0, 6.0):
    off, on = (np.diff([one(s, v_kph, a, want)[1] for a in angles]) for s in (False, True))
    assert (on * np.sign(off.sum()) >= -1e-6).all() and np.abs(on).max() <= np.abs(off).max() + 1e-6


@pytest.mark.parametrize("v_kph", [39.7, 40, 50, 90])
def test_nothing_from_forty(v_kph):
  assert same(run(*build(False), v_kph, wobble()), run(*build(True), v_kph, wobble()))


@pytest.mark.parametrize("v_kph", [8, 19, 30, 36])
def test_only_ever_smaller_and_never_below_a_turn(v_kph):
  turn = abs(one(False, v_kph, -94.0, -90.0)[1])   # what the same 4 deg gets in a right turn (a left one gets nothing)
  assert turn > 0.06
  for want in [float(w) for w in range(-14, 15, 2)]:
    for d in (-4.0, 4.0):
      off, on = one(False, v_kph, want + d, want)[1], one(True, v_kph, want + d, want)[1]
      assert math.copysign(1, off) == math.copysign(1, on) and abs(on) <= abs(off)
      assert abs(on) >= 0.75 * turn


def test_the_logged_size():
  """19 km/h, 4 deg off straight ahead: P asks for 0.24-0.27 (either side), about what StarPilot's command was while the
  wheel wobbled (0.27); 0.14-0.16 with the switch. In a right turn the same 4 deg gets 0.07 either way."""
  for d in (-4.0, 4.0):
    off, on, turn = one(False, 19, d, 0.0), one(True, 19, d, 0.0), one(True, 19, -90.0 + d, -90.0)
    assert 0.23 < abs(off[2]) < 0.28 and 0.13 < abs(on[2]) < 0.17 and 0.06 < abs(turn[2]) < 0.09


@pytest.mark.parametrize("name, nnff, steer_ff", [(BOLT, True, 0), (BOLT, False, 1), (BOLT, False, 2), (BOLT, False, 3),
                                                  ("CHEVROLET_BOLT_EUV", False, 0), ("CHEVROLET_BOLT_ACC_PEDAL", False, 0),
                                                  ("CHEVROLET_TRAVERSE", False, 0), ("CHEVROLET_TRAVERSE", True, 0)])
def test_other_cars_and_nnff_never_read_it(name, nnff, steer_ff):
  lc, CP = build(True, name, nnff, steer_ff)
  path = wobble(210)
  out = run(lc, CP, 19, path)
  assert not lc.bolt_low_car and lt.BOLT_LOW_SPEED_PARAM not in lc.params.reads
  assert same(out, run(*build(False, name, nnff, steer_ff), 19, path))


def test_it_shrinks_the_command_swing():
  off, on = (np.array([o[0] for o in run(*build(s), 19, wobble(600))])[200:] for s in (False, True))
  assert np.ptp(on) < 0.7 * np.ptp(off)


def test_inactive_steering_is_zero():
  assert all(o[0] == 0.0 for o in run(*build(True), 19, wobble(20), active=False))


@pytest.mark.parametrize("stored, on", [(True, True), (1, True), (False, False), (0, False), ("1", False), (2, False)])
def test_only_a_stored_true_is_on(stored, on):
  lc, CP = build(False)
  run(lc, CP, 19, wobble(220), values=[stored] * 220)
  assert lc.bolt_low_on is on and lc.bolt_low_share == (1.0 if on else 0.0)


@pytest.mark.parametrize("failure", [None, KeyError(lt.BOLT_LOW_SPEED_PARAM), OSError("read")])
@pytest.mark.parametrize("before", [True, False])
def test_a_failed_read_keeps_the_last_state(before, failure):
  lc, CP = build(before)
  run(lc, CP, 19, wobble(220), values=[failure] * 220)
  assert lc.bolt_low_on is before


def test_switching_fades_over_a_second():
  lc, CP = build(True)
  shares = [o[5] for o in run(lc, CP, 19, wobble(300), values=[False] * 300)]
  assert shares[98] == 1.0 and shares[-1] == 0.0
  assert max(abs(a - b) for a, b in zip(shares, shares[1:], strict=False)) == pytest.approx(0.01)
