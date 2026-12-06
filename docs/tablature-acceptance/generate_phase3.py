"""Generate phase-three MusicXML fixtures (requires no external engraver)."""
from pathlib import Path
from fractions import Fraction
from sonqelra.core import N, Score, Track
from sonqelra.backends import sonqelra_to_musicxml
from sonqelra.tablature import GuitarConfig, TablatureSettings, constrain

here = Path(__file__).resolve().parent
chord = constrain(N('E2', 1), string=6, fret=0) | constrain(N('C#4', 1), string=2, fret=0)
high = constrain(N('E5', 5), string=1, fret=10)
music = chord + high
for mode in ('tab', 'standard', 'standard_and_tab'):
    settings = TablatureSettings(GuitarConfig.drop_d(capo=2), display=mode)
    score = Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar', tablature=settings),), 'Phase 3')
    sonqelra_to_musicxml(score, here / f'phase3-{mode}.musicxml')

settings = TablatureSettings(GuitarConfig.drop_d(capo=2), display='standard_and_tab')
long_score = Score((Track(music.repeat(36), 'Acoustic Guitar (steel)', 'Guitar', tablature=settings),),
                   'Phase 3 Pagination')
sonqelra_to_musicxml(long_score, here / 'phase3-pagination.musicxml')

complex_music = (N('E4', Fraction(1, 3)) + N('F#4', Fraction(1, 3)) +
                 N('G4', Fraction(1, 3)) + N('A4', Fraction(5, 7)) + N('B4', Fraction(2, 7)))
complex_score = Score((Track(complex_music, 'Acoustic Guitar (steel)', 'Guitar',
                             tablature=TablatureSettings(display='standard_and_tab')),), 'Complex rhythm')
sonqelra_to_musicxml(complex_score, here / 'phase3-complex.musicxml')

polyphonic = N('E2', 5) | (N('E4', 1) + N('G4', 1))
polyphonic_score = Score((Track(polyphonic, 'Acoustic Guitar (steel)', 'Guitar',
                                tablature=TablatureSettings(display='standard_and_tab')),), 'Poly')
sonqelra_to_musicxml(polyphonic_score, here / 'phase3-polyphonic.musicxml')
