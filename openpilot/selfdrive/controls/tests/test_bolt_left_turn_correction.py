"""BoltLeftTurnCorrection (carrot web, default on, 2026-12-26, Bolt No-ACC without NNFF): comma's NN for the Bolt stops
rising to the left past about -3.7 m/s^2 of input, so with the wheel more than 40-48 deg to the left the P/I correction
was 0. On, a left turn must be corrected like a right one. Off must be the current computation exactly; on, it must
change nothing going straight, in a right turn, where the NN still answers, on another car, with NNFF or with the linear
torque (ChevroletSteerFF 3); it may only add to the correction, never take from it or turn it round; read like
BoltLowSpeedSmooth (stored true only, a failed read keeps the last state, 1 s fade)."""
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
SPEEDS = [10, 19, 30, 40]


def build(on=False, name=BOLT, nnff=False, steer_ff=0, low=False, lite=False):
  lc, CP, CI = make(name, nnff, steer_ff)
  if lite:
    from openpilot.common.prefix import OpenpilotPrefix
    CI.use_nnff_lite = True
    with OpenpilotPrefix():
      lc = lt.LatControlTorque(CP.as_reader(), CI)
  lc.params = Stand(lc.params, {lt.BOLT_LEFT_TURN_PARAM: on, lt.BOLT_LOW_SPEED_PARAM: low, lt.TURN_EXIT_DAMP_PARAM: False})
  for prefix, state in (("bolt_left", on is True and lc.bolt_left_car), ("bolt_low", low and lc.bolt_low_car), ("turn_exit", False)):
    setattr(lc, prefix + "_on", state)
    setattr(lc, prefix + "_frames", lt.CURVE_SMOOTH_FADE_FRAMES if state else 0)
    setattr(lc, prefix + "_share", 1.0 if state else 0.0)
  return lc, CP


def run(lc, CP, v_kph, path, values=None, active=True, roll=0.0):
  """Per update: (torque, pid_log.error, p, i, f, switch fade). path: (wheel deg, requested wheel deg), left positive."""
  from openpilot.cereal import car, log
  from opendbc.car.vehicle_model import VehicleModel
  VM = VehicleModel(CP.as_reader())
  params = log.LiveParametersData.new_message()
  params.roll = roll
  v = v_kph / 3.6
  out = []
  for k, (ang, want) in enumerate(path):
    if values is not None:
      lc.params.values[lt.BOLT_LEFT_TURN_PARAM] = values[k]
    curvature = -VM.calc_curvature(math.radians(want), v, roll)
    model = NS(orientation=NS(x=[0.0] * 33, y=[0.0] * 33), acceleration=NS(y=[curvature * v ** 2] * 33))
    CS = car.CarState.new_message(vEgo=v, steeringAngleDeg=ang)
    torque, _, pid_log = lc.update(active, CS, VM, params, False, curvature, NS(angularVelocity=[], orientationNED=[]),
                                   False, model_data=model)
    out.append((torque, pid_log.error, pid_log.p, pid_log.i, pid_log.f, lc.bolt_left_share))
  return out


def one(on, v_kph, ang, want, roll=0.0, **kw):
  lc, CP = build(on, **kw)
  return run(lc, CP, v_kph, [(ang, want)], roll=roll)[0]


def turn(n=300, centre=90.0, amp=6.0):
  """The wheel moving about a steady left turn."""
  return [(centre + amp * math.sin(2 * math.pi * k / 100), centre) for k in range(n)]


def same(a, b):
  return [x[:5] for x in a] == [y[:5] for y in b]


def test_registered_on_by_default():
  keys = (ROOT / "common/params_keys.h").read_text(encoding="utf-8")
  assert re.search(r'\{"BoltLeftTurnCorrection", \{PERSISTENT, BOOL, "1"\}\}', keys)
  catalog = json.loads((ROOT / "selfdrive/carrot_settings.json").read_text(encoding="utf-8"))
  item = next(p for p in catalog["params"] if p["name"] == "BoltLeftTurnCorrection")
  assert (item["default"], item["min"], item["max"], item["control"], item["egroup"]) == (1, 0, 1, "toggle", "LAT_TQ")
  assert "gm" not in item["hidden_brands"]
  assert [w["when"] for w in item["inactive_when"]] == [{"vehicle": "car", "ne": BOLT}, {"ref": "nnff_steering"},
                                                        {"param": "ChevroletSteerFF", "eq": 3}]
  menu = json.dumps(catalog["menu"], ensure_ascii=False)
  assert '"BoltLowSpeedSmooth", "BoltLeftTurnCorrection"' in menu   # listed next to the others
  assert lt.BOLT_LEFT_TURN_PARAM == "BoltLeftTurnCorrection" and lt.BOLT_LEFT_TURN_CARS == (BOLT,)


@pytest.mark.parametrize("accel, torque, expect", [
  (0.0, 0.07, 0.07), (5.0, 1.39, 1.39), (-3.0, -0.98, -0.98), (-3.5, -1.12, -1.12),   # the NN answers: its own torque
  (-5.0, -1.16, -1.40), (-10.0, -1.16, -2.45), (float("nan"), -1.0, -1.0),
])
def test_the_torque_goes_on_past_the_limit(accel, torque, expect):
  assert lt.bolt_left_turn_torque(accel, torque, -0.98) == pytest.approx(expect, abs=1e-9)


def nn(lc, accel, v, roll_accel=0.0):
  from opendbc.car.interfaces import LatControlInputs
  return lc.torque_from_lateral_accel(LatControlInputs(accel, roll_accel, v, 0.0), lc.torque_params, 0.0, 0.0,
                                      friction_compensation=False, gravity_adjusted=False)


@pytest.mark.parametrize("v", [1.0, 5.0, 8.0, 15.0, 30.0])
@pytest.mark.parametrize("roll_accel", [-1.0, -0.5, 0.0, 0.5, 1.0])
def test_the_nn_stops_to_the_left_only_and_the_slope_is_its_own_to_the_right(v, roll_accel):
  lc, _ = build(True)
  assert abs(nn(lc, -12.0, v, roll_accel) - nn(lc, -5.0, v, roll_accel)) < 0.02
  assert (nn(lc, 12.0, v, roll_accel) - nn(lc, 5.0, v, roll_accel)) / 7.0 == pytest.approx(lt.BOLT_LEFT_TURN_SLOPE, abs=0.008)
  accel = np.arange(-14.0, -2.0, 0.02)
  limit = nn(lc, lt.BOLT_LEFT_TURN_LIMIT, v, roll_accel)
  raw = np.array([nn(lc, float(a), v, roll_accel) for a in accel])
  torque = np.array([lt.bolt_left_turn_torque(float(a), float(r), limit) for a, r in zip(accel, raw, strict=True)])
  assert (np.diff(torque) >= -1e-9).all() and np.diff(torque).max() < 0.3 * 0.02 + 1e-6   # rises all the way, no jump
  assert (torque <= raw + 1e-12).all() and (np.diff(torque - raw) >= -1e-6).all()         # only ever adds


@pytest.mark.parametrize("v_kph", SPEEDS)
@pytest.mark.parametrize("want", [60.0, 90.0, 180.0, 300.0])
@pytest.mark.parametrize("d", [-6.0, -4.0, 4.0, 6.0])
def test_a_left_turn_is_corrected_like_a_right_one(v_kph, want, d):
  off, on, right = one(False, v_kph, want + d, want), one(True, v_kph, want + d, want), one(True, v_kph, -want - d, -want)
  assert abs(off[1]) < 0.003             # what was wrong: nothing at all
  assert on[1] == pytest.approx(-right[1], rel=0.06) and abs(on[1]) > 0.05
  assert on[4] == off[4]                 # the feed-forward and its friction stay


@pytest.mark.parametrize("v_kph", SPEEDS)
@pytest.mark.parametrize("roll", [-0.06, 0.06])
def test_it_holds_on_a_tilted_road(v_kph, roll):
  for d in (-5.0, 5.0):
    off, on, right = (one(s, v_kph, w + e, w, roll=roll) for s, w, e in ((False, 90.0, d), (True, 90.0, d), (True, -90.0, -d)))
    assert abs(off[1]) < 0.003 and on[1] == pytest.approx(-right[1], rel=0.08)


@pytest.mark.parametrize("v_kph", [10, 19, 30, 40, 60, 90])
def test_off_is_the_current_computation_exactly(monkeypatch, v_kph):
  off = run(*build(False), v_kph, turn())
  monkeypatch.setattr(lt, "bolt_left_turn_torque", lambda accel, torque, limit: torque)
  assert same(off, run(*build(True), v_kph, turn()))


@pytest.mark.parametrize("v_kph", [8, 19, 30, 40])
@pytest.mark.parametrize("want", [-300.0, -90.0, -45.0, -10.0, 0.0, 10.0, 20.0])
@pytest.mark.parametrize("d", [-4.0, 4.0])
def test_straight_and_right_and_where_the_nn_answers_are_untouched(v_kph, want, d):
  assert one(False, v_kph, want + d, want)[:5] == one(True, v_kph, want + d, want)[:5]


@pytest.mark.parametrize("v_kph", [10, 19, 30, 45, 70])
def test_only_ever_more_and_never_the_other_way(v_kph):
  for want in (-60.0, 0.0, 25.0, 45.0, 60.0, 120.0):
    for ang in (-60.0, 0.0, 20.0, 38.0, 44.0, 50.0, 75.0, 150.0):
      off, on = one(False, v_kph, ang, want)[1], one(True, v_kph, ang, want)[1]
      assert abs(on) >= abs(off) - 1e-6 and (abs(off) < 0.003 or math.copysign(1, off) == math.copysign(1, on))
      if ang != want:   # left positive: the wheel right of the request is turned left (negative error here)
        assert on * (ang - want) > 0 or abs(on) < 0.02


@pytest.mark.parametrize("v_kph", SPEEDS)
def test_no_jump_while_the_wheel_turns_in(v_kph):
  angles = [k * 0.5 for k in range(400)]
  left = np.diff([one(True, v_kph, a - 8.0, a)[1] for a in angles])
  right = np.diff([one(True, v_kph, 8.0 - a, -a)[1] for a in angles])
  assert np.abs(left).max() <= 1.1 * np.abs(right).max()


def test_the_lite_friction_stays_in():
  """NNFFLite puts its own friction in both torques; the change takes the NN alone and leaves that friction as it is."""
  assert build(True, lite=True)[0].use_nnff_lite
  off, on = one(False, 19, 86.0, 90.0, lite=True), one(True, 19, 86.0, 90.0, lite=True)
  plain = one(True, 19, 86.0, 90.0)[1] - one(False, 19, 86.0, 90.0)[1]
  assert on[1] - off[1] == pytest.approx(plain, abs=1e-6) and on[4] == off[4]


@pytest.mark.parametrize("name, nnff, steer_ff", [(BOLT, True, 0), (BOLT, False, 1), (BOLT, False, 2), (BOLT, False, 3),
                                                  ("CHEVROLET_BOLT_EUV", False, 0), ("CHEVROLET_BOLT_ACC_PEDAL", False, 0),
                                                  ("CHEVROLET_TRAVERSE", False, 0), ("CHEVROLET_TRAVERSE", True, 0)])
def test_other_cars_and_nnff_never_read_it(name, nnff, steer_ff):
  lc, CP = build(True, name, nnff, steer_ff)
  out = run(lc, CP, 19, turn(210))
  assert not lc.bolt_left_car and lt.BOLT_LEFT_TURN_PARAM not in lc.params.reads
  assert same(out, run(*build(False, name, nnff, steer_ff), 19, turn(210)))


def test_with_the_low_speed_switch_as_well():
  """The two never meet: that one works near straight ahead, this one past 40 deg to the left."""
  for ang, want in ((-4.0, 0.0), (4.0, 0.0), (86.0, 90.0), (94.0, 90.0), (90.0, 0.0), (0.0, 90.0)):
    both, low, left, none = (one(a, 19, ang, want, low=b)[1] for a, b in ((True, True), (False, True), (True, False), (False, False)))
    assert both - none == pytest.approx((low - none) + (left - none), abs=1e-9) and (low == none or left == none)


def test_the_command_stays_within_its_limits_and_inactive_is_zero():
  lc, CP = build(True)
  assert all(abs(o[0]) <= 1.0 for o in run(lc, CP, 30, [(w, s) for w in (0.0, 90.0, 400.0) for s in (0.0, 90.0, 400.0)]))
  assert all(o[0] == 0.0 for o in run(*build(True), 19, turn(20), active=False))


@pytest.mark.parametrize("stored, on", [(True, True), (1, True), (False, False), (0, False), ("1", False), (2, False)])
def test_only_a_stored_true_is_on(stored, on):
  lc, CP = build(False)
  run(lc, CP, 19, turn(220), values=[stored] * 220)
  assert lc.bolt_left_on is on and lc.bolt_left_share == (1.0 if on else 0.0)


@pytest.mark.parametrize("failure", [None, KeyError(lt.BOLT_LEFT_TURN_PARAM), OSError("read")])
@pytest.mark.parametrize("before", [True, False])
def test_a_failed_read_keeps_the_last_state(before, failure):
  lc, CP = build(before)
  run(lc, CP, 19, turn(220), values=[failure] * 220)
  assert lc.bolt_left_on is before


def test_switching_fades_over_a_second():
  lc, CP = build(True)
  out = run(lc, CP, 19, [(86.0, 90.0)] * 300, values=[False] * 300)
  shares = [o[5] for o in out]
  assert shares[98] == 1.0 and shares[-1] == 0.0 and abs(out[0][1]) > 0.05 and abs(out[-1][1]) < 0.003
  assert max(abs(a - b) for a, b in zip(shares, shares[1:], strict=False)) == pytest.approx(0.01)
  assert max(abs(a[1] - b[1]) for a, b in zip(out, out[1:], strict=False)) < 0.002
