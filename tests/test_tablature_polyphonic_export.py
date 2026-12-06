from xml.etree import ElementTree as ET
from itertools import product

import pytest

from sonqelra.backends.musicxml import sonqelra_to_musicxml
from sonqelra.backends.musicxml_import import musicxml_to_sonqelra
from sonqelra.core import N, Score, Track
from sonqelra.tablature import (TabArrangement, TabConstraints, TabError, TabPosition,
                                TablatureSettings, constrain, arrange_polyphonic, candidates, music_constraints)


def make_score(music):
    return Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar',
                        tablature=TablatureSettings()),), 'Guitar')


def test_sustained_bass_and_melody_export_and_precomputed_result(tmp_path):
    music = constrain(N('E2', 4), string=6, fret=0) | (N('E4', 1) + N('F4', 1))
    score = make_score(music)
    result = arrange_polyphonic(score)
    assert result.status == 'success'
    for supplied in (None, {0: result.arrangement}):
        path = tmp_path / 'poly.musicxml'
        sonqelra_to_musicxml(score, path, tablature=supplied)
        root = ET.parse(path).getroot()
        notes = root.findall('.//measure/note[pitch]')
        assert len(notes) == 3
        assert {n.findtext('voice') for n in notes} == {'1', '2'}
        assert root.find('.//measure/backup') is not None
        assert all(n.find('notations/technical/string') is not None for n in notes)
        assert [int(n.findtext('notations/technical/string')) for n in notes] == [6, 1, 1]


def test_export_rejects_impossible_and_invalid_precomputed_positions(tmp_path):
    music = constrain(N('E4', 1), string=1, fret=0) | constrain(N('E4', 1), string=1, fret=0)
    score = make_score(music)
    path = tmp_path / 'invalid.musicxml'
    with pytest.raises(TabError, match='TAB_NO_SOLUTION'):
        sonqelra_to_musicxml(score, path)
    assert not path.exists()
    events = tuple(music.iter_events())
    fabricated = TabArrangement(0, score.tracks[0].tablature, music.duration, events,
                                (TabPosition(1, 0), TabPosition(1, 0)), 0,
                                declarations=(TabConstraints(1, 0), TabConstraints(1, 0)),
                                effective_constraints=(TabConstraints(1, 0), TabConstraints(1, 0)))
    with pytest.raises(TabError, match='TAB_STRING_CONFLICT'):
        sonqelra_to_musicxml(score, path, tablature={0: fabricated})
    assert not path.exists()


def test_changed_annotation_invalidates_cached_arrangement(tmp_path):
    old = make_score(N('E4', 1))
    arrangement = arrange_polyphonic(old).arrangement
    changed = make_score(constrain(N('E4', 1), string=1, fret=0))
    with pytest.raises(TabError, match='TAB_STALE'):
        sonqelra_to_musicxml(changed, tmp_path / 'stale.musicxml', tablature={0: arrangement})
    ranged = make_score(constrain(N('E4', 1), min_fret=0, max_fret=5))
    cached = arrange_polyphonic(ranged).arrangement
    narrower = make_score(constrain(N('E4', 1), min_fret=0, max_fret=4))
    with pytest.raises(TabError, match='TAB_STALE'):
        sonqelra_to_musicxml(narrower, tmp_path / 'stale.musicxml', tablature={0: cached})


def test_precomputed_result_retains_explicit_api_constraints(tmp_path):
    from dataclasses import replace
    from sonqelra.tablature import TabEventRef
    score = make_score(N('E4', 1))
    result = arrange_polyphonic(score, constraints={TabEventRef(0, 0): TabConstraints(2, 5)})
    assert result.arrangement.effective_constraints == (TabConstraints(2, 5),)
    altered = replace(result.arrangement, positions=(TabPosition(1, 0),))
    with pytest.raises(TabError, match='TAB_CONSTRAINT'):
        sonqelra_to_musicxml(score, tmp_path / 'invalid.musicxml', tablature={0: altered})


def test_equal_duration_chord_uses_chord_elements_across_bars(tmp_path):
    score = make_score(N('E2', 6) | N('E4', 6))
    path = tmp_path / 'chord.musicxml'
    sonqelra_to_musicxml(score, path)
    measures = ET.parse(path).getroot().findall('.//part/measure')
    assert len(measures) == 2
    for measure in measures:
        notes = measure.findall('note[pitch]')
        assert len(notes) == 2
        assert notes[0].find('chord') is None
        assert notes[1].find('chord') is not None
        assert [n.findtext('voice') for n in notes] == ['1', '1']
        assert measure.find('backup') is None
        assert all(n.find('notations/technical/string') is not None for n in notes)


@pytest.mark.parametrize('music', [
    N('E4', 2) | (N('G4', 1) + N('F4', 1)),
    N('E4', 1) | N('E4', 1) | N('G4', 1),
    (N('E2', 1) + N('F2', 1)) | N('E4', 2),
] + [N(bass, 2) | (N(first, 1) + N(second, 1))
     for bass, first, second in product(('E3', 'B3', 'E4'), repeat=3)])
def test_search_matches_exhaustive_reference(music):
    score = make_score(music)
    events = sorted(enumerate(music.iter_events()), key=lambda pair: (pair[1].start, pair[1].pitch.midi, pair[0]))
    options = [candidates(event.pitch.midi, score.tracks[0].tablature.guitar) for _, event in events]
    valid = []
    for path in product(*options):
        if any(path[i].string == path[j].string and
               events[i][1].start < events[j][1].start + events[j][1].duration and
               events[j][1].start < events[i][1].start + events[i][1].duration
               for i in range(len(path)) for j in range(i)):
            continue
        cost = 0
        end = 0
        for i, ((_, event), pos) in enumerate(zip(events, path)):
            cost += pos.fret
            if i and event.start <= end:
                cost += 2 * abs(pos.fret - path[i - 1].fret) + abs(pos.string - path[i - 1].string)
            fretted = [path[j].fret for j in range(i)
                       if events[j][1].start + events[j][1].duration > event.start and path[j].fret > 0]
            if pos.fret > 0:
                fretted.append(pos.fret)
            if len(fretted) > 1:
                cost += max(fretted) - min(fretted)
            end = max(end, event.start + event.duration)
        valid.append((cost, path))
    result = arrange_polyphonic(score)
    assert result.optimal
    if valid:
        cost, path = min(valid)
        assert result.status == 'success'
        assert result.arrangement.cost == cost
        assert tuple(result.arrangement.positions[i] for i, _ in events) == path
    else:
        assert result.status == 'no_solution'


def test_more_than_six_simultaneous_notes_cannot_be_assigned():
    music = N('E4', 1)
    for _ in range(6):
        music = music | N('E4', 1)
    result = arrange_polyphonic(make_score(music), max_expansions=1_000_000)
    assert result.status == 'no_solution' and result.optimal


def test_import_tied_unison_preserves_independent_string_positions(tmp_path):
    music = constrain(N('E4', 6), string=1, fret=0) | constrain(N('E4', 6), string=2, fret=5)
    original = make_score(music)
    path = tmp_path / 'unison.musicxml'
    sonqelra_to_musicxml(original, path)
    imported = musicxml_to_sonqelra(path)
    notes = list(imported.tracks[0].music.iter_events())
    assert len(notes) == 2 and [note.duration for note in notes] == [6, 6]
    locks = music_constraints(imported.tracks[0].music)
    assert [(locks[ref].string, locks[ref].fret) for ref in sorted(locks)] == [(1, 0), (2, 5)]
    assert all(lock.source.filename == str(path) and len(lock.related_sources) == 1 for lock in locks.values())
    destination = make_score(imported.tracks[0].music)
    arrangement = arrange_polyphonic(destination)
    assert [(p.string, p.fret) for p in arrangement.arrangement.positions] == [(1, 0), (2, 5)]


def test_import_rejects_fret_without_string(tmp_path):
    path = tmp_path / 'invalid.musicxml'
    sonqelra_to_musicxml(make_score(N('E4', 1)), path)
    root = ET.parse(path)
    technical = root.find('.//notations/technical')
    technical.remove(technical.find('string'))
    root.write(path)
    with pytest.raises(ValueError, match='fret requires a string'):
        musicxml_to_sonqelra(path)


def test_import_mixes_explicit_and_automatic_positions(tmp_path):
    path = tmp_path / 'mixed.musicxml'
    sonqelra_to_musicxml(make_score(constrain(N('E2', 1), string=6, fret=0) | N('E4', 1)), path)
    root = ET.parse(path)
    high_note = next(n for n in root.findall('.//note[pitch]') if n.findtext('pitch/octave') == '4')
    notations = high_note.find('notations')
    notations.remove(notations.find('technical'))
    root.write(path)
    music = musicxml_to_sonqelra(path).tracks[0].music
    assert len(music_constraints(music)) == 1
    result = arrange_polyphonic(make_score(music))
    assert result.status == 'success'
    assert result.arrangement.positions[0] == TabPosition(6, 0)
    assert result.arrangement.positions[1].string != 6


def test_imported_conflict_reports_original_musicxml_note_locations(tmp_path):
    path = tmp_path / 'source.musicxml'
    music = constrain(N('E4', 1), string=1, fret=0) | constrain(N('E4', 1), string=2, fret=5)
    sonqelra_to_musicxml(make_score(music), path)
    root = ET.parse(path)
    second = root.findall('.//note[pitch]')[1]
    second.find('notations/technical/string').text = '1'
    second.find('notations/technical/fret').text = '0'
    root.write(path, encoding='utf-8', xml_declaration=True)
    lines = path.read_text().splitlines()
    note_lines = [i for i, line in enumerate(lines, 1) if '<note>' in line]
    imported = musicxml_to_sonqelra(path)
    diagnostic = arrange_polyphonic(make_score(imported.tracks[0].music)).diagnostics[0]
    assert diagnostic.source.filename == str(path)
    assert diagnostic.source.start.line == note_lines[1]
    assert diagnostic.note_source.filename == str(path)
    assert diagnostic.related[0].source.filename == str(path)


def test_shared_musicxml_source_location_contract():
    from pathlib import Path
    from sonqelra.tablature.annotations import music_sources
    path = Path(__file__).parent / 'fixtures/tablature/source-locations.musicxml'
    music = musicxml_to_sonqelra(path).tracks[0].music
    sources = list(music_sources(music).values())
    assert [(s.start.line, s.start.column, s.end.line, s.end.column) for s in sources] == [(6, 6, 6, 7), (7, 6, 7, 7)]


@pytest.mark.parametrize('missing', ['start', 'stop'])
def test_import_tie_retains_position_if_one_fragment_omits_it(tmp_path, missing):
    path = tmp_path / 'partial.musicxml'
    sonqelra_to_musicxml(make_score(constrain(N('E4', 6), string=2, fret=5)), path)
    root = ET.parse(path)
    fragment = next(note for note in root.findall('.//note[pitch]')
                    if note.find(f"tie[@type='{missing}']") is not None)
    notation = fragment.find('notations')
    notation.remove(notation.find('technical'))
    root.write(path)
    music = musicxml_to_sonqelra(path).tracks[0].music
    lock = next(iter(music_constraints(music).values()))
    assert (lock.string, lock.fret) == (2, 5)
