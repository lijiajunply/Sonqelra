import pytest

from sonqelra.core import N, Score, Track
from sonqelra.core.base import Music
from sonqelra.tablature import (GuitarConfig, TablatureSettings, TabConstraints,
                                 TabError, TabEventRef, arrange_guitar, constrain,
                                 music_constraints, arrange_polyphonic)


def score(music):
    return Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar',
                        tablature=TablatureSettings(GuitarConfig.standard())),), 'Tab')


def test_constraints_follow_occurrences_through_composition():
    locked = constrain(N('E4', 1), string=2)
    music = (locked + N('F4', 1)).repeat(2).transpose(1)
    assert music_constraints(music) == {
        TabEventRef(0, 0): TabConstraints(2), TabEventRef(0, 2): TabConstraints(2)}
    arrangement = arrange_guitar(score(music))
    assert [(arrangement.positions[i].string, arrangement.positions[i].fret) for i in (0, 2)] == [(2, 6), (2, 6)]


def test_full_lock_conflicts_after_transpose_and_with_api_lock():
    locked = constrain(N('E4', 1), string=1, fret=0)
    with pytest.raises(TabError, match='TAB_CONSTRAINT'):
        arrange_guitar(score(locked.transpose(1)))
    with pytest.raises(TabError, match='TAB_CONSTRAINT'):
        arrange_guitar(score(locked), constraints={TabEventRef(0, 0): TabConstraints(2, 5)})


def test_retab_imported_music_explicitly_discards_only_inner_constraints(tmp_path):
    from sonqelra.backends import sonqelra_to_musicxml, musicxml_to_sonqelra
    from sonqelra.tablature import retab
    from sonqelra.tablature.annotations import music_sources
    from sonqelra_lang import compile_source

    path = tmp_path / 'original.musicxml'
    sonqelra_to_musicxml(score(constrain(N('E4', 1), string=1, fret=0)), path)
    imported = musicxml_to_sonqelra(path).tracks[0].music
    settings = TablatureSettings(GuitarConfig.standard(capo=2))
    def target(music):
        return Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar', tablature=settings),), 'New')
    with pytest.raises(TabError, match='TAB_CONSTRAINT'):
        arrange_guitar(target(imported))
    reset = retab(imported)
    assert tuple(reset.iter_events()) == tuple(imported.iter_events())
    assert music_sources(reset) == music_sources(imported)
    assert music_constraints(reset) == {}
    assert arrange_guitar(target(reset)).positions[0].string == 2
    assert music_constraints(constrain(reset, string=2))[TabEventRef(0, 0)].string == 2
    source = '''import musicxml "original.musicxml"
score "New" {
 track Guitar {
  instrument "Acoustic Guitar (steel)"
  tablature { capo 2 }
  play retab(module("original")."Tab".track."Guitar")
 }
}'''
    compiled = compile_source(source, filename=str(tmp_path / 'test.sonqelra')).scores[0].score
    assert arrange_guitar(compiled).positions[0].string == 2


def test_parallel_identical_notes_keep_distinct_constraints():
    music = constrain(N('E4', 1), string=1) | constrain(N('E4', 1), string=2)
    assert music_constraints(music) == {TabEventRef(0, 0): TabConstraints(1),
                                        TabEventRef(0, 1): TabConstraints(2)}
    result = arrange_polyphonic(score(music))
    assert result.status == 'success'
    assert [position.string for position in result.arrangement.positions] == [1, 2]


def test_unknown_music_subclass_keeps_its_event_order():
    class Custom(Music):
        @property
        def duration(self):
            return 2

        def iter_events(self):
            yield from (N('E4', 1) + N('F4', 1)).iter_events()

    music = constrain(Custom(), string=2)
    assert len(music_constraints(music)) == len(tuple(music.iter_events())) == 2
    assert all(position.string == 2 for position in arrange_guitar(score(music)).positions)


def test_bounded_search_distinguishes_proof_from_pruning():
    single = score(N('E4', 1))
    capped = arrange_polyphonic(single, max_expansions=1)
    assert capped.status == 'success' and not capped.optimal and capped.arrangement
    assert capped.diagnostics[0].code == 'TAB_BUDGET_EXHAUSTED'
    assert arrange_polyphonic(single, max_candidates=1).pruned_candidates > 0
    assert arrange_polyphonic(single, max_states=1).pruned_states > 0
    found = arrange_polyphonic(single, max_states=0)
    assert found.status == 'success' and not found.optimal and found.arrangement
    pruned = arrange_polyphonic(score(N('E4', 1) | N('E4', 1)), max_candidates=1)
    assert pruned.status == 'budget_exhausted' and pruned.arrangement is None


def test_dsl_constraints_in_function_and_repetition():
    from pathlib import Path
    from sonqelra_lang.compiler import compile_source
    source = (Path(__file__).parents[1] / 'examples/guitar_polyphonic.sonqelra').read_text()
    compiled = compile_source(source, filename='guitar_polyphonic.sonqelra')
    music = compiled.scores[0].score.tracks[0].music
    constraints = music_constraints(music)
    assert [constraints[TabEventRef(0, i)].string for i in range(5)] == [6, 2, 2, 2, 2]
    result = arrange_polyphonic(compiled.scores[0].score)
    assert result.status == 'success'
    assert [p.string for p in result.arrangement.positions] == [6, 2, 2, 2, 2]


def test_dsl_conflict_reports_constraint_source():
    from sonqelra_lang.compiler import compile_source
    source = '''score "Conflict" {
  let first = tab(note(E4, 1), string: 1, fret: 0)
  let second = tab(note(E4, 1), string: 1, fret: 0)
  track Guitar {
    instrument "Acoustic Guitar (steel)"
    tablature { frets 22 }
    play first | second
  }
}'''
    score = compile_source(source, filename='original.sonqelra').scores[0].score
    result = arrange_polyphonic(score)
    assert result.status == 'no_solution'
    diagnostic = result.diagnostics[0]
    assert diagnostic.code == 'TAB_NO_SOLUTION'
    assert diagnostic.ref == TabEventRef(0, 1)
    assert diagnostic.source.filename == 'original.sonqelra'
    assert diagnostic.source.start.line == 3
    assert len(diagnostic.related) == 1
    assert diagnostic.related[0].ref == TabEventRef(0, 0)
    assert diagnostic.related[0].source.start.line == 2
    with pytest.raises(TabError) as exc:
        arrange_guitar(score)
    assert exc.value.diagnostic.related == diagnostic.related


def test_shared_phase2_search_contract(tmp_path):
    import json
    from pathlib import Path
    from sonqelra_lang.compiler import compile_source
    fixture = json.loads((Path(__file__).parent / 'fixtures/tablature/phase2.json').read_text())
    assert fixture['contract_version'] == 9
    def span(value):
        return None if value is None else {'filename': value.filename,
            'start': [value.start.line, value.start.column], 'end': [value.end.line, value.end.column]}
    def ref(value):
        return None if value is None else [value.track_index, value.event_index]
    for case in fixture['cases']:
        score = compile_source(case['source'], filename='phase2.sonqelra').scores[0].score
        track = score.tracks[0]
        settings = track.tablature
        assert {'tuning': list(settings.guitar.tuning), 'capo': settings.guitar.capo,
                'frets': settings.guitar.frets, 'min_fret': settings.min_fret, 'max_fret': settings.max_fret,
                'preferred_fret': settings.preferred_fret, 'prefer_open': settings.prefer_open} == case['settings'], case['id']
        events = tuple(track.music.iter_events())
        assert [{'start': [e.start.numerator, e.start.denominator], 'duration': [e.duration.numerator, e.duration.denominator],
                 'midi': e.pitch.midi, 'velocity': e.velocity} for e in events] == case['events'], case['id']
        locks = music_constraints(track.music)
        assert [{'event': i, 'string': c.string, 'fret': c.fret, 'min_fret': c.min_fret,
                 'max_fret': c.max_fret, 'source': span(c.source), 'related_sources': [span(s) for s in c.related_sources]} for i in range(len(events))
                if (c := locks.get(TabEventRef(0, i))) is not None] == case['constraints'], case['id']
        result = arrange_polyphonic(score, **case['budget'])
        assert (result.status, result.optimal, result.expansions) == (case['status'], case['optimal'], case['expansions']), case['id']
        assert (result.candidates, result.pruned_candidates, result.pruned_states) == (case['candidates'], case['pruned_candidates'], case['pruned_states']), case['id']
        assert (result.states_generated, result.peak_states) == (case['states_generated'], case['peak_states']), case['id']
        assert (result.diagnostics[0].code if result.diagnostics else None) == case['code'], case['id']
        d = result.diagnostics[0] if result.diagnostics else None
        diagnostic = None if d is None else {'code': d.code, 'ref': ref(d.ref), 'source': span(d.source),
            'note_source': span(d.note_source), 'related': [{'ref': ref(r.ref), 'source': span(r.source),
            'note_source': span(r.note_source)} for r in d.related]}
        assert diagnostic == case['diagnostic'], case['id']
        assert ([[p.string, p.fret] for p in result.arrangement.positions] if result.arrangement else None) == case['positions'], case['id']
        assert (result.arrangement.cost if result.arrangement else None) == case['cost'], case['id']
        if 'xml_notes' in case:
            from fractions import Fraction
            from xml.etree import ElementTree as ET
            from sonqelra.backends import sonqelra_to_musicxml
            path = tmp_path / 'shared.musicxml'
            sonqelra_to_musicxml(score, path, tablature={0: result.arrangement})
            root = ET.parse(path).getroot()
            divisions = int(root.findtext('.//divisions'))
            notes = []
            for measure in root.findall('.//part/measure'):
                for note in measure.findall('note'):
                    pitch = note.find('pitch')
                    duration = Fraction(int(note.findtext('duration')), divisions)
                    notes.append({'measure': int(measure.get('number')),
                                  'pitch': None if pitch is None else [pitch.findtext('step'), int(pitch.findtext('alter', '0')), int(pitch.findtext('octave'))],
                                  'duration': [duration.numerator, duration.denominator], 'voice': int(note.findtext('voice')),
                                  'chord': note.find('chord') is not None, 'ties': [t.get('type') for t in note.findall('tie')],
                                  'string': None if pitch is None else int(note.findtext('notations/technical/string')),
                                  'fret': None if pitch is None else int(note.findtext('notations/technical/fret'))})
            assert notes == case['xml_notes'], case['id']


def test_shared_phase2_invalid_input_contract():
    import json
    from pathlib import Path
    from sonqelra_lang.compiler import compile_source
    fixture = json.loads((Path(__file__).parent / 'fixtures/tablature/phase2-invalid.json').read_text())
    assert fixture['contract_version'] == 1
    def span(value):
        return None if value is None else {'filename': value.filename,
            'start': [value.start.line, value.start.column], 'end': [value.end.line, value.end.column]}
    for case in fixture['cases']:
        score = compile_source(case['source'], filename='invalid.sonqelra').scores[0].score
        with pytest.raises(TabError) as exc:
            arrange_polyphonic(score)
        error = exc.value
        assert (error.status, error.code) == (case['status'], case['code']), case['id']
        assert [error.ref.track_index, error.ref.event_index] == case['ref'], case['id']
        assert span(error.diagnostic.source) == case['source_span'], case['id']
        assert span(error.diagnostic.note_source) == case['note_span'], case['id']


def test_hard_fret_range_and_soft_preferences_are_distinct():
    def with_settings(**kwargs):
        return Score((Track(N('E4', 1), 'Acoustic Guitar (steel)', 'Guitar',
                            tablature=TablatureSettings(**kwargs)),), 'Tab')
    assert arrange_guitar(with_settings(preferred_fret=4)).positions[0].fret == 5
    assert arrange_guitar(with_settings(preferred_fret=4, prefer_open=True)).positions[0].fret == 0
    assert arrange_guitar(with_settings(max_fret=0, preferred_fret=5)).positions[0].fret == 0
    assert arrange_guitar(with_settings(min_fret=5, max_fret=5)).positions[0].fret == 5
    with pytest.raises(TabError, match='TAB_CONSTRAINT') as error:
        arrange_guitar(with_settings(min_fret=5), constraints={TabEventRef(0, 0): TabConstraints(1, 0)})
    assert error.value.status == 'invalid_input'
    with pytest.raises(ValueError):
        TablatureSettings(min_fret=7, max_fret=5)


def test_dsl_fret_options_validate_and_apply():
    from sonqelra_lang import compile_source, SemanticError
    source = '''score "Options" {
  track Guitar {
    instrument "Acoustic Guitar (steel)"
    tablature {
      frets 12
      min_fret 0
      max_fret 0
      preferred_fret 5
      prefer_open true
    }
    play note(E4, 1)
  }
}'''
    compiled = compile_source(source)
    assert arrange_guitar(compiled.scores[0].score).positions[0].fret == 0
    with pytest.raises(SemanticError, match='min_fret must not exceed'):
        compile_source(source.replace('min_fret 0', 'min_fret 1'))
    with pytest.raises(SemanticError, match='prefer_open must be true or false'):
        compile_source(source.replace('prefer_open true', 'prefer_open maybe'))


def test_imported_track_conflict_retains_both_original_sources(tmp_path):
    from sonqelra_lang import compile_source, execute_exports, ExportError
    for name in ('first', 'second'):
        (tmp_path / f'{name}.sonqelra').write_text(f'''score "{name}" {{
  track Original {{
    instrument "Acoustic Guitar (steel)"
    play tab(note(E4, 1), string: 1, fret: 0)
  }}
}}''')
    source = '''import sonqelra "first.sonqelra"
import sonqelra "second.sonqelra"
score "Destination" {
  track Guitar {
    instrument "Electric Guitar (clean)"
    tablature { frets 12 }
    play module("first")."first".track."Original" | module("second")."second".track."Original"
  }
  export musicxml "conflict.musicxml"
}'''
    compiled = compile_source(source, filename=str(tmp_path / 'main.sonqelra'))
    track = compiled.scores[0].score.tracks[0]
    assert track.instrument == 'Electric Guitar (clean)' and track.tablature.guitar.frets == 12
    diagnostic = arrange_polyphonic(compiled.scores[0].score).diagnostics[0]
    assert diagnostic.source.filename == str(tmp_path / 'second.sonqelra')
    assert diagnostic.related[0].source.filename == str(tmp_path / 'first.sonqelra')
    with pytest.raises(ExportError) as exc:
        execute_exports(compiled, base_dir=tmp_path)
    assert exc.value.span.filename == str(tmp_path / 'second.sonqelra')
    assert exc.value.diagnostic.related[0].source.filename == str(tmp_path / 'first.sonqelra')
    assert not (tmp_path / 'conflict.musicxml').exists()


def test_dsl_musicxml_module_reports_original_file(tmp_path):
    from pathlib import Path
    from sonqelra_lang import compile_source, execute_exports, ExportError
    fixture = Path(__file__).parent / 'fixtures/tablature/source-locations.musicxml'
    xml_path = tmp_path / fixture.name
    xml_path.write_bytes(fixture.read_bytes())
    source = '''import musicxml "source-locations.musicxml"
score "Destination" {
  track Guitar {
    instrument "Acoustic Guitar (steel)"
    tablature { frets 22 }
    play module("source-locations")."source-locations".track."Guitar"
  }
  export musicxml "out.musicxml"
}'''
    compiled = compile_source(source, filename=str(tmp_path / 'main.sonqelra'))
    with pytest.raises(ExportError) as exc:
        execute_exports(compiled, base_dir=tmp_path)
    assert exc.value.span.filename == str(xml_path)
    assert (exc.value.span.start.line, exc.value.span.start.column) == (7, 6)
    assert (exc.value.diagnostic.related[0].source.start.line, exc.value.diagnostic.related[0].source.start.column) == (6, 6)
    assert not (tmp_path / 'out.musicxml').exists()


def test_nested_conflicting_declarations_report_event_and_both_sources():
    from sonqelra_lang import compile_source
    source = '''score "Nested" {
  let first = tab(note(E4, 1), string: 1)
  let second = tab(first, string: 2)
  track Guitar {
    instrument "Acoustic Guitar (steel)"
    tablature { frets 22 }
    play second
  }
}'''
    score = compile_source(source, filename='nested.sonqelra').scores[0].score
    with pytest.raises(TabError) as exc:
        arrange_guitar(score)
    diagnostic = exc.value.diagnostic
    assert diagnostic.ref == TabEventRef(0, 0)
    assert {diagnostic.source.start.line, diagnostic.related[0].source.start.line} == {2, 3}


def test_conflict_distinguishes_note_and_constraint_locations():
    from sonqelra_lang import compile_source
    source = '''score "Locations" {
  let sound = note(E4, 1)
  let first = tab(sound, string: 1)
  let second = tab(sound, string: 1)
  track Guitar {
    instrument "Acoustic Guitar (steel)"
    tablature { frets 22 }
    play first | second
  }
}'''
    result = arrange_polyphonic(compile_source(source, filename='locations.sonqelra').scores[0].score)
    diagnostic = result.diagnostics[0]
    assert diagnostic.source.start.line == 4 and diagnostic.note_source.start.line == 2
    assert diagnostic.related[0].source.start.line == 3 and diagnostic.related[0].note_source.start.line == 2


def test_conflict_preserves_all_compatible_nested_constraint_sources():
    from sonqelra_lang import compile_source
    source = '''score "Nested origins" {
  let sound = note(E4, 1)
  let ranged = tab(sound, min_fret: 0)
  let first = tab(ranged, string: 1)
  let second = tab(sound, string: 1)
  track Guitar {
    instrument "Acoustic Guitar (steel)"
    tablature { frets 22 }
    play first | second
  }
}'''
    result = arrange_polyphonic(compile_source(source, filename='origins.sonqelra').scores[0].score)
    assert result.status == 'no_solution'
    assert result.diagnostics[0].source.start.line == 5
    assert {r.source.start.line for r in result.diagnostics[0].related} == {3, 4}


def test_fragment_fret_bounds_follow_repeat_and_combine_with_string_lock():
    from sonqelra_lang import compile_source, SemanticError
    source = '''score "Fragment" {
  let range = tab(note(E4, 1), min_fret: 5, max_fret: 6)
  let locked = tab(range, string: 2)
  track Guitar {
    instrument "Acoustic Guitar (steel)"
    tablature { frets 22 }
    play repeat(locked, 2)
  }
}'''
    score = compile_source(source).scores[0].score
    result = arrange_guitar(score)
    assert [(p.string, p.fret) for p in result.positions] == [(2, 5), (2, 5)]
    constraints = music_constraints(score.tracks[0].music)
    assert [(c.string, c.min_fret, c.max_fret) for c in constraints.values()] == [(2, 5, 6), (2, 5, 6)]
    with pytest.raises(TabError, match='TAB_CONSTRAINT'):
        arrange_guitar(score.__class__((Track(constrain(constrain(N('E4', 1), min_fret=5), max_fret=3),
                                               'Acoustic Guitar (steel)', 'Guitar', tablature=TablatureSettings()),), 'Conflict'))
    for bad in ('tab(note(E4, 1))', 'tab(note(E4, 1), fret: 0)',
                'tab(note(E4, 1), min_fret: 7, max_fret: 3)'):
        with pytest.raises(SemanticError):
            compile_source(source.replace('tab(note(E4, 1), min_fret: 5, max_fret: 6)', bad))
