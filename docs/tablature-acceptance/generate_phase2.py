"""Generate a second-stage chord, sustained-bass, rhythm and tie sample."""
from pathlib import Path

from sonqelra.backends import sonqelra_to_musicxml
from sonqelra.core import N, Rest, Score, Track
from sonqelra.tablature import TablatureSettings, constrain

chord = N('E3', 1) | N('G3', 1) | N('B3', 1)
bass = constrain(N('E2', 4), string=6, fret=0)
melody = N('E4', 1) + N('F4', 1) + Rest(1) + N('G4', 1)
sustained = constrain(N('E5', 5), string=1, fret=12) | N('B4', 5)
music = chord + (bass | melody) + sustained
score = Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar',
                     tablature=TablatureSettings()),), 'Guitar polyphony acceptance')
sonqelra_to_musicxml(score, Path(__file__).with_name('phase2.musicxml'))
