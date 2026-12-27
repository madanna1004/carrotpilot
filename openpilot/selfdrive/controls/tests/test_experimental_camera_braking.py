"""Experimental mode brakes for a speed camera about as hard as normal cruise (user request 2026-12-27): the blended
plan's look below the car's speed, and where the planner and the MPC apply it. Runs the statements of the production
code without the native MPC, as test_bolt_low_speed_brake_planner.py does."""
import ast
import math
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.carrot.deceleration_source import NO_SPEED_CAMERA_KPH, speed_camera_kph

LIB = Path(__file__).resolve().parents[1] / 'lib'
PLANNER = LIB / 'longitudinal_planner.py'
MPC = LIB / 'longitudinal_mpc_lib/long_mpc.py'
DT = .05


def constants(path, *names):
  tree = ast.parse(path.read_text(encoding='utf-8'))
  return {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body
          if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', None) in names}


def planner_methods():
  tree = ast.parse(PLANNER.read_text(encoding='utf-8'))
  cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'LongitudinalPlanner')
  return {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}


LIMITS = constants(PLANNER, 'BLENDED_CRUISE_DROP', 'CAMERA_CRUISE_DROP', 'CAMERA_CRUISE_DROP_RATE')
BASE, FULL, RATE = LIMITS['BLENDED_CRUISE_DROP'], LIMITS['CAMERA_CRUISE_DROP'], LIMITS['CAMERA_CRUISE_DROP_RATE']


class Planner:
  """The method alone, on a car doing v km/h with v_set km/h set and a carrotMan that publishes the given cap."""
  def __init__(self, v=107., v_set=105.):
    ns = {'np': np, 'math': math, 'CV': NS(KPH_TO_MS=1 / 3.6), **LIMITS,
          'NO_SPEED_CAMERA_KPH': NO_SPEED_CAMERA_KPH, 'speed_camera_kph': speed_camera_kph,
          'get_carrot_man': lambda sm: sm['carrotMan']}
    method = planner_methods()['update_blended_cruise_drop']
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(PLANNER), 'exec'), ns)
    self.method, self.v_set = ns['update_blended_cruise_drop'], v_set
    self.me = NS(mpc=NS(mode='blended'), e2e_1p0=False, v_desired_filter=NS(x=v / 3.6), vCluRatio=1., dt=DT,
                 blended_cruise_drop=BASE)

  def step(self, camera=86., source='cam', *, experimental=True, gas=False, reset=False, n=1, desired=None):
    man = None if camera is None else NS(speedCameraKph=camera, speedCameraSource=source, decelerationCandidates=[],
                                         desiredSpeed=camera if desired is None else desired)
    sm = {'selfdriveState': NS(experimentalMode=experimental), 'carState': NS(gasPressed=gas), 'carrotMan': man}
    return [self.method(self.me, sm, self.v_set, reset) for _ in range(n)][-1]


def test_a_camera_lets_the_plan_look_further_down_over_a_second():
  p = Planner()
  first = p.step()
  assert first == pytest.approx(BASE + RATE * DT)  # it starts from what it always was
  drops = [first] + [p.step() for _ in range(40)]
  assert np.all(np.diff(drops) >= 0) and max(np.diff(drops)) <= RATE * DT + 1e-9
  assert drops[-1] == FULL and drops.index(FULL) == pytest.approx((FULL - BASE) / RATE / DT, abs=2)
  assert p.step(source='section') == FULL


def test_it_never_looks_below_the_cameras_cap():
  p = Planner(v=70., v_set=90.)
  assert p.step(56., n=60) == pytest.approx(14 / 3.6)
  p.me.v_desired_filter.x = 60 / 3.6
  assert p.step(56.) == BASE  # nearly there: at once back to the usual plan, which settles on the cap
  p.me.v_desired_filter.x = 40 / 3.6
  assert p.step(56., n=5) == BASE


@pytest.mark.parametrize('kw', [
  {'camera': None}, {'camera': 250., 'source': ''}, {'camera': 105.}, {'camera': 120.},  # none, or not below the set speed
  {'camera': 250., 'source': '', 'desired': 40.},  # a curve, bump or road limit
  {'experimental': False}, {'gas': True}, {'reset': True}])
def test_everything_else_keeps_the_usual_plan(kw):
  p = Planner()
  p.step(n=60)
  assert p.me.blended_cruise_drop == FULL
  assert p.step(**kw) == BASE and p.step(**kw, n=40) == BASE


@pytest.mark.parametrize('mode,e2e_1p0', [('acc', False), ('lead', True), ('blended', True)])
def test_normal_cruise_and_autospeed_are_untouched(mode, e2e_1p0):
  p = Planner()
  p.me.mpc.mode, p.me.e2e_1p0 = mode, e2e_1p0
  assert p.step(n=60) == BASE


def test_a_broken_speed_is_not_followed():
  p = Planner(v=float('nan'))
  assert p.step(n=5) == BASE


def test_the_planner_passes_it_and_the_mpc_uses_it_in_the_blended_plan_only():
  update = planner_methods()['update']
  call = next(n for n in ast.walk(update) if isinstance(n, ast.Call) and ast.unparse(n.func) == 'self.mpc.update')
  passed = {k.arg: ast.unparse(k.value) for k in call.keywords}
  assert passed['blended_cruise_drop'] == 'self.update_blended_cruise_drop(sm, v_cruise_kph, reset_state)'
  tree = ast.parse(MPC.read_text(encoding='utf-8'))
  mpc = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'update'
             and any(a.arg == 'blended_cruise_drop' for a in n.args.args))
  assert mpc.args.args[-1].arg == 'blended_cruise_drop' and ast.literal_eval(mpc.args.defaults[-1]) == BASE
  used = [n for n in ast.walk(mpc) if isinstance(n, ast.Name) and n.id == 'blended_cruise_drop']
  target = next(n for n in ast.walk(mpc) if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == 'cruise_target')
  assert len(used) == 1 and any(n is used[0] for n in ast.walk(target))
  # as before by default: the set speed, at most 2 m/s below the car
  ns = {'np': np, 'T_IDXS': np.array([0., 1.]), 'x': np.zeros(2), 'v_ego': 30., 'blended_cruise_drop': BASE}
  for v_cruise, expected in ((20., 28.), (29., 29.), (35., 35.)):
    exec(compile(ast.Module(body=[target], type_ignores=[]), str(MPC), 'exec'), ns | (out := {'v_cruise': v_cruise}), out)
    assert out['cruise_target'][1] == expected
