"""
The firmware axes (mcc/room/axes.py CHANNELS), as the carts' command list defines them:
which command is sent, unit conversion, the firmware's own limits, recognising commands
sent by hand, and what each one tells us about where an axis is.
"""
import pytest

from mcc.room import Axis, RoomState, SurveyError, parse_survey
from mcc.room.axes import CHANNELS, MOVE_KEYS, parse_command


def axis(ch, low, high, scale=10.0, origin=None, unit='cm'):
    """An axis in room cm (or degrees) with `scale` firmware units per cm, firmware 0 at `origin`
    (default: low, as a rail that homes at its minimum)."""
    origin = low if origin is None else origin
    home = 0 if CHANNELS[ch].home else None
    return Axis(f'test.{ch}', 'test', 'pi-01', ch, ch, 'deg' if ch == 'R' else unit, low, high,
                scale=scale, origin=origin, home_fw=home)


# ════════════════════════════════════════════════════════════════════════════
#  Commands sent for each channel
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize('ch, low, high, scale, origin, target, command, home', [
    ('SX', 30, 311, 10, 30, 55, 'SXMA,250', 'SXH'),          # mm from the home switch
    ('SY', 105, 397, 10, 105, 105, 'SYMA,0', 'SYH'),         # the home end itself is 0 mm
    ('SZ', 47, 135, 10, 47, 135, 'SZMA,880', 'SZH'),
    ('R', -180, 180, 1, 0, -90, 'RM,-90', 'RH'),             # degrees as they are
    ('E', 26, 125, 1, -56, 64, 'ESP,120', None),             # centimetres of the elevator, nothing to home
    ('T', 72, 77, 10, 0, 75, 'TO,750', 'TH'),                # millimetres of the lift
])
def test_every_channel_sends_the_firmwares_own_command(ch, low, high, scale, origin, target, command, home):
    ax = axis(ch, low, high, scale, origin)
    assert ax.move_command(target) == command
    assert ax.to_room(int(command.split(',')[1])) == pytest.approx(target)
    assert ax.needs_home == (home is not None)
    if home:
        assert ax.home_command == home


def test_acqua_keys_are_the_absolute_move_commands():
    assert MOVE_KEYS == {'SXMA': 'SX', 'SYMA': 'SY', 'SZMA': 'SZ', 'RM': 'R', 'ESP': 'E', 'TO': 'T'}


def test_rounding_to_the_firmwares_whole_units():
    assert axis('E', 80, 190, 1, 0).move_command(123.4) == 'ESP,123'      # 1 cm steps
    assert axis('SX', 0, 100).move_command(0.04) == 'SXMA,0'
    assert axis('R', -180, 180, 1, 0).move_command(10.6) == 'RM,11'


def test_a_rail_that_homes_at_its_far_end_counts_the_other_way():
    ax = axis('SY', 55, 452, scale=-10, origin=452)                 # firmware 0 at 452 cm
    assert ax.move_command(452) == 'SYMA,0' and ax.move_command(400) == 'SYMA,520'


def test_a_choice_sends_its_options_own_command():
    table = Axis('t.table', 't', 'pi-01', 'T', 'Table', 'choice',
                 options={'folded': 'TF', 'open': None}, by={'open': 't.top'})
    assert table.move_command('folded') == 'TF' and table.move_command('open') is None
    assert (table.option_after('TF'), table.option_after('TO'), table.option_after('TH')) == ('folded', 'open', None)
    assert not table.needs_home and table.move_key is None             # folding needs no homing
    camera = Axis('d.camera', 'd', 'pi-01', 'R', 'Camera', 'choice', options={'top': 'RT', 'bottom': 'RB'})
    assert camera.needs_home and camera.option_after('RB') == 'bottom'  # fixed positions of the rotation


# ════════════════════════════════════════════════════════════════════════════
#  Travel and the firmware's own limits
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize('ch, low, high, scale, origin, travel', [
    ('SY', 50, 150, 10, 50, (0, 1000)),
    ('E', 80, 190, 1, 0, (82, 182)),          # the firmware's limits cut a wider range
    ('E', 90, 100, 1, 0, (90, 100)),          # a narrower range stays as it is
    ('E', 82.5, 100, 1, 0, (83, 100)),        # 82.5 cm is not a whole cm: the first one inside
    ('T', 70, 80, 10, 0, (725, 775)),
    ('R', -180, 180, 1, 0, (-180, 180)),
    ('R', -90.5, 90.5, 1, 0, (-90, 90)),
])
def test_device_travel(ch, low, high, scale, origin, travel):
    assert axis(ch, low, high, scale, origin).device_travel() == travel


@pytest.mark.parametrize('ch, value, refused', [
    ('E', 82, False), ('E', 182, False), ('E', 81, True), ('E', 183, True),
    ('T', 725, False), ('T', 775, False), ('T', 724, True), ('T', 776, True),
    ('R', -180, False), ('R', 180, False), ('R', -181, True), ('R', 181, True),
    ('SX', 99999, False),                     # rails: only the measured travel limits them
])
def test_firmware_limits_at_and_just_past_the_edges(ch, value, refused):
    assert bool(axis(ch, 0, 200).firmware_limits_problem(value)) == refused


def test_firmware_limit_message_names_the_command_and_unit():
    assert axis('E', 80, 190, 1, 0).firmware_limits_problem(81) == 'ESP accepts 82 … 182 cm, not 81'


def _survey(ch, points):
    return {'room': {'x': 300, 'y': 500, 'z': 230},
            'motion': {'speed': {ch: 1}, 'choice_seconds': 1},
            'carts': {'c': {'device': 'pi-01', 'axes': {'z': {'ch': ch, 'points': points}}}}}


@pytest.mark.parametrize('ch, fw, message', [
    ('T', (100, 500), 'outside what TO accepts (725 … 775 mm)'),
    ('E', (200, 300), 'outside what ESP accepts (82 … 182 cm)'),
])
def test_a_measured_travel_the_firmware_could_never_follow_is_rejected(ch, fw, message):
    points = [{'fw': fw[0], 'from': 'floor', 'cm': 50}, {'fw': fw[1], 'from': 'floor', 'cm': 90}]
    with pytest.raises(SurveyError, match=message.replace('(', r'\(').replace(')', r'\)')):
        parse_survey(_survey(ch, points))


def test_a_travel_overlapping_the_firmware_limits_is_fine():
    survey = parse_survey(_survey('E', [{'fw': 70, 'from': 'floor', 'cm': 14}, {'fw': 190, 'from': 'floor', 'cm': 134}]))
    (ax,) = survey.axes()
    assert ax.device_travel() == (82, 182)


def test_home_position_stays_inside_the_travel():
    assert axis('SY', 50, 150).home_position == 50                # rails: home switch at the measured end
    assert axis('R', -180, 180, 1, 0).home_position == 0


# ════════════════════════════════════════════════════════════════════════════
#  Recognising commands (also those sent by hand from the Devices page)
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize('command, parsed', [
    ('SXMA,500', ('move', 'SX', 500)),
    ('SYMA, 500', ('move', 'SY', 500)),               # the command list writes "SYMA, position"
    ('SZMA,-5', ('move', 'SZ', -5)),
    ('SXMR,-20', ('move_by', 'SX', -20)),
    ('RM,-180', ('move', 'R', -180)),
    ('ESP,120', ('move', 'E', 120)),
    ('TO,750', ('move', 'T', 750)),
    ('SXH', ('home', 'SX', None)), ('RH', ('home', 'R', None)), ('TH', ('home', 'T', None)),
    ('SZC', ('calibrate', 'SZ', None)), ('TC', ('calibrate', 'T', None)),
    ('TF', ('forget', 'T', None)),
    (' SXH ', ('home', 'SX', None)),
])
def test_commands_that_change_what_we_know(command, parsed):
    assert parse_command(command) == parsed


@pytest.mark.parametrize('command', [
    'SXMR',             # camera cart: right cameras to the centre, not a relative move
    'SXML', 'RT', 'RB', # two-position mechanisms
    'SXP', 'EGP', 'TP', 'ERC', '?',     # queries
    'SXMA',             # a move without a value
    'SXH,5',            # a home with one
    'SXMA,abc', 'SXMA,1.5', 'sxma,5', 'SXM,500', 'TM,10', '', 'EWC,R',
])
def test_commands_that_change_nothing_we_track(command):
    assert parse_command(command) is None


def test_every_channel_command_is_recognised():
    for ch, c in CHANNELS.items():
        assert parse_command(f'{c.move},1')[:2] == ('move', ch)
        if c.home:
            assert parse_command(c.home)[:2] == ('home', ch)


# ════════════════════════════════════════════════════════════════════════════
#  What each command tells us about the position (RoomState.observe)
# ════════════════════════════════════════════════════════════════════════════

ANSWERED_OK = {'arduino_result': 'OK', 'arduino_response': ['OK'], 'arduino_session': 's1'}


@pytest.fixture
def state(tmp_path):
    return RoomState(str(tmp_path / 'room_state.json'))


def sent(state, *commands, failed=False):
    for command in commands:
        state.observe('pi-01', command, ANSWERED_OK, failed=failed)


def test_relative_move_after_homing_adds_up(state):
    sent(state, 'SXH', 'SXMA,500', 'SXMR,-20', 'SXMR,5')
    assert state.position('pi-01', 'SX') == 485


def test_relative_move_before_homing_stays_unknown(state):
    sent(state, 'SXMR,100')
    assert state.position('pi-01', 'SX') is None


def test_failed_relative_move_makes_the_position_unknown(state):
    sent(state, 'SXH', 'SXMA,500')
    sent(state, 'SXMR,9999', failed=True)
    assert state.position('pi-01', 'SX') is None


def test_camera_cart_slider_buttons_do_not_touch_the_rail_position(state):
    sent(state, 'SXH', 'SXMA,300', 'SXMR', 'SXML')
    assert state.position('pi-01', 'SX') == 300


def test_elevator_position_is_known_without_homing(state):
    sent(state, 'ESP,120')
    assert state.position('pi-01', 'E') == 120


def test_table_needs_homing_and_folding_forgets_its_height(state):
    sent(state, 'TO,750')
    assert state.position('pi-01', 'T') is None                     # not homed yet
    sent(state, 'TH', 'TO,750')
    assert state.homed('pi-01', 'T') and state.position('pi-01', 'T') == 750
    sent(state, 'TF')
    assert state.position('pi-01', 'T') is None and state.homed('pi-01', 'T')


def test_queries_change_nothing(state):
    sent(state, 'SXH', 'SXMA,500', 'SXP', 'EGP', 'TP', 'ERC')
    assert state.position('pi-01', 'SX') == 500
