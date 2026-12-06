"""Arrange a sustained bass and a constrained melody, then export TAB."""
from sonqelra.backends import sonqelra_to_musicxml
from sonqelra.core import N, Score, Track
from sonqelra.tablature import TablatureSettings, arrange_polyphonic, constrain

bass = constrain(N('E2', 4), string=6, fret=0)
phrase = constrain(N('E4', 1) + N('F4', 1), string=2, min_fret=5, max_fret=6)
score = Score((Track(bass | phrase.repeat(2), 'Acoustic Guitar (steel)', 'Guitar',
                     tablature=TablatureSettings(preferred_fret=5)),), 'Guitar polyphony')
result = arrange_polyphonic(score, max_expansions=100000, max_states=200)
if result.arrangement is None:
    raise RuntimeError(f'Guitar search did not produce a solution: {result.status}')
print(f'Optimal: {result.optimal}; expansions: {result.expansions}')
sonqelra_to_musicxml(score, 'guitar-polyphonic.musicxml', tablature={0: result.arrangement})
