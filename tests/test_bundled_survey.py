"""
The real mcc/rig_survey.json, whatever its numbers are: the rules every version of it must keep.
The other tests use a frozen copy (tests/rig_survey_sample.json), so re-measuring the rig changes
none of what they expect; these check that the real file is still something the code can use:

  - it is read without an error, and has the shape of the sample (the same carts, axes, choices,
    offsets): what the tests check on the sample holds for it
  - each axis goes through its own measurements; Home, the travel and every offset that points to a
    wall are inside the room
  - the file is laid out as the 3D room's Settings write it (format_survey), so a save there shows
    in git diff as only the numbers that changed
  - the shipped example setups only use axes and options it has
"""
import json
import os

import pytest

from helpers import SAMPLE_SURVEY
from mcc.room.survey import SURVEY_FILE, format_survey, load_survey

LIBRARY = os.path.join(os.path.dirname(SURVEY_FILE), 'setup_library')


@pytest.fixture(scope='module')
def real():
    return load_survey(SURVEY_FILE)


@pytest.fixture(scope='module')
def sample():
    return load_survey(SAMPLE_SURVEY)


def shape(survey):
    """What the code relies on, without the numbers."""
    return {cid: {'device': c.device, 'model': c.model, 'tracked': c.tracked_point is not None,
                  'fixed': sorted(c.fixed), 'offsets': sorted(c.offsets),
                  'axes': {n: (a.ch, a.room_axis, a.home) for n, a in c.axes.items()},
                  'choices': {n: (ch.ch, dict(ch.options), dict(ch.by)) for n, ch in c.choices.items()}}
            for cid, c in survey.carts.items()}


def test_it_has_the_shape_the_tests_check(real, sample):
    assert shape(real) == shape(sample)
    assert [r['kind'] for r in real.rules] == [r['kind'] for r in sample.rules]


def test_each_axis_goes_through_its_measurements(real):
    for cart in real.carts.values():
        for a in cart.axes.values():
            for p in a.points:
                assert a.to_room(p.fw) == pytest.approx(p.at, abs=1e-6), f'{a.id} at {p.fw}'


def test_home_and_the_travel_are_inside_the_room(real):
    for ax in real.axes():
        if ax.unit != 'cm':
            continue
        room_axis = real.axis(ax.id).room_axis
        assert 0 <= ax.min <= ax.default <= ax.max <= real.room[room_axis], ax.id


def test_every_offset_pointing_to_a_wall_ends_inside_the_room(real):
    for cart in real.carts.values():
        assert cart.offsets_beyond_walls(real.room) == [], cart.id


def test_it_is_laid_out_as_a_save_writes_it():
    with open(SURVEY_FILE, encoding='utf-8') as f:
        text = f.read()
    assert format_survey(json.loads(text)) == text


def test_the_examples_only_use_what_it_has(real):
    axes = {a.id: a for a in real.axes()}
    for name in sorted(os.listdir(LIBRARY)):
        with open(os.path.join(LIBRARY, name), encoding='utf-8') as f:
            setup = json.load(f)
        for aid, value in setup['axes'].items():
            assert aid in axes, f'{name}: {aid}'
            if axes[aid].unit == 'choice':
                assert value in axes[aid].options, f'{name}: {aid} = {value}'
