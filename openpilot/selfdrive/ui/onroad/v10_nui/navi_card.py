"""The phone navigation's next maneuver, bottom right of the v10-nui tici screen: its arrow and distance, the app's own
words for it, the time left with the arrival time, the distance left and the maneuver after it when it follows closely.

Not in v10-nui: the card and the place the driver used before (StarPilot's large screen), see-through with a thin white
frame. Display only; the data is what carrotMan sends the external HUD (carrot/cluster/cluster_layout2.py
route_guidance_from_carrot_man).
"""
import time
from dataclasses import dataclass

import pyray as rl

from openpilot.common.time_helpers import system_time_valid
from openpilot.selfdrive.ui.onroad.v10_nui import draw as d
from openpilot.selfdrive.ui.onroad.v10_nui import state as s
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached

RIGHT, BOTTOM, HEIGHT = 40.0, 40.0, 316.0
MAX_WIDTH, WIDTH_STEP = 640.0, 40.0   # in steps, so a changing digit does not move the card
FROM_CENTER = 360.0                   # keep clear of the right turn signal, also with the side menu open
PAD, COLUMN_GAP = 26.0, 28.0
RADIUS, FRAME_PX = 30, 2
FRAME: s.RGBA = (255, 255, 255, 200)
WHITE: s.RGBA = (255, 255, 255, 255)
ICON_SIZE, ICON_Y = 132, 96.0         # *_Y: middle of the line from the card's top
DISTANCE_SIZE, DISTANCE_Y = 96, 58.0
TITLE_SIZE, TITLE_Y = 60, 135.0
TRIP_SIZE, TIME_Y, LEFT_Y = 56, 205.0, 268.0
MIN_SIZE = 44                         # a long line shrinks to this before it is cut
NEXT_SIZE, NEXT_ICON, NEXT_HEIGHT, NEXT_PAD, NEXT_GAP = 32, 40, 52.0, 14.0, 20.0
NEXT_MAX_GAP_M = 1000
NEXT_LABEL = "다음"

# TMAP's own turn icons, the external HUD's set for a dark background (white), one file per TMAP code
ICON_FOLDER, NEXT_ICON_FOLDER = "../carrot/cluster/assets/tbt/dark", "../carrot/cluster/assets/tbt_next/dark"
ICON_CODES = frozenset((6, 7, *range(11, 20), 43, 44, *range(51, 56), *range(73, 77), *range(101, 107), *range(111, 122), 123, 124,
                        *range(131, 143), *range(151, 155), 175, *range(185, 190), 200, 201, 248, 249))
# carrot_serv's coarse xTurnInfo of each code, the icon for a coarse turn sent without a code that agrees with it, and
# what to say when the app sends no words (cluster_layout2's TBT_COARSE, COARSE_ICONS, TURN_LABELS)
COARSE = {
  12: 1, 16: 1, 13: 2, 19: 2, 14: 7, 201: 8,
  **dict.fromkeys((7, 17, 44, 75, 76, 102, 105, 112, 115, 118), 3),
  **dict.fromkeys((6, 43, 73, 74, 101, 104, 111, 114, 117, 123, 124), 4),
  **dict.fromkeys(range(131, 143), 5), **dict.fromkeys((153, 154, 249), 6), **dict.fromkeys(range(51, 56), 0),
}
COARSE_ICONS = {0: 51, 1: 12, 2: 13, 3: 17, 4: 18, 5: 142, 6: 153, 7: 14, 8: 201}
COARSE_WORDS = {0: "직진", 1: "좌회전", 2: "우회전", 3: "왼쪽 방향", 4: "오른쪽 방향", 5: "회전교차로", 6: "톨게이트", 7: "유턴", 8: "도착"}


@dataclass(frozen=True)
class Guidance:
  distance_m: int
  icon: int                # TMAP code of the icon, -1 none
  text: str
  goal_distance_m: int = 0
  goal_time_s: int = 0
  next_icon: int = -1
  next_gap_m: int = 0      # from the coming maneuver to the one after it


def icon_code(turn_type: int, turn_info: int) -> int:
  if turn_type in ICON_CODES and (turn_info <= 0 or COARSE.get(turn_type) == turn_info):
    return turn_type
  return COARSE_ICONS.get(turn_info, -1)


def guidance_from(cm, phone) -> Guidance | None:
  """The next maneuver while carrotMan has a route, None without one. phone: a fresh carrotNavi.guidanceCurrent, whose
  distance stands in for a code carrot_serv makes no turn (and so no xDistToTurn) of, e.g. 18 "2시 방향 우회전"."""
  if not (bool(cm.externalNavigationActive) or int(cm.activeCarrot) >= 2):
    return None
  turn_info, turn_type, distance = int(cm.xTurnInfo), int(cm.nTBTTurnType), int(cm.xDistToTurn)
  if turn_info <= 0 and turn_type >= 0:
    distance = int(phone.distanceM) if phone is not None and phone.meta.present and int(phone.turnType) == turn_type else 0
  if distance <= 0:
    return None
  gap, next_type = int(cm.nTBTDistNext), int(cm.nTBTTurnTypeNext)
  return Guidance(distance, icon_code(turn_type, turn_info), " ".join(str(cm.szTBTMainText).split()) or COARSE_WORDS.get(turn_info, ""),
                  max(0, int(cm.nGoPosDist)), max(0, int(cm.nGoPosTime)),
                  next_type if next_type in ICON_CODES and 0 < gap <= NEXT_MAX_GAP_M else -1, gap)


def distance_text(meters: float, is_metric: bool) -> str:
  """In steps, so it can be read while it counts down: 10 m below 100 m, 25 m below 500 m, 50 m below 1 km."""
  if not is_metric:
    feet = meters * s.METER_TO_FOOT
    return f"{feet / 5280:.1f} mi" if feet >= 1000 else f"{max(50, int(round(feet / 50)) * 50)} ft"
  if meters < 975:
    step = 10 if meters < 100 else 25 if meters < 500 else 50
    return f"{max(10, int(round(meters / step)) * step)} m"
  km = meters / 1000
  return f"{km:.0f} km" if km >= 10 else f"{km:.1f} km"


def time_text(seconds: int, wall: float | None) -> str:
  """Minutes left, rounded down like the phone app, and the arrival time when the clock can be trusted."""
  if seconds <= 0:
    return ""
  text = f"{max(1, seconds // 60)}분"
  if wall is None:
    return text
  eta = time.localtime(wall + seconds)
  return f"{text}({eta.tm_hour:02d}:{eta.tm_min:02d})"


class NuiNaviCard:
  def __init__(self):
    self._font = gui_app.font(FontWeight.BOLD)
    self.reset()

  def reset(self) -> None:
    self.guidance: Guidance | None = None
    self.is_metric = True
    self._fitted: dict[tuple[str, int, float], tuple[str, int]] = {}

  def prewarm_steps(self) -> list:
    """Every icon the card can draw, so none is decoded in the middle of a drive."""
    return [lambda f=folder, c=code, px=size: d.texture(str(c), px, px, folder=f)
            for folder, size in ((ICON_FOLDER, ICON_SIZE), (NEXT_ICON_FOLDER, NEXT_ICON)) for code in sorted(ICON_CODES)]

  def update(self, sm, started_frame: int, is_metric: bool) -> None:
    def fresh(n):
      return sm.valid[n] and sm.alive[n] and 0 < sm.recv_frame[n] and sm.recv_frame[n] >= started_frame
    self.is_metric = is_metric
    navi = sm['carrotNavi'] if fresh('carrotNavi') else None
    self.guidance = guidance_from(sm['carrotMan'], navi.guidanceCurrent if navi is not None and navi.connected else None) \
      if fresh('carrotMan') else None

  def _width(self, text: str, size: int) -> float:
    return measure_text_cached(self._font, text, size).x

  def _fit(self, text: str, size: int, width: float) -> tuple[str, int]:
    """The text smaller, and below MIN_SIZE cut short, so that it is no wider than width."""
    key = (text, size, width)
    if key not in self._fitted:
      if len(self._fitted) >= 32:
        self._fitted.clear()
      full = self._width(text, size)
      if full > width:
        size = max(MIN_SIZE, int(size * width / full))
        if self._width(text, size) > width:
          while len(text) > 1 and self._width(text + "…", size) > width:
            text = text[:-1].rstrip()
          text += "…"
      self._fitted[key] = text, size
    return self._fitted[key]

  def draw(self, rect: rl.Rectangle, wall: float | None = None) -> None:
    """wall: the time of day for the arrival time (tests), the system's when None."""
    g = self.guidance
    if g is None:
      return
    if wall is None and system_time_valid():
      wall = time.time()  # noqa: TID251 -- an arrival time needs the wall clock
    text_left = PAD + (ICON_SIZE + COLUMN_GAP if g.icon >= 0 else 0.0)
    column_max = min(MAX_WIDTH, rect.width / 2 - RIGHT - FROM_CENTER) - text_left - PAD

    distance = distance_text(g.distance_m, self.is_metric)
    left = distance_text(g.goal_distance_m, self.is_metric) if g.goal_distance_m > 0 else ""
    lines = [(*self._fit(text, size, column_max), y) for text, size, y in
             ((distance, DISTANCE_SIZE, DISTANCE_Y), (g.text, TITLE_SIZE, TITLE_Y),
              (time_text(g.goal_time_s, wall), TRIP_SIZE, TIME_Y), (left, TRIP_SIZE, LEFT_Y)) if text]
    widths = [self._width("".join("0" if c.isdigit() else c for c in text), size) for text, size, _ in lines]
    column = max(widths)

    after = distance_text(g.next_gap_m, self.is_metric) if g.next_icon >= 0 else ""
    label_w = self._width(NEXT_LABEL, NEXT_SIZE) if after else 0.0
    next_w = label_w + NEXT_ICON + self._width(after, NEXT_SIZE) + 2 * NEXT_PAD + 16 if after else 0.0
    next_x = widths[-1] + NEXT_GAP if left else 0.0
    if after and next_x + next_w <= column_max:
      column = max(column, next_x + next_w)
    else:
      after = ""

    w = min(text_left + column_max + PAD, -(-(text_left + column + PAD) // WIDTH_STEP) * WIDTH_STEP)
    x, y = rect.x + rect.width - RIGHT - w, rect.y + rect.height - BOTTOM - HEIGHT
    d.draw_rounded_frame(x, y, w, HEIGHT, RADIUS, FRAME_PX, FRAME)
    if g.icon >= 0:
      self._draw_icon(ICON_FOLDER, g.icon, ICON_SIZE, x + PAD, y + ICON_Y)
    for text, size, middle in lines:
      self._text(text, size, x + text_left, y + middle)
    if after:
      nx, middle = x + text_left + next_x, y + LEFT_Y
      d.draw_rounded_frame(nx, middle - NEXT_HEIGHT / 2, next_w, NEXT_HEIGHT, NEXT_HEIGHT / 2, FRAME_PX, FRAME)
      self._text(NEXT_LABEL, NEXT_SIZE, nx + NEXT_PAD, middle)
      self._draw_icon(NEXT_ICON_FOLDER, g.next_icon, NEXT_ICON, nx + NEXT_PAD + label_w + 8, middle)
      self._text(after, NEXT_SIZE, nx + NEXT_PAD + label_w + NEXT_ICON + 16, middle)

  def _text(self, text: str, size: int, x: float, middle: float) -> None:
    d.draw_outlined_text(self._font, text, size, (x, middle - size, 0, 2 * size), WHITE, d.LEFT)

  @staticmethod
  def _draw_icon(folder: str, code: int, size: int, x: float, middle: float) -> None:
    tex = d.texture(str(code), size, size, folder=folder)
    d.draw_texture_rect(tex, x + 3, middle - size / 2 + 3, size, size, d.color(d.OUTLINE))
    d.draw_texture_rect(tex, x, middle - size / 2, size, size)
