"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import time

from openpilot.common.params import Params
from openpilot.sunnypilot.navd.navweb import PORT, access_pin, wifi_address
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.sunnypilot.widgets.list_view import toggle_item_sp
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.list_view import text_item
from openpilot.system.ui.widgets.scroller_tici import Scroller

ADDRESS_PERIOD = 3.0  # s


class NavigationLayout(Widget):
  def __init__(self):
    super().__init__()

    self._params = Params()
    self._pin = ""
    self._address = ""
    self._address_time = 0.0
    items = self._initialize_items()
    self._scroller = Scroller(items, line_separator=True, spacing=0)

  def _enabled(self) -> bool:
    return self._params.get_bool("NavigationEnabled")

  def _page_address(self) -> str:
    now = time.monotonic()
    if not self._address or now - self._address_time > ADDRESS_PERIOD:
      address = wifi_address()
      self._address = f"http://{address}:{PORT}" if address else tr("Connect to Wi-Fi")
      self._address_time = now
    return self._address if self._enabled() else tr("Off")

  def _initialize_items(self):
    return [
      toggle_item_sp(tr("Navigation (Alpha)"),
                     tr("Plans a route to a destination you set from your phone. Needs internet and your own free Mapbox token. " +
                        "By itself this doesn't change how the car drives."),
                     param="NavigationEnabled"),
      text_item(lambda: tr("Phone Page"), self._page_address,
                tr("Open this address on a phone on the same Wi-Fi or hotspot to set the destination and the Mapbox token.")),
      text_item(lambda: tr("PIN"), lambda: self._pin, tr("The page asks for it once on each phone.")),
      toggle_item_sp(tr("Route Turns with Blinker (Alpha)"),
                     tr("Signal toward the route's next turn and the car slows down and turns there. Needs openpilot longitudinal control. " +
                        "The car does not watch for oncoming traffic, pedestrians or cyclists."),
                     param="NavTurnDesire", enabled=self._enabled),
      toggle_item_sp(tr("Automatic Right Turns (Alpha)"),
                     tr("Slows for every route turn, and turns right without the blinker when the car is in the curb lane. Other turns wait " +
                        "for your blinker. The comma can't signal for you: signal yourself, others don't know the car is turning. " +
                        "The car does not watch for pedestrians, cyclists or cross traffic. Steer, or press the gas before it starts, to stop it."),
                     param="NavAutoTurn", enabled=self._enabled),
      toggle_item_sp(tr("Route Exits with a Nudge (Alpha)"),
                     tr("Near a route exit or fork, a light nudge of the wheel toward it keeps the car on that side."),
                     param="NavExitDesire", enabled=self._enabled),
    ]

  def _render(self, rect):
    self._scroller.render(rect)

  def show_event(self):
    self._pin = access_pin(self._params)
    self._scroller.show_event()
