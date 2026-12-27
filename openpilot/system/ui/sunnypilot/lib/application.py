"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import os
from importlib.resources import as_file

import raylib_nb as rl

SHOW_MOUSE_COORDS = os.getenv("SHOW_MOUSE_COORDS") == "1"
SUNNYPILOT_UI = os.getenv("SUNNYPILOT_UI", "1") == "1"

# Font for right-to-left text that isn't part of the UI translations (e.g. Hebrew OSM road names)
RTL_FONT = "Heebo-SemiBold.ttf"  # Hebrew that goes with Inter; license in Heebo-OFL.txt
RTL_FONT_KEY = "_rtl"
RTL_FONT_SIZE = 96
RTL_FONT_CODEPOINTS = sorted({
  *range(32, 127),          # ASCII
  *range(0x05BE, 0x05C0),   # maqaf, paseq
  *range(0x05D0, 0x05EB),   # Hebrew letters
  *range(0x05F0, 0x05F5),   # Yiddish ligatures, geresh, gershayim
  *map(ord, "–…’״׳"),
})


class GuiApplicationExt:
  _width: int
  _scale: float
  _scaled_width: int
  _fallback_fonts: dict[str, rl.Font]

  def __init__(self):
    self._show_mouse_coords = SHOW_MOUSE_COORDS

  @staticmethod
  def sunnypilot_ui() -> bool:
    return SUNNYPILOT_UI

  def _draw_mouse_coordinates(self, font):
    coords_text = f"X:{int(rl.get_mouse_position().x)}, Y:{int(rl.get_mouse_position().y)}"

    green_color = rl.Color(0, 159, 47, 255)  # Match the green color of FPS counter

    # Calculate text width to position it at the right edge; estimate width based on text length
    # Each character is approximately 10-12 pixels wide at font size 20
    estimated_text_width = len(coords_text) * 11

    # Position text at the top right corner, 10px from the top
    screen_width = self._scaled_width if self._scale != 1.0 else self._width
    text_pos = rl.Vector2(screen_width - estimated_text_width - 10, 6)

    # Draw the text
    rl.draw_text_ex(font, coords_text, text_pos, 20, 0, green_color)

  def set_show_mouse_coords(self, show: bool):
    self._show_mouse_coords = show

  def rtl_font(self) -> rl.Font:
    """Lazily loaded font for right-to-left text. Kept with the fallback fonts so it's unloaded with them."""
    if RTL_FONT_KEY not in self._fallback_fonts:
      from openpilot.system.ui.lib.application import FONT_DIR
      with as_file(FONT_DIR) as fspath:
        font = rl.load_font_ex((fspath / RTL_FONT).as_posix(), RTL_FONT_SIZE, RTL_FONT_CODEPOINTS, len(RTL_FONT_CODEPOINTS))
      rl.set_texture_filter(font.texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
      self._fallback_fonts[RTL_FONT_KEY] = font
    return self._fallback_fonts[RTL_FONT_KEY]
