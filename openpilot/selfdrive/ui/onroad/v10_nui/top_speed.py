"""Top centre of the v10-nui tici screen: the current speed, the set speed right of it and the speed camera under both.

Not in v10-nui, whose speeds are at the bottom: the layout the driver used before (StarPilot's large screen). Display only.
"""
from openpilot.selfdrive.ui.onroad.v10_nui import draw as d
from openpilot.selfdrive.ui.onroad.v10_nui import state as s
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached

SPEED_SIZE, TIMER_SIZE, SPEED_Y = 190, 150, 124.0   # *_Y: middle of the line
UNIT_SIZE, UNIT_Y = 34, 222.0
LABEL_SIZE, LABEL_Y = 36, 91.0
SET_SIZE, SET_Y = 94, 150.0
DIVIDER_GAP, DIVIDER_W, DIVIDER_TOP, DIVIDER_H = 31.0, 8.0, 69.0, 121.0
DIVIDER: s.RGBA = (0xB4, 0xBC, 0xBF, 0xD0)
WHITE: s.RGBA = (255, 255, 255, 255)

SIGN_SIZE, SIGN_TOP, SIGN_CORNER = 182.0, 258.0, 30.0
SIGN_OUTLINE, SIGN_RING = 5.0, 17.0
SIGN_LIMIT_SIZE, SIGN_LIMIT_SIZE_3 = 101, 74
SIGN_TEXT_GAP = 22.0
SIGN_DISTANCE_SIZE, SIGN_DISTANCE_Y = 88, -12.0     # from the sign's middle
SIGN_LABEL_SIZE, SIGN_LABEL_Y = 40, 51.0
SIGN_LABELS = {False: "과속 카메라", True: "구간 단속"}
SIGN_BLACK: s.RGBA = (20, 20, 20, 255)
SIGN_SHADOW: s.RGBA = (0, 0, 0, 170)


class NuiTopSpeed:
  def __init__(self):
    self._font_bold = gui_app.font(FontWeight.BOLD)
    self._font_semi = gui_app.font(FontWeight.SEMI_BOLD)

  def _slot(self, text: str, size: int) -> float:
    """Width of the text with every digit a 0 and at least two of them, so a changing digit moves nothing."""
    return measure_text_cached(self._font_bold, "".join("0" if c.isdigit() else c for c in text).rjust(2, "0"), size).x

  def draw(self, rect, hud) -> None:
    cx = rect.x + rect.width / 2
    timer = hud.standstill_seconds > 0
    speed = s.format_minutes_seconds(hud.standstill_seconds) if timer else str(int(round(hud.speed)))
    speed_size = TIMER_SIZE if timer else SPEED_SIZE
    speed_color, unit_color = s.current_speed_colors(hud.status)
    speed_w = self._slot(speed, speed_size)
    set_speed = str(int(round(hud.set_speed))) if hud.is_cruise_set else "–"
    set_w = max(self._slot(set_speed if hud.is_cruise_set else "", SET_SIZE), measure_text_cached(self._font_semi, "SET", LABEL_SIZE).x)
    side = 2 * DIVIDER_GAP + DIVIDER_W + set_w if hud.is_cruise_available else 0.0

    x = cx - (speed_w + side) / 2
    self._text(self._font_bold, speed, speed_size, x, rect.y + SPEED_Y, speed_w, WHITE if timer else speed_color)
    if not timer:
      self._text(self._font_semi, "KM/H" if hud.is_metric else "MPH", UNIT_SIZE, x, rect.y + UNIT_Y, speed_w, unit_color)
    if hud.is_cruise_available:
      value_color, label_color = s.set_speed_colors(hud.is_cruise_set, hud.status)
      x += speed_w + DIVIDER_GAP
      d.draw_rounded_rect(x, rect.y + DIVIDER_TOP, DIVIDER_W, DIVIDER_H, 3, DIVIDER)
      x += DIVIDER_W + DIVIDER_GAP
      self._text(self._font_semi, "SET", LABEL_SIZE, x, rect.y + LABEL_Y, set_w, label_color, d.LEFT)
      self._text(self._font_bold, set_speed, SET_SIZE, x, rect.y + SET_Y, set_w, value_color, d.LEFT)
    if hud.camera is not None:
      self._draw_camera(cx, rect.y, hud)

  def _draw_camera(self, cx: float, y0: float, hud) -> None:
    limit_kph, distance, section = hud.camera
    limit = int(round(limit_kph if hud.is_metric else limit_kph * s.KM_TO_MILE))
    label = SIGN_LABELS[section]
    # the usual widths, so the sign stands still while the distance counts down
    text_w = max(self._slot("000m", SIGN_DISTANCE_SIZE), measure_text_cached(self._font_semi, label, SIGN_LABEL_SIZE).x)
    x, y = cx - (SIGN_SIZE + SIGN_TEXT_GAP + text_w) / 2, y0 + SIGN_TOP
    for inset, rgba in ((0.0, SIGN_SHADOW), (SIGN_OUTLINE, s.camera_ring_color(round(hud.speed), limit, d.blink_ms())),
                        (SIGN_OUTLINE + SIGN_RING, WHITE)):
      side = SIGN_SIZE - 2 * inset
      d.draw_rounded_rect(x + inset, y + inset, side, side, SIGN_CORNER - inset, rgba)
    d.draw_text(self._font_bold, str(limit), SIGN_LIMIT_SIZE if limit < 100 else SIGN_LIMIT_SIZE_3, (x, y, SIGN_SIZE, SIGN_SIZE),
                SIGN_BLACK, d.CENTER, d.CENTER)
    x, middle = x + SIGN_SIZE + SIGN_TEXT_GAP, y + SIGN_SIZE / 2
    self._text(self._font_bold, s.camera_distance_text(distance, hud.is_metric), SIGN_DISTANCE_SIZE, x, middle + SIGN_DISTANCE_Y, text_w, WHITE, d.LEFT)
    self._text(self._font_semi, label, SIGN_LABEL_SIZE, x, middle + SIGN_LABEL_Y, text_w, WHITE, d.LEFT)

  @staticmethod
  def _text(font, text: str, size: int, x: float, middle: float, w: float, rgba: s.RGBA, align: str = d.CENTER) -> None:
    d.draw_outlined_text(font, text, size, (x, middle - size, w, 2 * size), rgba, align)
