"""Cross-runtime contract: source, configuration, exact positions and round trip."""
import json
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as ET

from sonqelra.backends import musicxml_to_sonqelra, sonqelra_to_musicxml
from sonqelra.tablature import arrange_guitar
from sonqelra_lang import compile_source
import pytest


def test_phase3_shared_contract(tmp_path):
    fixture = json.loads((Path(__file__).parent / 'fixtures/tablature/phase3.json').read_text())
    assert fixture['contract_version'] == 3
    for case in fixture['cases']:
        score = compile_source(case['source']).scores[0].score
        settings = score.tracks[0].tablature
        assert list(settings.guitar.tuning) == case['tuning'], case['id']
        assert (settings.guitar.capo, settings.display, settings.shift_cost) == (case['capo'], case['display'], case['shift_cost'])
        result = arrange_guitar(score)
        assert [e.pitch.midi for e in result.events] == case['pitches']
        assert [[p.string, p.fret] for p in result.positions] == case['positions']
        assert result.cost == case['cost']
        path = tmp_path / f"{case['id']}.musicxml"
        sonqelra_to_musicxml(score, path)
        xml = ET.parse(path)
        positions = [[int(n.findtext('notations/technical/string')), int(n.findtext('notations/technical/fret'))]
                     for n in xml.findall('.//note[pitch]') if n.find('notations/technical') is not None]
        assert positions == case['positions']
        imported = musicxml_to_sonqelra(path)
        assert imported.tracks[0].tablature == settings
        assert [e.pitch.midi for e in imported.tracks[0].music.iter_events()] == case['pitches']
        sonqelra_to_musicxml(imported, path)
        xml = ET.parse(path)
        restored = [[int(n.findtext('notations/technical/string')), int(n.findtext('notations/technical/fret'))]
                    for n in xml.findall('.//note[pitch]') if n.find('notations/technical') is not None]
        assert restored == case['positions']


@pytest.mark.parametrize('backend', ['python', 'csharp'])
def test_shared_duration_metadata_roundtrip_and_stale_detection(tmp_path, backend):
    source = Path(__file__).parent / f'fixtures/tablature/phase3-duration-{backend}.musicxml'
    score = musicxml_to_sonqelra(source)
    assert [track.music.duration for track in score.tracks] == [Fraction(3, 2), Fraction(5)]
    assert [track.tablature.display for track in score.tracks] == ['standard_and_tab', 'tab']
    path = tmp_path / 'roundtrip.musicxml'
    sonqelra_to_musicxml(score, path)
    assert [track.music.duration for track in musicxml_to_sonqelra(path).tracks] == [Fraction(3, 2), Fraction(5)]
    xml = ET.parse(source)
    note = xml.findall('.//part')[1].find('.//measure/note[rest]')
    duration = note.find('duration')
    duration.text = str(int(duration.text) + 1)
    xml.write(path)
    with pytest.raises(ValueError, match='Stale Sonqelra duration metadata'):
        musicxml_to_sonqelra(path)


def test_tablature_metadata_conflict_is_not_silently_accepted(tmp_path):
    source = Path(__file__).parent / 'fixtures/tablature/phase3-duration-python.musicxml'
    xml = ET.parse(source)
    tuning = xml.find('.//staff-tuning/tuning-step')
    tuning.text = 'F' if tuning.text != 'F' else 'E'
    path = tmp_path / 'changed-tuning.musicxml'
    xml.write(path)
    with pytest.raises(ValueError, match='Conflicting MusicXML guitar tuning'):
        musicxml_to_sonqelra(path)
