"""
Each cart's key points, room cm: what things in the room are placed by. They are the points the
3D room draws as its Key points (static/room/carts.js `points`; test_keypoints.py checks both give
the same), so a setup can record where they were when it was saved, and a later change of the rig
survey that moves one shows (review.py).

  a cart with a tracked point   that point (the mic ring's yellow dot, the HATS mouth), where the cart faces
  the speaker cart              each speaker's front centre, "Speaker 1" … "Speaker 8" (speakers.py numbering)
  a table cart                  the table top: its reference point
  any other cart                none (the Dixie display centre only carries setup marks)

A cart's reference point comes from the axis values (an axis left out: where the axis table starts
it, as the 3D room does), its fixed coordinates and its choices' places.

Pure logic: no Flask, no I/O.
"""

from ..speakers import COUNT, position, stack_of

TABLE_TOP = 'table top'


def defaults(survey):
    """axis id -> the value an axis left out of a setup is taken at."""
    return {a.id: a.default for a in survey.axes()}


def reference(cart, room, values, start):
    """The cart's reference point, room cm. values / start: axis id -> value (start: defaults())."""
    p = {'x': room['x'] / 2, 'y': room['y'] / 2, 'z': 0.0}
    for axis, place in cart.fixed.items():
        p[axis] = place.at
    for a in cart.axes.values():
        if a.room_axis:
            p[a.room_axis] = float(values.get(a.id, start[a.id]))
    for c in cart.choices.values():
        for axis, place in c.at.get(values.get(c.id, start[c.id]), {}).items():
            p[axis] = place.at
    return p


def angle(cart, values, start):
    rot = next((a for a in cart.axes.values() if a.is_angle), None)
    return float(values.get(rot.id, start[rot.id])) if rot else 0.0


def speaker_columns(cart):
    """How far apart the two speaker columns are, cm: as far as the slider moves the array between
    its places (each brings one column to the middle). 0 without a slider."""
    xs = [place['x'].at for c in cart.choices.values() for place in c.at.values() if 'x' in place]
    return max(xs) - min(xs) if len(xs) > 1 else 0.0


def speaker_front(cart, ref, n):
    """Speaker n's front centre: odd numbers are the left column (nearer the left wall), 1-2 the top row."""
    row, column = position(n)
    half = speaker_columns(cart) / 2
    return {'x': ref['x'] + (half if column else -half),
            'y': ref['y'] - cart.offsets['speaker_front'][0],
            'z': ref['z'] + stack_of(cart).rows_above[row]}


def cart_points(cart, room, values, start):
    """name -> {x, y, z} of one cart's key points."""
    ref = reference(cart, room, values, start)
    if cart.tracked_point:
        return {cart.tracked_point.label: cart.tracked_point.at(ref, cart.heading(angle(cart, values, start)))}
    if cart.model == 'speakers':
        return {f'Speaker {n}': speaker_front(cart, ref, n) for n in range(1, COUNT + 1)}
    if cart.model == 'table':
        return {TABLE_TOP: ref}
    return {}


def key_points(survey, values):
    """cart id -> {name: [x, y, z]} (cm, 0.1) for the axis values (axis id -> value or option)."""
    start = defaults(survey)
    out = {}
    for cart in survey.carts.values():
        points = cart_points(cart, survey.room, values, start)
        if points:
            out[cart.id] = {name: [round(p[k], 1) for k in ('x', 'y', 'z')] for name, p in points.items()}
    return out

