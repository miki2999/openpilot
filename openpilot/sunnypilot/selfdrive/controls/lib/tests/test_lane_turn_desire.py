from openpilot.cereal import log, custom
from openpilot.common.params import Params
from openpilot.common.parameterized import parameterized
from openpilot.common.test import OpenpilotTestCase

from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper, LaneChangeState, LaneChangeDirection
from openpilot.sunnypilot.selfdrive.controls.lib.lane_turn_desire import LaneTurnController, LANE_CHANGE_SPEED_MIN
from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AutoLaneChangeMode


TurnDirection = custom.ModelDataV2SP.TurnDirection


class TestLaneTurnDesire(OpenpilotTestCase):
  @parameterized.expand([
    (True, False, 5, False, False, TurnDirection.turnLeft),
    (False, True, 6, False, False, TurnDirection.turnRight),
    (True, False, 9, False, False, TurnDirection.none),
    (True, False, 7, True, False, TurnDirection.none),
    (False, True, 6, False, True, TurnDirection.none),
    (False, False, 5, False, False, TurnDirection.none),
    (True, True, 5, False, False, TurnDirection.none),
  ])
  def test_lane_turn_desire_conditions(self, left_blinker, right_blinker, v_ego, blindspot_left, blindspot_right, expected):
    dh = DesireHelper()
    controller = LaneTurnController(dh)
    controller.enabled = True
    controller.lane_turn_value = LANE_CHANGE_SPEED_MIN
    controller.turn_direction = TurnDirection.none
    controller.update_lane_turn(blindspot_left, blindspot_right, left_blinker, right_blinker, v_ego)
    assert controller.get_turn_direction() == expected

  def test_lane_turn_desire_disabled(self):
    dh = DesireHelper()
    controller = LaneTurnController(dh)
    controller.enabled = False
    controller.lane_turn_value = LANE_CHANGE_SPEED_MIN
    controller.turn_direction = TurnDirection.none
    controller.update_lane_turn(False, False, True, False, 7)
    assert controller.get_turn_direction() == TurnDirection.none

  def test_lane_turn_overrides_lane_change(self):
    dh = DesireHelper()
    controller = LaneTurnController(dh)
    controller.enabled = True
    controller.lane_turn_value = LANE_CHANGE_SPEED_MIN
    controller.turn_direction = TurnDirection.none
    # left turn desire
    controller.update_lane_turn(False, False, True, False, 5)
    assert controller.get_turn_direction() == TurnDirection.turnLeft
    # right turn desire
    controller.update_lane_turn(False, False, False, True, 6)
    assert controller.get_turn_direction() == TurnDirection.turnRight
    # no turn
    controller.update_lane_turn(False, False, False, False, 7)
    assert controller.get_turn_direction() == TurnDirection.none

  @parameterized.expand([
    (8.93, TurnDirection.turnLeft),  # just below threshold
    (8.96, TurnDirection.none),  # above threshold
    (8.95, TurnDirection.none),  # just above threshold
  ])
  def test_lane_turn_desire_speed_boundary(self, v_ego, expected):
    dh = DesireHelper()
    controller = LaneTurnController(dh)
    controller.enabled = True
    controller.lane_turn_value = LANE_CHANGE_SPEED_MIN
    controller.turn_direction = TurnDirection.none
    controller.update_lane_turn(False, True, True, False, v_ego)
    assert controller.get_turn_direction() == expected


class DummyCarState:
  def __init__(self, vEgo=0, leftBlinker=False, rightBlinker=False, leftBlindspot=False, rightBlindspot=False,
               steeringPressed=False, steeringTorque=0, brakePressed=False, steeringAngleDeg=0., gasPressed=False):
    self.vEgo = vEgo
    self.leftBlinker = leftBlinker
    self.rightBlinker = rightBlinker
    self.leftBlindspot = leftBlindspot
    self.rightBlindspot = rightBlindspot
    self.steeringPressed = steeringPressed
    self.steeringTorque = steeringTorque
    self.brakePressed = brakePressed
    self.steeringAngleDeg = steeringAngleDeg
    self.gasPressed = gasPressed


def set_lane_turn_params():
  params = Params()
  params.put("LaneTurnDesire", True)
  params.put("LaneTurnValue", 20.0)


class TestDesireHelperIntegration(OpenpilotTestCase):
  @parameterized.expand([
    # Lane turn desire overrides lane change desire
    (DummyCarState(vEgo=5, leftBlinker=True, rightBlinker=False, leftBlindspot=False, rightBlindspot=False), True, 1.0,
     log.Desire.turnLeft),
    (DummyCarState(vEgo=7, leftBlinker=False, rightBlinker=True, leftBlindspot=False, rightBlindspot=False), True, 1.0,
     log.Desire.turnRight),
    # Lane change desire only (no turn desires)
    (DummyCarState(vEgo=9, leftBlinker=True, rightBlinker=False, leftBlindspot=False, rightBlindspot=False,
                   steeringPressed=True, steeringTorque=1), True, 1.0, log.Desire.laneChangeLeft),
    (DummyCarState(vEgo=9, leftBlinker=False, rightBlinker=True, leftBlindspot=False, rightBlindspot=False,
                   steeringPressed=True, steeringTorque=-1), True, 1.0, log.Desire.laneChangeRight),
    # No desire (inactive)
    (DummyCarState(vEgo=9, leftBlinker=False, rightBlinker=False), False, 1.0, log.Desire.none),
    (DummyCarState(vEgo=4, leftBlinker=False, rightBlinker=False), True, 1.0, log.Desire.none),  # No blinkers? no desire!
  ], names=["carstate", "lateral_active", "lane_change_prob", "expected_desire"])
  def test_desire_helper_integration(self, carstate, lateral_active, lane_change_prob, expected_desire, set_lane_turn_params):
    dh = DesireHelper()
    dh.alc.lane_change_set_timer = AutoLaneChangeMode.NUDGE
    for _ in range(10):
      dh.update(carstate, lateral_active, lane_change_prob,
                left_edge_detected=False, right_edge_detected=False)
    assert dh.desire == expected_desire

  def test_nudge_overrides_edge_detection(self, set_lane_turn_params):
    """Manual steering nudge should override road edge detection and allow lane change."""
    dh = DesireHelper()
    dh.alc.lane_change_set_timer = AutoLaneChangeMode.NUDGE
    carstate = DummyCarState(vEgo=15, leftBlinker=True, steeringPressed=True, steeringTorque=1)
    for _ in range(10):
      dh.update(carstate, True, 1.0, left_edge_detected=True, right_edge_detected=False)
    assert dh.lane_change_state == LaneChangeState.laneChangeStarting
    assert dh.lane_change_direction == LaneChangeDirection.left
    assert dh.desire == log.Desire.laneChangeLeft

  def test_nudge_does_not_override_bsm(self, set_lane_turn_params):
    """Manual steering nudge must NOT override BSM blindspot detection."""
    dh = DesireHelper()
    dh.alc.lane_change_set_timer = AutoLaneChangeMode.NUDGE
    carstate = DummyCarState(vEgo=15, leftBlinker=True, leftBlindspot=True, steeringPressed=True, steeringTorque=1)
    for _ in range(10):
      dh.update(carstate, True, 1.0, left_edge_detected=False, right_edge_detected=False)
    assert dh.lane_change_state == LaneChangeState.preLaneChange
    assert dh.desire == log.Desire.none

  def test_edge_blocks_auto_lane_change(self, set_lane_turn_params):
    """Road edge detection should still block auto (nudgeless) lane changes."""
    dh = DesireHelper()
    dh.alc.lane_change_set_timer = AutoLaneChangeMode.NUDGELESS
    dh.alc.param_read_counter = 1
    carstate = DummyCarState(vEgo=15, leftBlinker=True)
    for _ in range(10):
      dh.update(carstate, True, 1.0, left_edge_detected=True, right_edge_detected=False)
    assert dh.lane_change_state == LaneChangeState.preLaneChange
    assert dh.desire == log.Desire.none

  def test_auto_lane_change_allowed_without_edge(self, set_lane_turn_params):
    """Auto lane change should proceed when no edge and no BSM detected."""
    dh = DesireHelper()
    dh.alc.lane_change_set_timer = AutoLaneChangeMode.NUDGELESS
    dh.alc.param_read_counter = 1
    carstate = DummyCarState(vEgo=15, leftBlinker=True)
    for _ in range(10):
      dh.update(carstate, True, 1.0, left_edge_detected=False, right_edge_detected=False)
    assert dh.lane_change_state == LaneChangeState.laneChangeStarting
    assert dh.desire == log.Desire.laneChangeLeft

  def test_right_edge_does_not_block_left_lane_change(self, set_lane_turn_params):
    """Edge on opposite side should not affect lane change direction."""
    dh = DesireHelper()
    dh.alc.lane_change_set_timer = AutoLaneChangeMode.NUDGELESS
    dh.alc.param_read_counter = 1
    carstate = DummyCarState(vEgo=15, leftBlinker=True)
    for _ in range(10):
      dh.update(carstate, True, 1.0, left_edge_detected=False, right_edge_detected=True)
    assert dh.lane_change_state == LaneChangeState.laneChangeStarting
    assert dh.desire == log.Desire.laneChangeLeft


NONE, RED, GREEN, YELLOW = 0, 1, 2, 3


class TestRedLightHold(OpenpilotTestCase):
  """The turn desire waits for the light: with it the model drives off at red"""
  @staticmethod
  def drive(dh, seconds, light, **kwargs):
    kwargs = {"vEgo": 0., "leftBlinker": True} | kwargs
    for _ in range(round(seconds * 20)):
      dh.update(DummyCarState(**kwargs), True, 0., light=light)
    return dh.desire

  @staticmethod
  def helper(car_light=True):
    Params().put_bool("CarTrafficLight", car_light, block=True)
    return DesireHelper()

  def test_waits_at_red_until_green(self, set_lane_turn_params):
    dh = self.helper()
    assert self.drive(dh, 30., (RED, 5.)) == log.Desire.none
    assert dh.lane_turn_direction == TurnDirection.none
    assert self.drive(dh, 0.8, (GREEN, 5.)) == log.Desire.none  # not on a flicker
    assert self.drive(dh, 0.3, (GREEN, 5.)) == log.Desire.turnLeft

  @parameterized.expand([(RED, 5.), (YELLOW, 5.), (RED, 30.)], names=["color", "distance"])
  def test_right_too_and_on_the_way_to_the_line(self, color, distance, set_lane_turn_params):
    dh = self.helper()
    self.drive(dh, 0.5, (color, distance), vEgo=6., leftBlinker=False)
    assert self.drive(dh, 2., (color, distance), vEgo=6., leftBlinker=False, rightBlinker=True) == log.Desire.none

  def test_red_takes_back_a_desire_already_out(self, set_lane_turn_params):
    dh = self.helper()
    assert self.drive(dh, 2., (NONE, 0.), vEgo=6.) == log.Desire.turnLeft
    assert self.drive(dh, 0.5, (RED, 25.), vEgo=6.) == log.Desire.none

  def test_yellow_after_setting_off_does_not(self, set_lane_turn_params):
    dh = self.helper()
    self.drive(dh, 3., (RED, 5.))
    assert self.drive(dh, 2., (GREEN, 5.), vEgo=2.) == log.Desire.turnLeft
    assert self.drive(dh, 1., (YELLOW, 4.), vEgo=3.) == log.Desire.turnLeft

  @parameterized.expand([
    ((RED, 80.), {"vEgo": 7.}),  # the next junction's light
    ((RED, 20.), {"vEgo": 4., "steeringAngleDeg": -150.}),  # in the turn, the light of the road it crosses
    ((RED, 5.), {"vEgo": 3., "gasPressed": True}),  # the driver drives on: another lane's light
    ((GREEN, 5.), {}),
    ((NONE, 0.), {}),
  ], names=["light", "car"])
  def test_leaves_other_turns_alone(self, light, car, set_lane_turn_params):
    assert self.drive(self.helper(), 3., light, **car) == log.Desire.turnLeft

  def test_waits_out_the_next_lanes_green(self, set_lane_turn_params):
    dh = self.helper()
    for color, seconds in ((RED, 3.), (GREEN, 0.6), (RED, 1.9), (GREEN, 2.), (RED, 4.7), (GREEN, 2.8)):
      assert self.drive(dh, seconds, (color, 4.)) == log.Desire.none, (color, seconds)
    assert self.drive(dh, 0.5, (GREEN, 4.)) == log.Desire.turnLeft

  def test_a_light_first_seen_in_the_turn_does_not_take_it_back(self, set_lane_turn_params):
    dh = self.helper()
    self.drive(dh, 2., (NONE, 0.), vEgo=8., steeringAngleDeg=60.)
    assert self.drive(dh, 1., (RED, 25.), vEgo=8., steeringAngleDeg=60.) == log.Desire.turnLeft

  def test_a_moment_of_red_does_not_take_it_back(self, set_lane_turn_params):
    dh = self.helper()
    self.drive(dh, 2., (NONE, 0.), vEgo=8.)
    for _ in range(4):
      assert self.drive(dh, 0.05, (RED, 25.), vEgo=8.) == log.Desire.turnLeft
    assert self.drive(dh, 0.5, (NONE, 0.), vEgo=8.) == log.Desire.turnLeft

  def test_gas_without_moving_does_not_release(self, set_lane_turn_params):
    assert self.drive(self.helper(), 5., (RED, 5.), gasPressed=True) == log.Desire.none

  def test_a_dropped_light_does_not_release(self, set_lane_turn_params):
    dh = self.helper()
    self.drive(dh, 3., (RED, 5.))
    assert self.drive(dh, 0.8, (NONE, 0.)) == log.Desire.none
    assert self.drive(dh, 0.6, (NONE, 0.)) == log.Desire.turnLeft

  def test_a_short_gas_up_to_the_line_does_not_release(self, set_lane_turn_params):
    dh = self.helper()
    self.drive(dh, 3., (RED, 8.))
    assert self.drive(dh, 1., (RED, 8.), vEgo=1., gasPressed=True) == log.Desire.none
    assert self.drive(dh, 3., (RED, 6.), vEgo=1.) == log.Desire.none

  def test_only_with_the_car_traffic_light_on(self, set_lane_turn_params):
    assert self.drive(self.helper(False), 3., (RED, 5.)) == log.Desire.turnLeft
