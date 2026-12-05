"""Regenerate the phase-one MusicXML acceptance score from the repository root."""
from pathlib import Path
from fractions import Fraction

from sonqelra.backends import sonqelra_to_musicxml
from sonqelra.core import N, Rest, Score, Sequence, Track
from sonqelra.tablature import (GuitarConfig, TabConstraints, TabEventRef,
                                TablatureSettings, arrange_guitar)

music = Sequence(tuple([N(p, 1) for p in ('E2', 'A2', 'D3', 'G3', 'B3', 'E4')]
                       + [Rest(1), N('E4', 3), N('E5', Fraction(1, 2)), N('G5', Fraction(1, 4)), Rest(Fraction(1, 4)), N('E4', 1)]))
track = Track(music, 'Acoustic Guitar (steel)', 'Guitar',
              tablature=TablatureSettings(GuitarConfig.standard()))
score = Score((track,), 'Guitar TAB acceptance')
locks = {TabEventRef(0, i): TabConstraints(string, 0)
         for i, string in enumerate((6, 5, 4, 3, 2, 1))}
locks[TabEventRef(0, 6)] = TabConstraints(1, 0)
locks[TabEventRef(0, 7)] = TabConstraints(1, 12)
locks[TabEventRef(0, 8)] = TabConstraints(1, 15)
locks[TabEventRef(0, 9)] = TabConstraints(1, 0)
arrangement = arrange_guitar(score, constraints=locks)
sonqelra_to_musicxml(score, Path(__file__).with_name('phase1.musicxml'),
                     tablature={0: arrangement})
