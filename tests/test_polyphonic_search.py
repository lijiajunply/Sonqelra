from sonqelra.core import N, Score, Track
from sonqelra.tablature import GuitarConfig, TablatureSettings, TabConstraints, TabEventRef
from sonqelra.tablature.polyphonic import arrange_polyphonic


def score(music):
    return Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar',
                        tablature=TablatureSettings(GuitarConfig.standard())),), 'Tab')


def test_sustained_note_blocks_string_and_same_pitch_stays_distinct():
    s = score(N('E4', 2) | N('E4', 1))
    result = arrange_polyphonic(s)
    assert result.status == 'success' and result.optimal
    assert len({p.string for p in result.arrangement.positions}) == 2
    locks = {TabEventRef(0, 0): TabConstraints(1, 0), TabEventRef(0, 1): TabConstraints(1, 0)}
    assert arrange_polyphonic(s, constraints=locks).status == 'no_solution'


def test_release_and_budget():
    s = score(N('E4', 1) + N('E4', 1))
    locks = {TabEventRef(0, 0): TabConstraints(1, 0), TabEventRef(0, 1): TabConstraints(1, 0)}
    assert arrange_polyphonic(s, constraints=locks).status == 'success'
    result = arrange_polyphonic(s, constraints=locks, max_expansions=1)
    assert result.status == 'budget_exhausted' and result.arrangement is None and not result.optimal
