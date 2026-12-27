"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from collections.abc import Callable

import raylib_nb as rl

from openpilot.common.qrcode import make_texture
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.ui.widgets.pairing_dialog import PairingDialog
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.text_measure import measure_text_cached


class NavPageDialog(PairingDialog):
  """A QR code of the navigation page's address, which changes with the network."""

  QR_REFRESH_INTERVAL = 3  # s

  def __init__(self, address: Callable[[], str | None]):
    super().__init__()
    self._get_address = address
    self._address: str | None = None

  def _generate_qr_code(self) -> None:
    address = self._get_address()
    if address == self._address:
      return
    self._address = address
    if self.qr_texture and self.qr_texture.id != 0:
      rl.unload_texture(self.qr_texture)
    self.qr_texture = None
    if address:
      try:
        self.qr_texture = make_texture(address)
      except Exception:
        cloudlog.exception("QR code generation failed")

  def _update_state(self):
    pass

  def _render(self, rect: rl.Rectangle) -> int:
    rl.clear_background(rl.Color(224, 224, 224, 255))
    self._check_qr_refresh()

    margin = 70
    self._close_btn.render(rl.Rectangle(rect.x + margin - 20, rect.y + margin - 20, 120, 120))
    size = rect.height - 2 * margin
    left_width = rect.width - size - 3 * margin

    font, bold = gui_app.font(FontWeight.NORMAL), gui_app.font(FontWeight.BOLD)
    y = rect.y + margin + 160
    lines = [(font, tr("Scan with your phone"), 75), (font, tr("The phone must be on the same Wi-Fi or hotspot"), 45),
             (bold, (self._address or tr("Connect to Wi-Fi")).removeprefix("http://"), 65)]
    for line_font, text, line_size in lines:
      width = measure_text_cached(line_font, text, line_size).x
      line_size = int(line_size * min(1., left_width / width))
      rl.draw_text_ex(line_font, text, rl.Vector2(rect.x + margin, y), line_size, 0, rl.BLACK)
      y += line_size + 45

    if self.qr_texture:
      self._render_qr_code(rl.Rectangle(rect.x + rect.width - margin - size, rect.y + margin, size, size))
    return -1
