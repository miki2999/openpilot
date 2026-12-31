"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.common.params import Params
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.sunnypilot.widgets.list_view import toggle_item_sp, multiple_button_item_sp
from openpilot.system.ui.widgets.scroller_tici import Scroller
from openpilot.system.ui.widgets import Widget

CHEVRON_INFO_DESCRIPTION = {
  "enabled": tr_noop("Display useful metrics below the chevron that tracks the lead car " +
                     "only applicable to cars with sunnypilot longitudinal control."),
  "disabled": tr_noop("This feature requires sunnypilot longitudinal control to be available.")
}


class VisualsLayout(Widget):
  def __init__(self):
    super().__init__()

    self._params = Params()
    items = self._initialize_items()
    self._scroller = Scroller(items, line_separator=True, spacing=0)

  def _initialize_items(self):
    self._toggle_defs = {
      "BlindSpot": (
        lambda: tr("Show Blind Spot Warnings"),
        tr("Enabling this will display warnings when a vehicle is detected in your " +
           "blind spot as long as your car has BSM supported."),
        None,
      ),
      "LaneColors": (
        lambda: tr("Lane Colors (Alpha)"),
        tr("Paints the lane beside you: red while a car is in its blind spot, and green when you signal and the car itself " +
           "sees a free lane there, over about 50 km/h. No green doesn't mean there is no lane. The blinker also turns the " +
           "screen on. It doesn't see a fast car coming from behind."),
        None,
      ),
      "TorqueBar": (
        lambda: tr("Steering Arc"),
        tr("Display steering arc on the driving screen when lateral control is enabled."),
        None,
      ),
      "RainbowMode": (
        lambda: tr("Enable Tesla Rainbow Mode"),
        tr("A beautiful rainbow effect on the path the model wants to take. " +
           "It does not affect driving in any way."),
        None,
      ),
      "StandstillTimer": (
        lambda: tr("Enable Standstill Timer"),
        tr("Show a timer on the HUD when the car is at a standstill."),
        None,
      ),
      "RoadNameToggle": (
        lambda: tr("Display Road Name"),
        tr("Displays the name of the road the car is traveling on." +
           "<br>The OpenStreetMap database of the location must be downloaded from " +
           "the OSM panel to fetch the road name."),
        None,
      ),
      "GreenLightAlert": (
        lambda: tr("Green Traffic Light Alert (Beta)"),
        tr("A chime and on-screen alert will play when the traffic light you are waiting for " +
           "turns green and you have no vehicle in front of you." +
           "<br>Note: This chime is only designed as a notification. " +
           "It is the driver's responsibility to observe their environment and make decisions accordingly."),
        None,
      ),
      "SpeedCameraAlert": (
        lambda: tr("Speed Camera Alert (Alpha)"),
        tr("A chime and on-screen alert before a speed camera that watches your direction, when you are over the limit. " +
           "It works in manual driving too, and never changes the speed. The cameras are a list in the device, from " +
           "mitsu.co.il/map: no internet, and nothing is sent. The list can miss a camera, or have one that isn't active."),
        None,
      ),
      "RoadReports": (
        lambda: tr("Road Reports (Alpha)"),
        tr("A chime and on-screen alert for what other drivers report ahead: police, an accident, a hazard or a closed road. " +
           "It never changes the speed. It needs internet in the car, and an address of a report service that you save on " +
           "the phone page: none is built in. While driving, that service is asked about the area around the car, about " +
           "15 km wide, so it knows roughly where you are. Reports can be wrong or missing."),
        None,
      ),
      "CarTrafficLight": (
        lambda: tr("Car Traffic Light (Alpha)"),
        tr("Shows the traffic light the car itself reports and its distance, and warns when openpilot is not braking enough " +
           "for a red light, a stop sign or a second line right after a red light. It never brakes by itself." +
           "<br>Note: The light can belong to another lane, and it may be missing or wrong. " +
           "It is the driver's responsibility to observe their environment and make decisions accordingly."),
        None,
      ),
      "RedLightStop": (
        lambda: tr("Red Light Stop (Alpha)"),
        tr("Brakes for a red or yellow light the model is already slowing for, when it would stop too far or is braking too late, " +
           "using the distance the car reports. Needs Car Traffic Light and openpilot longitudinal control." +
           "<br>It never speeds the car up, and pressing the gas cancels it. After a short gas from a standstill the car only moves up to the line. " +
           "It does not catch every light. " +
           "It is the driver's responsibility to observe their environment and brake when needed."),
        None,
      ),
      "GreenLightStart": (
        lambda: tr("Start on Green (Alpha)"),
        tr("Starts when the light you are first at turns green, as the car reports it, and the model also sees a way " +
           "ahead. Without it the model may wait for several seconds. Not with the blinker on or a car ahead. It does " +
           "not check for crossing traffic or pedestrians. Needs Car Traffic Light and openpilot longitudinal " +
           "control. It is the driver's responsibility to observe their environment and brake when needed."),
        None,
      ),
      "RedLightStopCloser": (
        lambda: tr("Stop Closer to the Line (Alpha)"),
        tr("At a red light, the model often stops 1 to 3 m early. This brakes a little less for the last meters, " +
           "so the car stops about 1 m before the line, also in a turn lane with the blinker on. " +
           "Only when you are first at the light and the model is already stopping for that line." +
           "<br>Needs Car Traffic Light and openpilot longitudinal control. " +
           "It is the driver's responsibility to observe their environment and brake when needed."),
        None,
      ),
      "LeadDepartAlert": (
        lambda: tr("Lead Departure Alert (Beta)"),
        tr("A chime and on-screen alert will play when you are stopped, and the vehicle in front of you start moving." +
           "<br>Note: This chime is only designed as a notification. " +
           "It is the driver's responsibility to observe their environment and make decisions accordingly."),
        None,
      ),
      "TrueVEgoUI": (
        lambda: tr("Speedometer: Always Display True Speed"),
        tr("For applicable vehicles, always display the true vehicle current speed from wheel speed sensors."),
        None,
      ),
      "HideVEgoUI": (
        lambda: tr("Speedometer: Hide from Onroad Screen"),
        tr("When enabled, the speedometer on the onroad screen is not displayed."),
        None,
      ),
      "ShowTurnSignals": (
        lambda: tr("Display Turn Signals"),
        tr("When enabled, visual turn indicators are drawn on the HUD."),
        None,
      ),
      "RocketFuel": (
        lambda: tr("Real-time Acceleration Bar"),
        tr("Show an indicator on the left side of the screen to display real-time vehicle acceleration and deceleration. " +
           "This displays what the car is currently doing, not what the planner is requesting."),
        None,
      ),
    }
    self._toggles = {}
    for param, (title, desc, callback) in self._toggle_defs.items():
      toggle = toggle_item_sp(
        title=title,
        description=desc,
        param=param,
        initial_state=ui_state.params.get_bool(param),
        callback=callback,
      )
      self._toggles[param] = toggle

    self._chevron_info = multiple_button_item_sp(
      title=lambda: tr("Display Metrics Below Chevron"),
      description="",
      buttons=[lambda: tr("Off"), lambda: tr("Distance"), lambda: tr("Speed"), lambda: tr("Time"), lambda: tr("All")],
      param="ChevronInfo",
      inline=False
    )
    self._dev_ui_info = multiple_button_item_sp(
      title=lambda: tr("Developer UI"),
      description=lambda: tr("Display real-time parameters and metrics from various sources."),
      buttons=[lambda: tr("Off"), lambda: tr("Bottom"), lambda: tr("Right"), lambda: tr("Right & Bottom")],
      param="DevUIInfo",
      button_width=350,
      inline=False
    )

    items = list(self._toggles.values()) + [
      self._chevron_info,
      self._dev_ui_info,
    ]
    return items

  def _update_state(self):
    super()._update_state()

    for param in self._toggle_defs:
      self._toggles[param].action_item.set_state(self._params.get_bool(param))

    self._dev_ui_info.action_item.set_selected_button(ui_state.params.get("DevUIInfo", return_default=True))

    if ui_state.has_longitudinal_control:
      self._chevron_info.set_description(tr(CHEVRON_INFO_DESCRIPTION["enabled"]))
      self._chevron_info.action_item.set_selected_button(ui_state.params.get("ChevronInfo", return_default=True))
      self._chevron_info.action_item.set_enabled(True)
    else:
      self._chevron_info.set_description(tr(CHEVRON_INFO_DESCRIPTION["disabled"]))
      self._chevron_info.action_item.set_enabled(False)
      ui_state.params.put("ChevronInfo", 0)

  def _render(self, rect):
    self._scroller.render(rect)

  def show_event(self):
    self._scroller.show_event()
    if not ui_state.has_longitudinal_control:
      self._chevron_info.set_description(tr(CHEVRON_INFO_DESCRIPTION["disabled"]))
      self._chevron_info.show_description(True)
