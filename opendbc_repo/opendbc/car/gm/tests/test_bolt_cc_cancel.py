"""Bolt No-ACC with a comma pedal: the stock cruise is switched off with the frame the car's own cancel button sends.
Real GM CarState, CarController and panda C hooks on simulated wheel buttons; no USB, CAN device or vehicle I/O."""
import pytest

from opendbc.car import gen_empty_fingerprint, structs
from opendbc.car.gm import gmcan
from opendbc.car.gm.tests.test_display_speed import MemoryParams, controller_state, parser_state, runtime  # noqa: F401
from opendbc.car.gm.values import CAR, DBC, CanBus, CruiseButtons, GMFlags
from opendbc.safety.tests.test_gm_bolt_acc_pedal import PEDAL_CC, native, tx, use  # noqa: F401 (native is a fixture)

START_NS = 1_000_000_000
STEP_NS = 10_000_000     # one controller step
BUTTON_STEPS = 3         # wheel buttons come at 33 Hz


def own_buttons(counter, button=CruiseButtons.UNPRESS):
  """Wheel buttons byte for byte as a 2019 Bolt EV sends them."""
  checksum = 0xF0 + ((counter + 3) % 4) * 0x3F0 - ((button - 1) << 4)
  return bytes((0, 0, 0, 0, counter, (button << 4) | (checksum >> 8), checksum & 0xFF))


def pedal_cp(runtime, candidate=CAR.CHEVROLET_BOLT_CC):
  fingerprint = gen_empty_fingerprint()
  fingerprint[0][0x201] = 6
  return runtime.interface.CarInterface.get_params(candidate, fingerprint, [], False, False, False)


def read_buttons(runtime, frames, candidate=CAR.CHEVROLET_BOLT_CC):
  ci, _ = parser_state(runtime, candidate)
  for i, data in enumerate(frames):
    ci.update([(START_NS + i * 30_000_000, [(0x1E1, data, 0)])])
  return ci.CS


def drive(runtime, monkeypatch, steps=60, own_layout=True, idle=lambda step: True, frames=lambda step: True, cp=None, **out):
  """[(step, counter of the last real frame, bus, data)] of every wheel-button frame sent while the stock cruise is on."""
  monkeypatch.setattr(runtime.controller, "Params", MemoryParams)
  monkeypatch.setattr(runtime.controller, "feature_now_ns", lambda now: now)
  controller = runtime.controller.CarController(DBC[CAR.CHEVROLET_BOLT_CC], cp or pedal_cp(runtime))
  state = controller_state()
  state.cruise_button_ts, state.bolt_cc_button_layout = 0, own_layout
  for name, value in out.items():
    setattr(state.out, name, value)
  cc = structs.CarControl(enabled=True, longActive=True).as_reader()
  sent = []
  for step in range(steps):
    now = START_NS + step * STEP_NS
    if step % BUTTON_STEPS == 0 and frames(step):
      state.buttons_counter, state.cruise_button_ts = (state.buttons_counter + 1) % 4, now - 2_000_000
    state.bolt_cc_buttons_idle = own_layout and idle(step)
    _, sends = controller.update(cc, state, now)
    sent += [(step, state.buttons_counter, bus, bytes(data)) for addr, data, bus in sends if addr == 0x1E1]
  return sent


@pytest.mark.parametrize("counter,data", [(0, "00000000006c70"), (1, "000000000160a0"), (2, "00000000026490"), (3, "00000000036880")])
def test_cancel_is_the_cars_own_button(counter, data):
  assert gmcan.create_bolt_cc_cancel(CanBus.POWERTRAIN, counter) == (0x1E1, bytes.fromhex(data), 0)
  assert bytes.fromhex(data) == own_buttons(counter, CruiseButtons.CANCEL)


def test_the_layout_is_learned_from_the_cars_frames(runtime):
  cs = read_buttons(runtime, [own_buttons(i % 4) for i in range(5)])
  assert cs.bolt_cc_button_layout and cs.bolt_cc_buttons_idle and cs.buttons_counter == 0


@pytest.mark.parametrize("button", [CruiseButtons.RES_ACCEL, CruiseButtons.DECEL_SET, CruiseButtons.MAIN, CruiseButtons.CANCEL])
def test_a_pressed_button_keeps_the_layout_but_is_not_at_rest(runtime, button):
  cs = read_buttons(runtime, [own_buttons(0), own_buttons(1), own_buttons(2, button)])
  assert cs.bolt_cc_button_layout and not cs.bolt_cc_buttons_idle


def test_the_other_layout_and_broken_frames_are_not_taken_for_it(runtime):
  _, packer = parser_state(runtime, CAR.CHEVROLET_BOLT_CC)
  other = [bytes(gmcan.create_buttons(packer, 0, i % 4, CruiseButtons.UNPRESS)[1]) for i in range(4)]
  assert not read_buttons(runtime, other).bolt_cc_button_layout
  assert not read_buttons(runtime, [own_buttons(0), *other]).bolt_cc_button_layout
  broken = bytearray(own_buttons(1))
  broken[6] ^= 1
  cs = read_buttons(runtime, [bytes(broken)])
  assert not cs.bolt_cc_button_layout and not cs.bolt_cc_buttons_idle
  assert not read_buttons(runtime, [own_buttons(i % 4) for i in range(5)], CAR.CHEVROLET_BOLT_EUV).bolt_cc_button_layout


def test_the_pedal_car_cancels_once_per_real_frame(runtime, monkeypatch):
  assert pedal_cp(runtime).flags & GMFlags.PEDAL_LONG.value
  sent = drive(runtime, monkeypatch)
  assert sent[0][0] <= 6                                                    # within 60 ms
  followed = [step // BUTTON_STEPS for step, *_ in sent]                    # which real frame each one came after
  assert len(set(followed)) == len(followed)
  assert all(5 <= b[0] - a[0] <= 6 for a, b in zip(sent, sent[1:], strict=False))
  for _, counter, bus, data in sent:
    assert bus == CanBus.POWERTRAIN and data == own_buttons((counter + 1) % 4, CruiseButtons.CANCEL)


@pytest.mark.parametrize("held", ["brakePressed", "regenBraking"])
def test_no_cancel_while_the_driver_slows_the_car(runtime, monkeypatch, held):
  assert drive(runtime, monkeypatch, **{held: True}) == []


def test_it_waits_for_the_buttons_to_be_released(runtime, monkeypatch):
  sent = drive(runtime, monkeypatch, idle=lambda step: step >= 30)
  assert sent[0][0] == 30


def test_no_cancel_without_new_button_frames(runtime, monkeypatch):
  sent = drive(runtime, monkeypatch, frames=lambda step: step < 12)
  assert sent and sent[-1][0] < 12


def test_no_cancel_once_the_stock_cruise_is_off(runtime, monkeypatch):
  assert drive(runtime, monkeypatch, cruiseState=structs.CarState.CruiseState(enabled=False)) == []


def test_a_car_with_the_other_layout_cancels_as_before(runtime, monkeypatch):
  _, packer = parser_state(runtime, CAR.CHEVROLET_BOLT_CC)
  sent = drive(runtime, monkeypatch, own_layout=False)
  assert [step for step, *_ in sent] == list(range(5, 60, 5))
  assert all(data == bytes(gmcan.create_buttons(packer, 0, (counter + 1) % 4, CruiseButtons.CANCEL)[1]) for _, counter, _, data in sent)


@pytest.mark.parametrize("counter", range(4))
def test_the_panda_lets_it_through_only_while_the_stock_cruise_is_on(native, runtime, counter):
  addr, data, bus = gmcan.create_bolt_cc_cancel(CanBus.POWERTRAIN, counter)
  for param in {PEDAL_CC, pedal_cp(runtime).safetyConfigs[0].safetyParam}:
    lib = use(native, param)
    for cruise in (True, False):
      lib.set_cruise_engaged_prev(cruise)
      assert tx(lib, addr, data, bus) == cruise
