from fractions import Fraction
from xml.etree import ElementTree as ET

import pytest

from sonqelra.core import N, Rest, Track, Score
from sonqelra.tablature import (GuitarConfig, TablatureSettings, TabPosition, TabConstraints,
                                TabEventRef, TabError, arrange_guitar, candidates)
from sonqelra.backends import sonqelra_to_musicxml
from sonqelra_lang import compile_source, SemanticError


def score(music, frets=22):
    return Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar',
                        tablature=TablatureSettings(GuitarConfig.standard(frets))),), 'Tab')


def test_candidates_and_manual_constraint():
    guitar = GuitarConfig.standard(12)
    for string, midi in enumerate(guitar.tuning, 1):
        assert TabPosition(string, 0) in candidates(midi, guitar)
    assert TabPosition(1, 12) in candidates(76, guitar)
    assert not candidates(77, guitar)
    s = score(N('E4', 1))
    result = arrange_guitar(s, constraints={TabEventRef(0, 0): TabConstraints(2, 5)})
    assert result.positions == (TabPosition(2, 5),)
    with pytest.raises(TabError, match='TAB_CONSTRAINT'):
        arrange_guitar(s, constraints={TabEventRef(0, 0): TabConstraints(1, 5)})


def test_overlap_and_range():
    result = arrange_guitar(score(N('E4', 2) | N('G4', 1)))
    assert result.positions[0].string != result.positions[1].string
    with pytest.raises(TabError, match='TAB_RANGE'):
        arrange_guitar(score(N('C1', 1)))


def test_xml_tie_and_stale_snapshot(tmp_path):
    s = score(Rest(Fraction(3)) + N('E4', 3))
    arrangement = arrange_guitar(s)
    path = tmp_path / 'tab.musicxml'
    sonqelra_to_musicxml(s, path, tablature={0: arrangement})
    root = ET.parse(path).getroot()
    assert root.findtext('.//clef/sign') == 'TAB'
    assert [(x.attrib['line'], x.findtext('tuning-step'), x.findtext('tuning-octave'))
            for x in root.findall('.//staff-tuning')] == [('6','E','4'),('5','B','3'),('4','G','3'),('3','D','3'),('2','A','2'),('1','E','2')]
    notes = root.findall('.//note[pitch]')
    assert len(notes) == 2
    assert [n.findtext('notations/technical/string') for n in notes] == ['1', '1']
    assert [n.findtext('notations/technical/fret') for n in notes] == ['0', '0']
    assert notes[0].find('notations/tied[@type="start"]') is not None
    assert notes[1].find('notations/tied[@type="stop"]') is not None
    with pytest.raises(TabError, match='TAB_STALE'):
        sonqelra_to_musicxml(score(N('F4', 1)), path, tablature={0: arrangement})


def test_dsl_tablature():
    text = '''score "Study" {
melody theme {
E4:1/4
}
track "Guitar" {
instrument "Acoustic Guitar (steel)"
tablature {
tuning standard
frets 12
capo 0
fingering auto
display tab
}
play theme
}
}'''
    result = compile_source(text)
    assert result.scores[0].score.tracks[0].tablature.guitar.frets == 12
    with pytest.raises(SemanticError, match='Duplicate frets'):
        compile_source(text.replace('frets 12', 'frets 12\nfrets 20'))
    with pytest.raises(SemanticError, match='Unsupported capo'):
        compile_source(text.replace('capo 0', 'capo 2'))


def test_shared_phase1_fixtures(tmp_path):
    import json
    from pathlib import Path
    fixture = json.loads((Path(__file__).parent / 'fixtures/tablature/phase1.json').read_text())
    assert fixture['contract_version'] == 2
    for case in fixture['cases']:
        s = compile_source(case['source'], filename='fixture.sonqelra').scores[0].score
        assert s.tracks[0].tablature.guitar.frets == case['frets']
        events = list(s.tracks[0].music.iter_events())
        assert [{'start': [e.start.numerator, e.start.denominator],
                 'duration': [e.duration.numerator, e.duration.denominator], 'midi': e.pitch.midi,
                 'velocity': e.velocity}
                for e in events] == case['events'], case['id']
        constraints = {TabEventRef(0, c['event']): TabConstraints(c.get('string'), c.get('fret'))
                       for c in case.get('constraints', [])}
        if case['status'] == 'error':
            with pytest.raises(TabError) as exc:
                arrange_guitar(s, constraints=constraints)
            assert (exc.value.code, exc.value.ref.event_index) == (case['code'], case['event_index'])
        else:
            result = arrange_guitar(s, constraints=constraints)
            assert [[p.string, p.fret] for p in result.positions] == case['positions'], case['id']
            assert result.cost == case['cost'], case['id']
            path = tmp_path / 'fixture.musicxml'
            sonqelra_to_musicxml(s, path, tablature={0: result})
            root = ET.parse(path).getroot()
            divisions = int(root.findtext('.//divisions'))
            xml_notes = []
            for measure in root.findall('.//part/measure'):
                for note in measure.findall('note'):
                    pitch = note.find('pitch')
                    duration = Fraction(int(note.findtext('duration')), divisions)
                    xml_notes.append({'measure': int(measure.get('number')),
                                      'pitch': None if pitch is None else [pitch.findtext('step'), int(pitch.findtext('alter', '0')), int(pitch.findtext('octave'))],
                                      'duration': [duration.numerator, duration.denominator],
                                      'voice': int(note.findtext('voice')), 'type': note.findtext('type'),
                                      'ties': [t.get('type') for t in note.findall('tie')],
                                      'string': None if pitch is None else int(note.findtext('notations/technical/string')),
                                      'fret': None if pitch is None else int(note.findtext('notations/technical/fret'))})
            assert xml_notes == case['xml_notes'], case['id']


def test_custom_music_snapshot_and_identity():
    from sonqelra.core import Event, Music, Pitch

    class OutOfOrder(Music):
        @property
        def duration(self):
            return Fraction(4)

        def iter_events(self):
            # Stable IDs follow expansion order, not chronological order.
            yield Event(Fraction(2), Fraction(1), Pitch.parse('E4'))
            yield Event(Fraction(0), Fraction(1), Pitch.parse('E4'))

    s = score(OutOfOrder())
    result = arrange_guitar(s, constraints={TabEventRef(0, 0): TabConstraints(2, 5),
                                           TabEventRef(0, 1): TabConstraints(1, 0)})
    assert result.positions == (TabPosition(2, 5), TabPosition(1, 0))
    assert result.cost == 5  # the positive rest resets movement cost
    assert result.status == 'success' and result.diagnostics == ()


def test_rest_only_export_and_invalid_events(tmp_path):
    s = score(Rest(4))
    result = arrange_guitar(s)
    assert result.events == result.positions == ()
    path = tmp_path / 'rest.musicxml'
    sonqelra_to_musicxml(s, path, tablature={0: result})
    assert ET.parse(path).find('.//note/rest') is not None
    from sonqelra.core import Event, Music, Pitch
    class Invalid(Music):
        duration = Fraction(1)
        def iter_events(self):
            yield Event(Fraction(-1), Fraction(1), Pitch.parse('E4'))
    with pytest.raises(TabError) as exc:
        arrange_guitar(score(Invalid()))
    assert exc.value.diagnostic.code == 'TAB_EVENT'
    assert exc.value.diagnostic.ref == TabEventRef(0, 0)


def test_dsl_error_locations_and_no_new_reserved_words():
    source = '''score "x" {
 let tablature = note(E4, 1)
 track "Guitar" {
  instrument "Acoustic Guitar (steel)"
  tablature {
   frets 0
  }
  play tablature
 }
}'''
    with pytest.raises(SemanticError) as exc:
        compile_source(source, filename='bad.sonqelra')
    assert (exc.value.span.filename, exc.value.span.start.line, exc.value.span.start.column) == ('bad.sonqelra', 6, 4)
    valid = source.replace('frets 0', 'frets 22')
    assert len(compile_source(valid).scores) == 1
    with pytest.raises(SemanticError, match='Percussion tracks'):
        compile_source(valid.replace('  tablature {', '  percussion true\n  tablature {'))


def test_shared_phase1_declaration_diagnostics():
    import json
    from pathlib import Path
    fixture = json.loads((Path(__file__).parent / 'fixtures/tablature/diagnostics.json').read_text())
    for case in fixture['cases']:
        with pytest.raises(SemanticError) as exc:
            compile_source(case['source'], filename='fixture.sonqelra')
        assert (exc.value.span.filename, exc.value.span.start.line, exc.value.span.start.column) == (
            'fixture.sonqelra', case['line'], case['column'])
        assert str(exc.value).endswith(case['message'])


def test_tablature_does_not_change_midi_playback(tmp_path):
    from sonqelra.backends import sonqelra_to_midi
    from mido import MidiFile
    from sonqelra.tablature import constrain
    music = N('E2', 1) + N('F#4', 1) + Rest(1) + N('G4', 2)
    annotated = constrain(N('E2', 1), string=6, fret=0) + constrain(N('F#4', 1), min_fret=2) + Rest(1) + N('G4', 2)
    plain = Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar'),), 'Playback')
    tab = score(annotated)
    plain_path, tab_path = tmp_path / 'plain.mid', tmp_path / 'tab.mid'
    sonqelra_to_midi(plain, plain_path)
    sonqelra_to_midi(tab, tab_path)
    def notes(path):
        return [(m.type, m.note, m.velocity, m.time) for track in MidiFile(path).tracks
                for m in track if m.type in ('note_on', 'note_off')]
    assert notes(plain_path) == notes(tab_path)
