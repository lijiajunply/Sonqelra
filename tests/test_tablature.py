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


def test_arrangement_from_another_tuning_or_capo_is_stale(tmp_path):
    original = score(N('E4', 1))
    cached = arrange_guitar(original)
    for guitar in (GuitarConfig.drop_d(), GuitarConfig.standard(capo=2)):
        changed = Score((Track(N('E4', 1), 'Acoustic Guitar (steel)', 'Guitar',
                               tablature=TablatureSettings(guitar)),), 'Tab')
        with pytest.raises(TabError, match='TAB_STALE'):
            sonqelra_to_musicxml(changed, tmp_path / 'stale.musicxml', tablature={0: cached})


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
    assert compile_source(text.replace('capo 0', 'capo 2')).scores[0].score.tracks[0].tablature.guitar.capo == 2
    with pytest.raises(SemanticError, match='capo must be within'):
        compile_source(text.replace('capo 0', 'capo 13'))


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
        if case.get('message_contains'):
            assert case['message'] in str(exc.value)
        else:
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


def test_custom_tuning_and_capo_candidates():
    from sonqelra.tablature.candidates import candidates
    from sonqelra.tablature import GuitarConfig, TabPosition, TablatureSettings

    guitar = GuitarConfig(frets=12, tuning=[40, 64, 55, 50, 45, 38], capo=2)
    assert guitar.tuning == (40, 64, 55, 50, 45, 38)
    assert TabPosition(1, 0) in candidates(42, guitar)
    assert TabPosition(2, 10) in candidates(76, guitar)
    assert TabPosition(2, 11) not in candidates(77, guitar)
    assert TabPosition(6, 0) in candidates(40, GuitarConfig.drop_d(capo=2))
    with pytest.raises(ValueError):
        GuitarConfig(tuning=(40, 45))
    with pytest.raises(ValueError):
        GuitarConfig(frets=12, capo=13)
    with pytest.raises(ValueError):
        TablatureSettings(guitar, max_fret=11)


def test_dsl_drop_d_and_capo():
    source = '''score "Guitar" {
 track guitar {
 instrument "Acoustic Guitar (steel)"
 tablature {
 tuning drop_d
 capo 2
 frets 12
 }
 play note(E2, 1)
 }
}'''
    guitar = compile_source(source).scores[0].score.tracks[0].tablature.guitar
    assert guitar == GuitarConfig.drop_d(12, 2)


def test_dsl_custom_tuning_preserves_string_order():
    source = '''score "Guitar" {
 track guitar {
 instrument "Acoustic Guitar (steel)"
 tablature {
 tuning [E2, E4, G3, D3, A2, D2]
 capo 2
 }
 play note(E2, 1)
 }
}'''
    guitar = compile_source(source).scores[0].score.tracks[0].tablature.guitar
    assert guitar.tuning == (40, 64, 55, 50, 45, 38)
    with pytest.raises(SemanticError, match='six pitches'):
        compile_source(source.replace('E2, E4, G3, D3, A2, D2', 'E2, E4'))
    with pytest.raises(SemanticError):
        compile_source(source.replace('E2, E4', 'C10, E4'))


def test_musicxml_tuning_capo_and_fingering_roundtrip(tmp_path):
    from sonqelra.backends import musicxml_to_sonqelra
    from sonqelra.tablature import constrain

    tuning = (40, 64, 55, 50, 45, 38)
    music = constrain(N('E2', 1), string=6, fret=0)
    original = Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar',
                            tablature=TablatureSettings(GuitarConfig(22, tuning, 2))),), 'Crossed')
    path = tmp_path / 'crossed.musicxml'
    sonqelra_to_musicxml(original, path)
    imported = musicxml_to_sonqelra(path)
    assert imported.tracks[0].tablature.guitar == GuitarConfig(22, tuning, 2)
    assert arrange_guitar(imported).positions == (TabPosition(6, 0),)
    sonqelra_to_musicxml(imported, path)
    root = ET.parse(path)
    assert root.findtext('.//staff-details/capo') == '2'
    assert root.findtext('.//technical/string') == '6'
    assert root.findtext('.//technical/fret') == '0'


def test_dual_staff_roundtrip_and_ambiguous_pair(tmp_path):
    from sonqelra.backends import musicxml_to_sonqelra
    from sonqelra.tablature import constrain
    music = constrain(N('E4', 5), string=1, fret=0)
    settings = TablatureSettings(GuitarConfig.standard(), display='standard_and_tab')
    source = Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar', tablature=settings),), 'Dual')
    path = tmp_path / 'dual.musicxml'
    sonqelra_to_musicxml(source, path)
    xml = ET.parse(path)
    assert xml.findtext('.//staff-type') == 'alternate'
    assert xml.findtext('.//transpose/octave-change') == '-1'
    pitched = xml.findall('.//note[pitch]')
    assert [(n.findtext('staff'), n.findtext('pitch/octave')) for n in pitched] == [
        ('1', '5'), ('2', '4'), ('1', '5'), ('2', '4')]
    imported = musicxml_to_sonqelra(path)
    assert [e.pitch.midi for e in imported.tracks[0].music.iter_events()] == [64]
    assert imported.tracks[0].tablature.display == 'standard_and_tab'
    assert arrange_guitar(imported).positions == (TabPosition(1, 0),)
    pitched[0].find('pitch/step').text = 'F'
    xml.write(path)
    with pytest.raises(ValueError, match='association'):
        musicxml_to_sonqelra(path)


def test_standard_guitar_staff_writes_octave_transposition(tmp_path):
    from sonqelra.backends import musicxml_to_sonqelra
    settings = TablatureSettings(display='standard')
    source = Score((Track(N('E4', 1), 'Acoustic Guitar (steel)', 'Guitar', tablature=settings),), 'Standard')
    path = tmp_path / 'standard.musicxml'
    sonqelra_to_musicxml(source, path)
    xml = ET.parse(path)
    assert xml.findtext('.//clef/sign') == 'G'
    assert xml.findtext('.//note/pitch/octave') == '5'
    assert xml.findtext('.//transpose/octave-change') == '-1'
    assert next(musicxml_to_sonqelra(path).tracks[0].music.iter_events()).pitch.midi == 64


def test_dual_staff_sustained_bass_polyphony_roundtrip(tmp_path):
    from sonqelra.backends import musicxml_to_sonqelra
    music = N('E2', 5) | (N('E4', 1) + N('G4', 1))
    source = Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar',
                          tablature=TablatureSettings(display='standard_and_tab')),), 'Poly')
    arrangement = arrange_guitar(source)
    path = tmp_path / 'poly-dual.musicxml'
    sonqelra_to_musicxml(source, path)
    root = ET.parse(path)
    assert {n.findtext('voice') for n in root.findall('.//note[pitch]')} == {'1', '2', '3', '4'}
    imported = musicxml_to_sonqelra(path)
    assert imported.tracks[0].music.duration == source.tracks[0].music.duration
    events = lambda s: sorted((e.start, e.duration, e.pitch.midi) for e in s.tracks[0].music.iter_events())
    assert events(imported) == events(source)
    def positioned(result):
        return sorted((e.start, e.duration, e.pitch.midi, p.string, p.fret)
                      for e, p in zip(result.events, result.positions))
    assert positioned(arrange_guitar(imported)) == positioned(arrangement)


def test_explicit_shift_cost_changes_arrangement_and_dsl():
    music = N('A2', 1) + N('C3', 1)
    def solve(weight):
        s = Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar',
                         tablature=TablatureSettings(shift_cost=weight)),), 'Shift')
        return arrange_guitar(s)
    assert solve(0).positions == (TabPosition(5, 0), TabPosition(5, 3))
    assert solve(10).positions == (TabPosition(6, 5), TabPosition(5, 3))
    with pytest.raises(ValueError, match='shift_cost'):
        TablatureSettings(shift_cost=-1)
    source = '''score "G" {
 track guitar {
 instrument "Acoustic Guitar (steel)"
 tablature { shift_cost 10 }
 play note(A2, 1) + note(C3, 1)
 }
}'''
    compiled = compile_source(source).scores[0].score
    assert compiled.tracks[0].tablature.shift_cost == 10
    assert arrange_guitar(compiled).positions == solve(10).positions
    with pytest.raises(SemanticError, match='shift_cost'):
        compile_source(source.replace('shift_cost 10', 'shift_cost -1'))


def test_triplet_duration_uses_readable_eighth_note(tmp_path):
    path = tmp_path / 'triplet.musicxml'
    sonqelra_to_musicxml(score(N('E4', Fraction(1, 3))), path)
    note = ET.parse(path).find('.//note[pitch]')
    assert note.findtext('type') == 'eighth'
    assert note.findtext('time-modification/actual-notes') == '3'
    assert note.findtext('time-modification/normal-notes') == '2'
