import itertools
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.common.parameterized import parameterized_class

from openpilot.cereal import log

from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import get_safe_obstacle_distance, get_stopped_equivalence_factor, get_T_FOLLOW
from openpilot.selfdrive.test.longitudinal_maneuvers.maneuver import Maneuver


def desired_follow_distance(v_ego, v_lead, t_follow=None):
  if t_follow is None:
    t_follow = get_T_FOLLOW()
  return get_safe_obstacle_distance(v_ego, t_follow) - get_stopped_equivalence_factor(v_lead)

def run_following_distance_simulation(v_lead, t_end=100.0, personality=0):
  man = Maneuver(
    '',
    duration=t_end,
    initial_speed=float(v_lead),
    lead_relevancy=True,
    initial_distance_lead=100,
    speed_lead_values=[v_lead],
    breakpoints=[0.],
    personality=personality,
  )
  valid, output = man.evaluate()
  assert valid
  return output[-1,2] - output[-1,1]


@parameterized_class(("personality", "speed"), itertools.product(
                      [log.LongitudinalPersonality.relaxed, # personality
                       log.LongitudinalPersonality.standard,
                       log.LongitudinalPersonality.aggressive],
                      [0,10,35])) # speed
class TestFollowingDistance(OpenpilotTestCase):
  personality: int
  speed: int

  def test_following_distance(self):
    v_lead = float(self.speed)
    simulation_steady_state = run_following_distance_simulation(v_lead, personality=self.personality)
    correct_steady_state = desired_follow_distance(v_lead, v_lead, get_T_FOLLOW(self.personality))
    abs_err_margin = 0.5 if v_lead > 0.0 else 1.15
    self.assertAlmostEqual(simulation_steady_state, correct_steady_state,
                           delta=0.2 * correct_steady_state + abs_err_margin)


class TestCloserFollowing(OpenpilotTestCase):
  def test_closer_only_with_aggressive(self):
    speed, aggressive, standard = 25., log.LongitudinalPersonality.aggressive, log.LongitudinalPersonality.standard
    before = [run_following_distance_simulation(speed, personality=p) for p in (aggressive, standard)]
    Params().put_bool("CloserFollowing", True, block=True)
    after = [run_following_distance_simulation(speed, personality=p) for p in (aggressive, standard)]
    self.assertAlmostEqual(before[0] - after[0], 0.25 * speed, delta=1.5)
    self.assertAlmostEqual(before[1], after[1], delta=0.1)

  def test_lead_brakes_hard(self):
    Params().put_bool("CloserFollowing", True, block=True)
    for speed in (10., 20., 30.):
      for brake in (3., 5.):
        man = Maneuver('', duration=20., initial_speed=speed, lead_relevancy=True, initial_distance_lead=speed + 6.,
                       speed_lead_values=[speed, speed, 0.], breakpoints=[0., 4., 4. + speed / brake], personality=log.LongitudinalPersonality.aggressive)
        valid, output = man.evaluate()
        assert valid, (speed, brake)
        assert min(output[:, 2] - output[:, 1]) > 1.5, (speed, brake, min(output[:, 2] - output[:, 1]))
