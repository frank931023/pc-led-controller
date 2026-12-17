"""
Is a setup still right for the rig as measured now? The rig survey can change after a setup was
saved (a cart's Settings in the 3D room, a new mcc/rig_survey.json), so every setup is checked
each time the setups are listed, never only once:

  refused     what Apply would refuse now wherever the carts are, for the same reasons (jobs.py):
              an axis that no longer exists, a value out of reach (check_targets); an axis not
              measured at both ends yet, Live does not move it (check_ready_for_rig); carts the
              setup sets that end out of order (ends_out_of_order). Homing, and the order on the
              way from where the carts are, depend on the rig at the time: Apply checks those
  moved       a key point (keypoints.py) more than MOVED_CM from where it was when the setup was
              saved: the setup keeps the carts' reference points, so a changed offset (the HATS
              mouth above its turntable, the speaker front) moves the point the test is about

A setup saved before key points were recorded has nothing to compare: only "refused" applies.

Pure logic: no Flask, no I/O.
"""

import math

from .jobs import RoomError, check_ready_for_rig, check_targets, ends_out_of_order
from .keypoints import key_points

MOVED_CM = 0.5


def refused(survey, values):
    """Why Apply would refuse these axis values now wherever the carts are ([]: none)."""
    by_id = {a.id: a for a in survey.axes()}
    try:
        wanted = check_targets(by_id, values)
    except RoomError as e:
        return e.problems                       # the other checks need valid targets
    try:
        check_ready_for_rig(by_id, wanted)
        problems = []
    except RoomError as e:
        problems = e.problems
    return problems + ends_out_of_order(survey, by_id, wanted)


def moved(survey, values, saved):
    """The key points that are elsewhere now than in `saved` (cart id -> {name: [x, y, z]})."""
    now = key_points(survey, values)
    out = []
    for cart_id, points in (saved or {}).items():
        for name, was in points.items():
            at = now.get(cart_id, {}).get(name)
            if at is None:
                continue
            cm = math.dist(at, was)
            if cm > MOVED_CM:
                out.append(f'{survey.carts[cart_id].label} · {name}: {cm:.1f} cm from where it was when saved '
                           f'(the rig survey changed), now ({", ".join(f"{v:g}" for v in at)}) cm')
    return out


def review(survey, setup):
    """Every problem of a setup on the rig as measured now ([]: none)."""
    values = setup.get('axes') or {}
    return refused(survey, values) + moved(survey, values, setup.get('key_points'))
