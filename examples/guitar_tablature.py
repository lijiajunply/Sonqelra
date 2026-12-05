"""Generate a monophonic guitar TAB MusicXML file."""
from sonqelra.backends import sonqelra_to_musicxml
from sonqelra.core import N, Rest, Score, Track
from sonqelra.tablature import GuitarConfig, TablatureSettings, arrange_guitar

music = N('E4', 1) + N('F#4', 1) + N('G4', 1) + Rest(1) + N('E4', 2)
track = Track(music, 'Acoustic Guitar (steel)', 'Guitar',
              tablature=TablatureSettings(GuitarConfig.standard(frets=22)))
score = Score((track,), 'Guitar Study')
arrangement = arrange_guitar(score)
sonqelra_to_musicxml(score, 'guitar.musicxml', tablature={0: arrangement})
