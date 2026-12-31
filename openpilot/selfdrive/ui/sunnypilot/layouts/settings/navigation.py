"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import time

from openpilot.common.params import Params
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.nav_page_dialog import NavPageDialog
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.navd.navupdate import new_page_code, page_code
from openpilot.sunnypilot.navd.navweb import PORT, wifi_address
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.sunnypilot.widgets.list_view import button_item_sp, multiple_button_item_sp, toggle_item_sp
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.list_view import text_item
from openpilot.system.ui.widgets.scroller_tici import Scroller

ADDRESS_PERIOD = 3.0  # s


def page_url() -> str | None:
  address = wifi_address()
  return f"http://{address}:{PORT}" if address else None


class NavigationLayout(Widget):
  def __init__(self):
    super().__init__()

    self._params = Params()
    self._address = ""
    self._address_time = 0.0
    items = self._initialize_items()
    self._scroller = Scroller(items, line_separator=True, spacing=0)

  def _nav_on(self) -> bool:
    return self._params.get_bool("NavigationEnabled")

  def _parked_with(self, param: str) -> bool:
    return ui_state.is_offroad() and self._nav_on() and self._params.get_bool(param)

  def _page_address(self) -> str:
    now = time.monotonic()
    if not self._address or now - self._address_time > ADDRESS_PERIOD:
      self._address = page_url() or tr("Connect to Wi-Fi")
      self._address_time = now
    return self._address if self._nav_on() else tr("Off")

  def _page_code(self) -> str:
    return page_code(self._params) if self._nav_on() else tr("Off")

  def _initialize_items(self):
    code_item = button_item_sp(lambda: tr("Phone Page Code"), lambda: tr("NEW CODE"),
                               lambda: tr("To update the software from the phone page, enter this code there, once in every browser. " +
                                          "Only while the car is parked. A new code signs out every browser."),
                               callback=lambda: new_page_code(self._params), enabled=self._nav_on)
    code_item.action_item.set_value(self._page_code)
    return [
      toggle_item_sp(tr("Navigation (Alpha)"),
                     tr("Plans a route to a destination you set from your phone. Needs internet and your own free Mapbox token. " +
                        "By itself this doesn't change how the car drives."),
                     param="NavigationEnabled"),
      text_item(lambda: tr("Phone Page"), self._page_address,
                tr("Open this address on a phone on the same Wi-Fi or hotspot to set the destination and the Mapbox token.")),
      button_item_sp(lambda: tr("Open on Phone"), lambda: tr("QR CODE"), lambda: tr("Shows a QR code to scan with the phone's camera."),
                     callback=lambda: gui_app.push_widget(NavPageDialog(page_url)), enabled=self._nav_on),
      code_item,
      toggle_item_sp(tr("Route Card"),
                     tr("Shows the route's next turn on the driving screen: a small card, and a full one with the street and lanes near the turn. " +
                        "It doesn't change how the car drives."),
                     param="NavCard", enabled=self._nav_on),
      multiple_button_item_sp(lambda: tr("Turn Screen On"),
                              lambda: tr("When the driving screen is set to go dark (Display, Onroad Brightness), a route can turn it on: only near " +
                                         "turns, or as long as there is a route. It works with the card switched off, too."),
                              buttons=[lambda: tr("Off"), lambda: tr("Near Turns"), lambda: tr("Always")], button_width=300,
                              param="NavScreenWake"),
      toggle_item_sp(tr("Route Turns with Blinker (Alpha)"),
                     tr("Signal toward the route's next turn and the car slows down and turns there. Needs openpilot longitudinal control. " +
                        "The car does not watch for oncoming traffic, pedestrians or cyclists."),
                     param="NavTurnDesire", enabled=self._nav_on),
      toggle_item_sp(tr("Automatic Right Turns (Alpha)"),
                     tr("Slows for every route turn, and turns right without the blinker when the car is in the curb lane. Other turns wait " +
                        "for your blinker. The comma can't signal for you: signal yourself, others don't know the car is turning. " +
                        "The car does not watch for pedestrians, cyclists or cross traffic. Steer, or press the gas before it starts, to stop it."),
                     param="NavAutoTurn", enabled=self._nav_on),
      toggle_item_sp(tr("Automatic Left Turns (Alpha)"),
                     tr("DANGER: the car does NOT see oncoming traffic or red arrows and doesn't judge gaps. Needs Automatic Right Turns. " +
                        "Turns left without the blinker, across oncoming traffic, only from a lane beside a raised median or curb, and only " +
                        "where the speed limit is known and 72 km/h or less. A chime sounds at least 2 seconds before. " +
                        "Braking slows the car but does not stop the turn: steer against it. Change it while parked."),
                     param="NavAutoTurnFarSide", enabled=lambda: self._parked_with("NavAutoTurn")),
      toggle_item_sp(tr("Automatic Turn Lanes (Alpha)"),
                     tr("Moves without the blinker into a right turn lane that opens beside the car before a route turn. Needs Automatic Right " +
                        "Turns. It can mistake a bike lane, a bus bay or a parking lane for a turn lane. Steer against it to stay in your " +
                        "lane. Its limits were set without real drives. Change it while parked."),
                     param="NavAutoTurnLane", enabled=lambda: self._parked_with("NavAutoTurn")),
      toggle_item_sp(tr("Route Exits with a Nudge (Alpha)"),
                     tr("Near a route exit or fork, a light nudge of the wheel toward it keeps the car on that side."),
                     param="NavExitDesire", enabled=self._nav_on),
      toggle_item_sp(tr("Automatic Exits (Alpha)"),
                     tr("Takes a route exit or fork on the right without a nudge or the blinker, when the car is already in the outermost lane. " +
                        "It never changes lanes for it, and doesn't slow for the ramp until its curve: be ready to brake. Needs Route Exits " +
                        "with a Nudge. Change it while parked."),
                     param="NavAutoExit", enabled=lambda: self._parked_with("NavExitDesire")),
    ]

  def _render(self, rect):
    self._scroller.render(rect)

  def show_event(self):
    self._scroller.show_event()
