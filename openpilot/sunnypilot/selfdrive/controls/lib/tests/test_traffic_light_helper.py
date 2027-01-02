"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace

from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.traffic_light_helper import HOLD_TIME, TrafficLightHelper

NONE, RED, GREEN, YELLOW = 0, 1, 2, 3


class TestTrafficLightHelper(OpenpilotTestCase):
  STOP = False

  def start(self, enabled=True, stop=None, closer=False, green=False):
    Params().put_bool("GreenLightStart", green, block=True)
    Params().put_bool("CarTrafficLight", enabled, block=True)
    Params().put_bool("RedLightStop", self.STOP if stop is None else stop, block=True)
    Params().put_bool("RedLightStopCloser", closer, block=True)
    self.helper = TrafficLightHelper()
    self.events = []

  def setup_method(self):
    self.start()

  def step(self, color=RED, distance=40., v=13., accel=0., long_active=True, lead=None, plan=0., **car_state):
    CS = {"vEgo": v, "aEgo": accel, "gasPressed": False, "brakePressed": False, "leftBlinker": False, "rightBlinker": False} | car_state
    sm = {"carState": SimpleNamespace(**CS), "carControl": SimpleNamespace(longActive=long_active),
          "carStateSP": SimpleNamespace(trafficLightColor=color, stopLineDistance=distance),
          "radarState": SimpleNamespace(leadOne=SimpleNamespace(present=lead is not None, dRel=lead[0] if lead else 0., vLead=lead[1] if lead else 0.)),
          "modelV2": SimpleNamespace(action=SimpleNamespace(desiredAcceleration=accel), position=SimpleNamespace(x=[0., plan]))}
    self.helper.update(sm, SimpleNamespace(add=self.events.append), accel)

  def approach(self, distance=60., v=13., accel=0., **kwargs):
    while distance > 0 and v > 0:
      self.step(distance=distance, v=v, accel=accel, **kwargs)
      distance -= v * DT_MDL
      v += accel * DT_MDL
    return len(self.events)

  def test_warns_once_when_not_braking(self):
    assert self.approach() == 1

  def test_quiet_when_the_stop_is_planned(self):
    assert self.approach(accel=-1.5) == 0  # stops after 56 m

  def test_quiet_on_green(self):
    assert self.approach(color=GREEN) == 0

  def test_quiet_when_the_driver_handles_it(self):
    for kwargs in ({"brakePressed": True}, {"gasPressed": True}, {"leftBlinker": True}, {"long_active": False}):
      assert self.approach(**kwargs) == 0, kwargs

  def test_quiet_behind_a_car_driving_through(self):
    for i in range(50):
      self.step(distance=60. - 13. * DT_MDL * i, lead=(20., 13.))
    assert not self.events
    self.step(distance=18., lead=(20., 13.))  # it's past the line: the light is ours now
    for i in range(10):
      self.step(distance=18. - 13. * DT_MDL * i, lead=(20., 13.))
    assert len(self.events) == 1
    self.start()
    assert self.approach(lead=(20., 5.)) == 1

  def test_line_distance_is_from_the_bumper(self):
    for _ in range(10):
      self.step(distance=4., v=0.)
    assert self.helper.line_distance == 1.
    self.step(distance=2., v=0.)
    assert self.helper.line_distance == 0.

  def test_quiet_on_a_short_or_far_red(self):
    for _ in range(int(0.4 / DT_MDL)):
      self.step()
    for _ in range(40):
      self.step(color=NONE)
    for i in range(60):
      self.step(distance=145. - 1.1 * i, v=22.)
    assert not self.events

  def test_holds_through_a_dropout_and_counts_down(self):
    for i in range(10):
      self.step(distance=40. - 13. * DT_MDL * (i - 9))
    for _ in range(int(0.5 / DT_MDL)):
      self.step(color=NONE, distance=0.)
    assert self.helper.color == RED and abs(self.helper.distance - (40. - 13. * 0.5)) < 0.7
    for _ in range(int(HOLD_TIME / DT_MDL)):
      self.step(color=NONE, distance=0.)
    assert self.helper.color == NONE

  def test_off_by_param(self):
    self.start(enabled=False)
    assert self.approach() == 0 and self.helper.color == NONE


class TestRedLightStop(TestTrafficLightHelper):
  """Everything above has to hold with the stop on too, except that it takes over from the warning"""

  STOP = True

  def setup_method(self):
    self.start()

  def drive(self, v=13., line=60., model=lambda t: -0.4, color=lambda t: RED, lag=0.3, seconds=25., **kwargs):
    """The car follows the lower of the model and the stop with a lag, the line is reported twice a second in whole meters"""
    a, distance, reported, lowest = 0., line, line, 0.
    for i in range(int(seconds / DT_MDL)):
      t = i * DT_MDL
      if i % 10 == 0:
        reported = float(round(distance))
      self.step(color=color(t), distance=max(reported, 0.), v=v, accel=model(t), **kwargs)
      wanted = min(model(t), self.helper.accel if self.helper.accel is not None else 9.)
      a += (wanted - a) * DT_MDL / lag
      lowest = min(lowest, a)
      new_v = max(v + a * DT_MDL, 0.)
      distance -= (v + new_v) / 2 * DT_MDL
      v = new_v
    return v, distance, lowest

  def test_stops_at_the_line(self):
    for v, line in ((8., 40.), (11., 50.), (13.5, 60.), (13.5, 68.)):
      self.start()
      speed, left, lowest = self.drive(v=v, line=line)
      assert speed == 0. and 1.5 < left < 6.5, (v, line, speed, left)
      assert lowest > -3.0, (v, line, lowest)
      assert self.helper.should_stop

  def test_nothing_without_the_model_slowing(self):
    self.drive(model=lambda t: 0.)
    assert self.helper.accel is None

  def test_too_late_is_only_a_warning(self):
    self.drive(v=12., line=20., model=lambda t: -0.5, seconds=1.5)
    assert self.helper.accel is None and len(self.events) == 1

  def test_green_and_gas_release(self):
    self.drive(seconds=3.)
    assert self.helper.accel is not None
    for _ in range(10):
      self.step(color=GREEN, distance=20., v=8., accel=-0.4)
    assert self.helper.accel is None

    self.start()
    self.drive(seconds=3.)
    assert self.helper.accel is not None
    self.step(distance=20., v=8., accel=-0.4, gasPressed=True)
    assert self.helper.accel is None
    for _ in range(40):
      self.step(distance=20., v=8., accel=-0.4)
    assert self.helper.accel is None  # stays off for this light

  def test_never_speeds_up_and_no_jerk(self):
    last = None
    v, distance = 13., 60.
    for i in range(300):
      self.step(distance=float(round(distance + (6. if i % 7 == 0 else 0.))), v=v, accel=-0.5)
      accel = self.helper.accel
      if accel is not None:
        assert accel <= 0.
        if last is not None:
          assert abs(accel - last) <= 2.0 * DT_MDL + 1e-6
      last = accel
      v = max(v + min(-0.5, accel or 0.) * DT_MDL, 0.)
      distance -= v * DT_MDL

  def test_off_by_param_leaves_the_plan_alone(self):
    self.start(stop=False)
    self.drive()
    assert self.helper.accel is None

  def test_yellow_with_time_to_stop(self):
    # 89 km/h, yellow 190 m away for 3 s, and the model barely slows down
    v, left, lowest = self.drive(v=24.7, line=190., model=lambda t: -0.3, color=lambda t: YELLOW if t < 3. else RED)
    assert v == 0. and 2. < left < 6.5 and lowest > -2.7, (v, left, lowest)

  def test_yellow_too_close_is_left_to_the_model(self):
    self.drive(v=17., line=50., model=lambda t: -0.3, color=lambda t: YELLOW, seconds=1.5)
    assert self.helper.accel is None

  def test_yellow_with_no_time_to_pass_is_stopped_at(self):
    # 1.1.2027: 66 km/h, yellow 71 m away as reported (88 m in truth), red 3 s later. The car drove on.
    for line in (74., 88.):
      self.start()
      v, left, lowest = self.drive(v=18.3, line=line, model=lambda t: -0.3, color=lambda t: YELLOW if t < 2.7 else RED)
      assert v == 0. and 0.5 < left < 6.5 and -3.8 <= lowest, (line, v, left, lowest)
      assert self.helper.should_stop

  def test_yellow_with_time_to_pass_is_driven_through(self):
    # 1.9 s to the line: through on yellow, however gentle a stop would have been at a red
    self.drive(v=17., line=35., model=lambda t: -0.3, color=lambda t: YELLOW, seconds=1.8)
    assert self.helper.accel is None
    # the yellow is nearly over by the time the car could get there
    self.start()
    self.drive(v=14., line=48., model=lambda t: -0.3, color=lambda t: YELLOW, seconds=1.0)
    assert self.helper.accel is not None

  def test_firm_yellow_stop_needs_the_model_and_no_gas(self):
    self.drive(v=18.3, line=74., model=lambda t: 0., color=lambda t: YELLOW, seconds=2.5)
    assert self.helper.accel is None
    self.start()
    self.drive(v=18.3, line=74., model=lambda t: -0.3, color=lambda t: YELLOW, seconds=2.5, gasPressed=True)
    assert self.helper.accel is None

  def test_yellow_behind_green_or_without_the_model(self):
    self.drive(v=20., line=130., model=lambda t: 0., color=lambda t: YELLOW, seconds=2.)
    assert self.helper.accel is None
    self.start()
    self.drive(v=20., line=130., color=lambda t: YELLOW, seconds=2.)
    assert self.helper.accel is not None
    for _ in range(10):
      self.step(color=GREEN, distance=80., v=17., accel=-0.4)
    assert self.helper.accel is None


class TestCloserStop(TestTrafficLightHelper):
  def setup_method(self):
    self.start(closer=True)

  def stop(self, model_stops_at=6.5, closer=True, reported=0., **kwargs):
    """The model brakes to a stop model_stops_at short of zero on the car's distance. Returns where the car stops."""
    self.start(closer=closer)
    v, distance, a, relief = 11., 50., 0., 0.
    for _ in range(400):
      left = distance - model_stops_at
      model = -min(v ** 2 / (2 * max(left, 0.3)), 2.5)
      self.step(distance=float(round(distance + reported)), v=v, accel=model, **kwargs)
      wanted = min([self.helper.stretch_stop(model)] + [accel for accel, _ in self.helper.stop_accels])
      assert wanted <= max(model, 0.)
      relief = max(relief, wanted - model)
      a += (wanted - a) * DT_MDL / 0.3
      new_v = max(v + a * DT_MDL, 0.)
      distance -= (v + new_v) / 2 * DT_MDL
      v = new_v
      if v == 0.:
        break
    assert relief <= 1.0 + 1e-6
    return distance

  def test_stops_closer(self):
    early, closer = self.stop(closer=False), self.stop()
    assert early > 5.5 and 3.6 < closer < 4.8, (early, closer)

  def test_same_place_wherever_the_model_stops(self):
    # this model insists on its own stop more than the real one, so an early stop isn't stretched all the way
    stops = [round(self.stop(model_stops_at=model_stops_at), 2) for model_stops_at in (5., 6., 7.)]
    assert all(3.5 < stop < 5.2 for stop in stops), stops

  def test_a_short_misreading_does_not_stop_early(self):
    def floors(misread):
      self.start(closer=True)
      distance = 17.
      for i in range(40):
        self.step(distance=float(round(distance)) - (3. if misread and i in (32, 33) else 0.), v=4., accel=-1.4)
        distance -= 4. * DT_MDL
      return self.helper.stop_accels[-1][0]
    assert abs(floors(True) - floors(False)) < 0.05

  def test_finishes_the_stop_when_the_model_lets_go(self):
    self.start(closer=True)
    v, distance = 5.5, 17.
    for _ in range(400):
      model = -1.6 if distance > 8. else 0.  # and no stop from the model
      self.step(distance=float(round(distance)), v=v, accel=model)
      accel = min([self.helper.stretch_stop(model)] + [a for a, _ in self.helper.stop_accels])
      v = max(v + accel * DT_MDL, 0.)
      distance -= v * DT_MDL
      if v == 0.:
        break
    assert v == 0. and distance > 3., distance
    for _ in range(100):
      self.step(distance=float(round(distance)), v=0., accel=0.)
    assert self.helper.stop_accels == [(-0.5, True)]
    for _ in range(10):
      self.step(color=GREEN, distance=float(round(distance)), v=0., accel=0.)
    assert not self.helper.stop_accels

  def roll(self):
    distance = 15.5
    for _ in range(32):
      self.step(distance=float(round(distance)), v=3.5, accel=-1.3)
      distance -= 3.5 * DT_MDL
    assert self.helper.stop_accels

  def test_goes_when_the_model_goes(self):
    self.start(closer=True)
    self.roll()
    self.step(distance=10., v=3.5, accel=0.6)
    assert not self.helper.stop_accels and self.helper.stretch_stop(0.6) == 0.6

  def test_no_relief_when_the_model_brakes_hard(self):
    self.start(closer=True)
    self.roll()
    self.step(distance=10., v=3.5, accel=-3.5)
    assert self.helper.stretch_stop(-3.5) == -3.5

  def test_only_for_this_line(self):
    # already at the line, stopping for something well before it, a car ahead, another light
    for kwargs in ({"model_stops_at": 4.5}, {"model_stops_at": 12.}, {"lead": (6., 0.)}, {"color": GREEN}, {"long_active": False}):
      assert abs(self.stop(**kwargs) - self.stop(**kwargs | {"closer": False})) < 0.05, kwargs

  def test_with_the_blinker_on(self):
    # waiting in a turn lane
    for side in ("leftBlinker", "rightBlinker"):
      assert abs(self.stop(**{side: True}) - self.stop()) < 0.05, side

  def test_not_after_the_gas(self):
    self.stop()
    self.start(closer=True)
    self.step(gasPressed=True, distance=20., v=6.)
    for _ in range(40):
      self.step(distance=10., v=3.5, accel=-1.2)
      assert self.helper.stretch_stop(-1.2) == -1.2

  def test_a_wrong_distance_adds_three_meters_at_most(self):
    for reported in (1., 2., 3., 5.):
      assert self.stop(reported=reported) > self.stop(closer=False) - 3.2, reported


class TestCreep(TestTrafficLightHelper):
  """A short gas at a red light moves the car up to the line, 00:04 on 29.12."""
  STOP = True

  def creep(self, gas=0.8, line=30., reported=lambda left, t: left, color=lambda t: RED, seconds=30., model=0.8, **kwargs):
    """Standing at a red light, the driver gives gas for a moment, the model wants to drive off. Returns (v, left) at the end and the top speed"""
    v, left, top = 0., line, 0.
    for _ in range(40):
      self.step(distance=line, v=0., accel=-0.1)
    for i in range(int(seconds / DT_MDL)):
      t = i * DT_MDL
      pressed = t < gas
      self.step(distance=max(round(reported(left, t)), 0.), color=color(t), v=v, accel=model, gasPressed=pressed, **kwargs)
      a = 1.5 if pressed else min([model, *(a for a, _ in self.helper.stop_accels)])
      if not pressed and any(stop for _, stop in self.helper.stop_accels):
        a = min(a, -0.5)
      v = max(v + a * DT_MDL, 0.)
      left -= v * DT_MDL
      top = max(top, v)
    return v, left, top

  def test_short_gas_creeps_to_the_line_and_stops(self):
    for line in (10., 18., 37.):
      self.start()
      v, left, top = self.creep(line=line)
      assert v == 0. and 3. < left < 5.5 and top < 2.2, (line, v, left, top)

  def test_stops_at_the_nearer_of_two_lines(self):
    # the car reports 37 m, then 18, then 37 again
    v, left, _ = self.creep(line=37., reported=lambda left, t: left - 19. if 2. < t < 3. or 5. < t < 5.5 else left)
    assert v == 0. and 22. < left < 25., left

  def test_long_gas_drives_through(self):
    assert self.creep(gas=2.5, seconds=8.)[2] > 5.

  def test_green_ends_it(self):
    assert self.creep(color=lambda t: RED if t < 4. else GREEN, seconds=12.)[2] > 4.

  def test_not_behind_a_car(self):
    assert self.creep(lead=(8., 2.), seconds=6.)[2] > 4.

  def test_gas_on_the_move_is_not_a_nudge(self):
    for _ in range(40):
      self.step(distance=40., v=8.)
    self.step(distance=40., v=8., gasPressed=True)
    self.step(distance=40., v=8.)
    assert self.helper.creep_accel is None

  def test_off_without_red_light_stop(self):
    self.start(stop=False)
    assert self.creep(seconds=8.)[2] > 4.

  def test_gas_before_engaging_keeps_the_closer_stop(self):
    self.start(closer=True)
    for _ in range(20):
      self.step(distance=30., v=6., gasPressed=True, long_active=False)
    self.step(distance=28., v=6.)
    assert not self.helper._gas_used


class TestStartOnGreen(TestTrafficLightHelper):
  def setup_method(self):
    self.start(green=True)

  def wait(self, color=GREEN, plan=40., distance=4., seconds=2., red=3., **kwargs):
    """Stand at a red light, then: returns when the car starts, in s, or None"""
    for _ in range(int(red / DT_MDL)):
      self.step(distance=distance, v=0., accel=-0.1, plan=3.)
    for i in range(int(seconds / DT_MDL)):
      self.step(color=color, distance=distance, v=0., accel=-0.05, plan=plan(i * DT_MDL) if callable(plan) else plan, **kwargs)
      if self.helper.starting:
        assert self.helper.start_on_green(-0.05, True) == (0.6, False)
        return i * DT_MDL
    assert self.helper.start_on_green(-0.05, True) == (-0.05, True)
    return None

  def test_starts(self):
    t = self.wait()
    assert t is not None and 0.9 < t < 1.6

  def test_stays(self):
    for kwargs in ({"plan": 5.}, {"color": RED}, {"color": YELLOW}, {"color": NONE}, {"lead": (6., 0.)}, {"rightBlinker": True}, {"brakePressed": True},
                   {"long_active": False}, {"distance": 40.}, {"red": 0.}):
      self.start(green=True)
      assert self.wait(**kwargs) is None, kwargs

  def flicker(self, *colors):
    for color, seconds in colors:
      for _ in range(round(seconds / DT_MDL)):
        self.step(color=color, distance=4., v=0., accel=-0.05, plan=40.)
        assert not self.helper.starting, (color, seconds)

  def test_waits_out_the_next_lanes_green(self):
    # 16:19 on 29.12: red for the lane, green for the next one, and the car goes back and forth
    self.flicker((RED, 0.9), (GREEN, 0.6), (RED, 1.9), (GREEN, 0.3), (RED, 0.6), (GREEN, 0.3), (RED, 13.8), (GREEN, 0.8), (RED, 3.2), (GREEN, 2.0), (RED, 4.7))
    t = self.wait(red=0., seconds=6.)
    assert t is not None and 2.8 < t < 3.8  # the real one, a bit later

  def test_a_flicker_at_the_change_does_not_count(self):
    self.flicker((RED, 5.), (GREEN, 0.4), (RED, 0.1))  # 00:06:27 on 29.12
    t = self.wait(red=0.)
    assert t is not None and t < 1.6

  def test_yellow_before_red_is_a_real_light(self):
    self.flicker((RED, 5.), (GREEN, 0.5), (YELLOW, 1.), (RED, 5.))
    t = self.wait(red=0.)
    assert t is not None and t < 1.6

  def test_forgets_after_a_while_and_after_leaving(self):
    self.flicker((RED, 5.), (GREEN, 0.5), (RED, 31.))
    assert (self.wait(red=0.) or 9.) < 1.6
    self.start(green=True)
    self.flicker((RED, 5.), (GREEN, 0.5), (RED, 1.))
    for _ in range(40):
      self.step(color=NONE, distance=0., v=8.)
    assert (self.wait() or 9.) < 1.6

  def test_stops_again_when_the_way_closes(self):
    assert self.wait() is not None
    self.step(color=GREEN, distance=4., v=0.5, plan=5.)
    assert not self.helper.starting

  def test_model_takes_over(self):
    assert self.wait() is not None
    self.step(color=GREEN, distance=2., v=2.5, accel=1., plan=60.)
    assert not self.helper.starting

  def test_off_by_default(self):
    self.start()
    assert self.wait() is None
