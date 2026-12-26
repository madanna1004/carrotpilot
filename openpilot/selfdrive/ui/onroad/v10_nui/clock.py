"""Clock at the top left of the v10-nui tici screen: ShowDateTime, as on the Carrot screen ("18:03" over "12-26(토)")."""
import time

from openpilot.common.time_helpers import system_time_valid
from openpilot.selfdrive.ui.onroad.v10_nui import draw as d
from openpilot.selfdrive.ui.onroad.v10_nui import state as s
from openpilot.system.ui.lib.application import FontWeight, gui_app

CENTER_X = 287.0
TIME_SIZE, TIME_Y, TIME_H = 168, 33.0, 160.0
DATE_SIZE, DATE_Y, DATE_H = 82, 176.0, 96.0  # ends above the left blind-spot icon
WIDTH = 480.0
TEXT: s.RGBA = (255, 255, 255, 255)
REFRESH_S = 1.0
WEEKDAYS_KO = "월화수목금토일"


class NuiClock:
  def __init__(self, params):
    self._params = params
    self._font_bold = gui_app.font(FontWeight.BOLD)
    self._font_semi = gui_app.font(FontWeight.SEMI_BOLD)
    self.reset()

  def reset(self) -> None:
    self.time_text = self.date_text = ""
    self._next = 0.0

  def update(self, now: float, wall: time.struct_time | None = None) -> None:
    """ShowDateTime 0 off, 1 time and date, 2 time, 3 date. Read once a second; empty until the system time is set."""
    if now < self._next:
      return
    self._next = now + REFRESH_S
    try:
      mode = int(self._params.get_int("ShowDateTime"))
    except Exception:
      mode = 0
    if wall is None:
      if not system_time_valid():
        mode = 0
      wall = time.localtime()
    self.time_text = time.strftime("%H:%M", wall) if mode in (1, 2) else ""
    self.date_text = f"{time.strftime('%m-%d', wall)}({WEEKDAYS_KO[wall.tm_wday]})" if mode in (1, 3) else ""

  def draw(self, rect) -> None:
    x = rect.x + CENTER_X - WIDTH / 2
    for text, font, size, y, h in ((self.time_text, self._font_bold, TIME_SIZE, TIME_Y, TIME_H),
                                   (self.date_text, self._font_semi, DATE_SIZE, DATE_Y, DATE_H)):
      d.draw_outlined_text(font, text, size, (x, rect.y + y, WIDTH, h), TEXT)
