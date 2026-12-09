"""
The firmware axes (mcc/room/axes.py CHANNELS), as the carts' command list defines them:
which command is sent, unit conversion, the firmware's own limits, recognising commands
sent by hand, and what each one tells us about where an axis is.
"""
import pytest

from mcc.room import Axis, RoomConfigError, RoomState, parse_axes
from mcc.room.axes import CHANNELS, MOVE_KEYS, parse_command


def axis(ch, low, high, unit='m', device='pi-01'):
    return Axis(f'test.{ch}', device, ch, low, high, unit, ch, 1.0, low)


# ════════════════════════════════════════════════════════════════════════════
#  Commands sent for each channel
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize('ch, low, high, unit, target, command, home', [
    ('SX', -1.0, 1.0, 'm', 0.25, 'SXMA,1250', 'SXH'),       # mm from the home switch (= min)
    ('SY', 0.5, 1.5, 'm', 0.5, 'SYMA,0', 'SYH'),            # min itself is 0 mm
    ('SZ', 0.0, 2.0, 'm', 2.0, 'SZMA,2000', 'SZH'),
    ('R', -180, 180, 'deg', -90, 'RM,-90', 'RH'),           # degrees as they are
    ('E', 0.8, 1.9, 'm', 1.2, 'ESP,120', None),             # absolute centimetres, nothing to home
    ('T', 0.7, 0.8, 'm', 0.75, 'TO,750', 'TH'),             # absolute millimetres
])
def test_every_channel_sends_the_firmwares_own_command(ch, low, high, unit, target, command, home):
    ax = axis(ch, low, high, unit)
    assert ax.move_command(target) == command
    assert ax.to_room(int(command.split(',')[1])) == pytest.approx(target)
    assert ax.needs_home == (home is not None)
    if home:
        assert ax.home_command == home


def test_acqua_keys_are_the_absolute_move_commands():
    assert MOVE_KEYS == {'SXMA': 'SX', 'SYMA': 'SY', 'SZMA': 'SZ', 'RM': 'R', 'ESP': 'E', 'TO': 'T'}


def test_rounding_to_the_firmwares_whole_units():
    assert axis('E', 0.8, 1.9).move_command(1.234) == 'ESP,123'      # 1 cm steps
    assert axis('SX', 0.0, 1.0).move_command(0.0004) == 'SXMA,0'
    assert axis('R', -180, 180, 'deg').move_command(10.6) == 'RM,11'


def test_unwired_axis_says_so_instead_of_a_command():
    ax = Axis('c.x', None, None, 0.0, 1.0, 'm', 'C', 1.0, 0.0)
    assert ax.move_command(0.5) == '(not wired: 500)' and not ax.needs_home


# ════════════════════════════════════════════════════════════════════════════
#  Travel and the firmware's own limits
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize('ch, low, high, unit, travel', [
    ('SY', 0.5, 1.5, 'm', (0, 1000)),
    ('E', 0.8, 1.9, 'm', (82, 182)),          # the firmware's limits cut a wider 3D range
    ('E', 0.9, 1.0, 'm', (90, 100)),          # a narrower range stays as it is
    ('E', 0.825, 1.0, 'm', (83, 100)),        # 82.5 cm is not a whole cm: the first one inside
    ('T', 0.7, 0.8, 'm', (725, 775)),
    ('R', -180, 180, 'deg', (-180, 180)),
    ('R', -90.5, 90.5, 'deg', (-90, 90)),
])
def test_device_travel(ch, low, high, unit, travel):
    assert axis(ch, low, high, unit).device_travel() == travel


@pytest.mark.parametrize('ch, value, refused', [
    ('E', 82, False), ('E', 182, False), ('E', 81, True), ('E', 183, True),
    ('T', 725, False), ('T', 775, False), ('T', 724, True), ('T', 776, True),
    ('R', -180, False), ('R', 180, False), ('R', -181, True), ('R', 181, True),
    ('SX', 99999, False),                     # rails: only the calibrated travel limits them
])
def test_firmware_limits_at_and_just_past_the_edges(ch, value, refused):
    ax = axis(ch, -200, 200, 'deg') if ch == 'R' else axis(ch, 0.0, 2.0)
    assert bool(ax.firmware_limits_problem(value)) == refused


def test_firmware_limit_message_names_the_command_and_unit():
    assert axis('E', 0.8, 1.9).firmware_limits_problem(81) == 'ESP accepts 82 … 182 cm, not 81'


@pytest.mark.parametrize('row, message', [
    ({'ch': 'E', 'unit': 'deg', 'min': 0, 'max': 1}, 'ch E (Camera elevator) needs unit m'),
    ({'ch': 'R', 'unit': 'm', 'min': 0, 'max': 1}, 'ch R (Rotation) needs unit deg'),
    ({'ch': 'T', 'unit': 'm', 'min': 0.1, 'max': 0.5}, 'outside what TO accepts (725 … 775 mm)'),
    ({'ch': 'E', 'unit': 'm', 'min': 2.0, 'max': 3.0}, 'outside what ESP accepts (82 … 182 cm)'),
    ({'ch': 'TM', 'unit': 'deg', 'min': -15, 'max': 35}, 'ch must be one of SX, SY, SZ, R, E, T'),   # old tilt
])
def test_rows_the_firmware_could_never_follow_are_rejected(row, message):
    with pytest.raises(RoomConfigError, match=message.replace('(', r'\(').replace(')', r'\)')):
        parse_axes({'axes': [{'id': 'x', 'device': 'pi-01', **row}]})


def test_a_range_overlapping_the_firmware_limits_is_fine():
    (ax,) = parse_axes({'axes': [{'id': 'x', 'device': 'pi-01', 'ch': 'E', 'unit': 'm', 'min': 0.7, 'max': 1.9}]})
    assert ax.device_travel() == (82, 182)


def test_home_position_stays_inside_the_travel():
    assert axis('SY', 0.5, 1.5).home_position == 0.5              # rails: home switch = min
    assert axis('R', -180, 180, 'deg').home_position == 0
    assert axis('T', 0.725, 0.775).home_position == 0.725         # firmware 0 is below the travel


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
