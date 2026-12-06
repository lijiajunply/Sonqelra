"""Import the timed notes of a MusicXML partwise score."""
from fractions import Fraction
from collections import Counter
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat

from sonqelra.core import Note, Parallel, Pitch, Rest, Sequence
from sonqelra.core.work import Score, Track, TempoMap, MeterMap, TimeSignature, _GM_INSTRUMENTS
from sonqelra.tablature import constrain, TabSourcePosition, TabSourceSpan, GuitarConfig, TablatureSettings
from sonqelra.tablature.annotations import SourcedMusic
from .musicxml import _part_digest


def musicxml_to_sonqelra(file: str | Path) -> Score:
    data = Path(file).read_bytes()
    root = ET.fromstring(data)
    # ElementTree does not expose line information. Parse the same byte
    # snapshot with Expat and associate note start tags in document order.
    locations = []
    parser = expat.ParserCreate(namespace_separator='}')
    def start_element(name, attributes):
        if name.split('}')[-1] == 'note':
            line, column = parser.CurrentLineNumber, parser.CurrentColumnNumber + 2
            locations.append(TabSourceSpan(str(file), TabSourcePosition(line, column), TabSourcePosition(line, column + 1)))
    parser.StartElementHandler = start_element
    parser.Parse(data, True)
    # MusicXML documents may use a default namespace.
    for element in root.iter():
        element.tag = element.tag.split('}')[-1]
    note_elements = list(root.iter('note'))
    if len(note_elements) != len(locations):
        raise ValueError('Unable to match MusicXML note source locations')
    note_sources = dict(zip(note_elements, locations))
    if root.tag != 'score-partwise':
        raise ValueError('Only MusicXML score-partwise is supported')
    definitions = {p.get('id'): p for p in root.findall('./part-list/score-part')}
    saved_durations = {}
    saved_settings = {}
    prefix = 'sonqelra:part-duration:'
    for field in root.findall('./identification/miscellaneous/miscellaneous-field'):
        name = field.get('name', '')
        config_prefix = 'sonqelra:tablature:'
        if name.startswith(config_prefix):
            part_id = name[len(config_prefix):]
            if not part_id or part_id in saved_settings:
                raise ValueError('Invalid or duplicate Sonqelra tablature metadata')
            try:
                data, digest = (field.text or '').rsplit('|', 1)
                config = json.loads(data)
                if type(config['version']) is not int or config['version'] != 1:
                    raise ValueError('Unsupported tablature metadata version')
                guitar = GuitarConfig(config['frets'], tuple(config['tuning']), config['capo'])
                saved_settings[part_id] = (TablatureSettings(guitar, display=config['display'],
                    min_fret=config['min_fret'], max_fret=config['max_fret'],
                    preferred_fret=config['preferred_fret'], prefer_open=config['prefer_open'],
                    shift_cost=config['shift_cost']), digest)
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError('Invalid Sonqelra tablature metadata') from exc
            continue
        if not name.startswith(prefix): continue
        part_id = name[len(prefix):]
        if not part_id or part_id in saved_durations:
            raise ValueError('Invalid or duplicate Sonqelra duration metadata')
        try:
            duration, digest = (field.text or '').split('|')
            saved_durations[part_id] = (Fraction(duration), digest)
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError('Invalid Sonqelra duration metadata') from exc
    tracks = []
    tempos = {Fraction(0): 120}
    meters = {Fraction(0): TimeSignature(4, 4)}
    for part in root.findall('part'):
        definition = definitions.get(part.get('id'))
        if definition is None:
            raise ValueError('MusicXML part has no score-part definition')
        name = definition.findtext('part-name') or part.get('id') or 'Track'
        program = int(definition.findtext('./midi-instrument/midi-program', '1'))
        channel = int(definition.findtext('./midi-instrument/midi-channel', '1'))
        if not 1 <= program <= 128 or not 1 <= channel <= 16:
            raise ValueError('Invalid MusicXML MIDI program or channel')
        divisions = None
        position = Fraction(0)
        notes = []
        ties = {}
        guitar_config = None
        max_fret = 0
        staves = 1
        alternate_staff = None
        transpositions = {}
        paired_notes = {1: Counter(), 2: Counter()}
        for measure in part.findall('measure'):
            start = position
            cursor = start
            end = start
            last_start = None
            for item in measure:
                if item.tag == 'attributes':
                    if item.findtext('staves') is not None:
                        staves = int(item.findtext('staves'))
                        if staves not in (1, 2):
                            raise ValueError('Unsupported MusicXML staff association')
                    for transpose in item.findall('transpose'):
                        staff_number = int(transpose.get('number', '1'))
                        chromatic = int(transpose.findtext('chromatic', '0'))
                        octave = int(transpose.findtext('octave-change', '0'))
                        if chromatic != 0 or transpose.find('double') is not None:
                            raise ValueError('Unsupported MusicXML instrument transposition')
                        transpositions[staff_number] = octave
                    value = item.findtext('divisions')
                    if value is not None:
                        divisions = int(value)
                        if divisions <= 0: raise ValueError('MusicXML divisions must be positive')
                    time = item.find('time')
                    if time is not None:
                        meters[cursor] = TimeSignature(int(time.findtext('beats')), int(time.findtext('beat-type')))
                    details = item.findall('staff-details')
                    for detail in details:
                        if detail.findtext('staff-type') == 'alternate':
                            staff_number = int(detail.get('number', '1'))
                            if staves != 2 or staff_number != 2 or alternate_staff not in (None, 2):
                                raise ValueError('Unsupported MusicXML alternate staff association')
                            alternate_staff = 2
                        tunings = detail.findall('staff-tuning')
                        capo_text = detail.findtext('capo')
                        if not tunings and capo_text is None:
                            continue
                        if len(tunings) != 6:
                            raise ValueError('MusicXML guitar tuning must specify six strings')
                        strings = [None] * 6
                        for tuning in tunings:
                            line = int(tuning.get('line', '0'))
                            if not 1 <= line <= 6 or strings[6 - line] is not None:
                                raise ValueError('Invalid MusicXML guitar tuning line')
                            alter = Fraction(tuning.findtext('tuning-alter', '0'))
                            if alter.denominator != 1:
                                raise ValueError('Microtonal MusicXML tuning is not supported')
                            strings[6 - line] = Pitch(tuning.findtext('tuning-step'), int(alter),
                                                      int(tuning.findtext('tuning-octave'))).midi
                        config = (tuple(strings), int(capo_text or '0'))
                        if config[1] < 0:
                            raise ValueError('Invalid MusicXML capo')
                        if guitar_config is not None and guitar_config != config:
                            raise ValueError('Changing MusicXML guitar tuning or capo is not supported')
                        guitar_config = config
                elif item.tag == 'direction':
                    sound = item.find('sound')
                    if sound is not None and sound.get('tempo') is not None:
                        offset = int(item.findtext('offset', '0'))
                        if offset and not divisions: raise ValueError('MusicXML divisions are required')
                        tempos[cursor + (Fraction(offset, divisions) if offset else 0)] = Fraction(sound.get('tempo'))
                elif item.tag in ('backup', 'forward', 'note'):
                    if item.tag == 'note' and item.find('grace') is not None:
                        raise ValueError('MusicXML grace notes are not supported')
                    if not divisions: raise ValueError('MusicXML divisions are required before durations')
                    duration = Fraction(int(item.findtext('duration')), divisions)
                    if duration <= 0: raise ValueError('MusicXML duration must be positive')
                    if item.tag == 'backup':
                        cursor -= duration
                        if cursor < start: raise ValueError('MusicXML backup precedes measure')
                    elif item.tag == 'forward':
                        cursor += duration
                        end = max(end, cursor)
                    else:
                        chord = item.find('chord') is not None
                        if chord and last_start is None: raise ValueError('MusicXML chord has no preceding note')
                        note_start = last_start if chord else cursor
                        if not chord:
                            last_start = cursor
                            cursor += duration
                        end = max(end, note_start + duration, cursor)
                        pitch_node = item.find('pitch')
                        if pitch_node is not None:
                            note_source = note_sources[item]
                            alter = Fraction(pitch_node.findtext('alter', '0'))
                            if alter.denominator != 1: raise ValueError('Microtonal MusicXML pitches are not supported')
                            staff_number = int(item.findtext('staff', '1'))
                            if staves == 1 and staff_number != 1:
                                raise ValueError('Ambiguous MusicXML staff association')
                            if staves == 2 and (alternate_staff != 2 or staff_number not in (1, 2)):
                                raise ValueError('Ambiguous MusicXML staff association')
                            pitch = Pitch(pitch_node.findtext('step'), int(alter),
                                          int(pitch_node.findtext('octave')) + transpositions.get(staff_number, 0))
                            pitch.midi
                            if staves == 2:
                                tie_elements = item.findall('tie') or item.findall('./notations/tied')
                                types = tuple(sorted(tie.get('type') for tie in tie_elements))
                                paired_notes[staff_number][(note_start, duration, pitch.midi, types)] += 1
                                if staff_number == 1:
                                    continue
                            voice = item.findtext('voice', '1')
                            technical = item.find('./notations/technical')
                            string_text = technical.findtext('string') if technical is not None else None
                            fret_text = technical.findtext('fret') if technical is not None else None
                            if fret_text is not None and string_text is None:
                                raise ValueError('MusicXML fret requires a string')
                            string = int(string_text) if string_text is not None else None
                            fret = int(fret_text) if fret_text is not None else None
                            if fret is not None: max_fret = max(max_fret, fret)
                            constraint_source = note_source if string is not None else None
                            related_sources = ()
                            if string is not None and not 1 <= string <= 6 or fret is not None and fret < 0:
                                raise ValueError('Invalid MusicXML guitar string or fret')
                            key = (voice, pitch.step, pitch.accidental, pitch.octave, string)
                            types = {tie.get('type') for tie in (item.findall('tie') or item.findall('./notations/tied'))}
                            if 'stop' in types:
                                if key not in ties:
                                    matching = [old_key for old_key in ties if old_key[:4] == key[:4] and
                                                (string is None or old_key[4] is None)]
                                    if len(matching) != 1: raise ValueError('Unmatched or ambiguous MusicXML tie stop')
                                    key = matching[0]
                                if string is None: string = key[4]
                                old_start, old_duration, old_fret, old_source, old_constraint_source, old_related = ties.pop(key)
                                if old_start + old_duration != note_start: raise ValueError('Non-contiguous MusicXML tie')
                                if old_fret is not None and fret is not None and old_fret != fret:
                                    raise ValueError('Conflicting MusicXML tied guitar positions')
                                fret = fret if fret is not None else old_fret
                                if constraint_source is not None and old_constraint_source is not None:
                                    related_sources = (*old_related, old_constraint_source)
                                else:
                                    related_sources = old_related
                                    constraint_source = constraint_source or old_constraint_source
                                note_source = old_source
                                note_start, duration = old_start, old_duration + duration
                                key = (voice, pitch.step, pitch.accidental, pitch.octave, string)
                            if 'start' in types:
                                if key in ties: raise ValueError('Ambiguous MusicXML tie start')
                                ties[key] = (note_start, duration, fret, note_source, constraint_source, related_sources)
                            else:
                                note = SourcedMusic(Note(pitch, duration, 80), note_source)
                                if string is not None: note = constrain(note, string=string, fret=fret, _source=constraint_source,
                                                                        _related_sources=related_sources)
                                notes.append(Sequence((Rest(note_start), note)))
                        elif item.find('rest') is None:
                            raise ValueError('Unsupported MusicXML note without pitch or rest')
            position = end
        if ties: raise ValueError('Unclosed MusicXML tie')
        if staves == 2 and (alternate_staff != 2 or paired_notes[1] != paired_notes[2]):
            raise ValueError('Ambiguous MusicXML alternate staff association')
        if part.get('id') in saved_durations:
            source_duration, digest = saved_durations[part.get('id')]
            if digest != _part_digest(part):
                raise ValueError('Stale Sonqelra duration metadata; remove it after editing the part')
            if source_duration < 0 or source_duration > position or any(note.duration > source_duration for note in notes):
                raise ValueError('Invalid Sonqelra source duration')
            position = source_duration
        settings = None
        if part.get('id') in saved_settings:
            settings, digest = saved_settings[part.get('id')]
            if digest != _part_digest(part):
                raise ValueError('Stale Sonqelra tablature metadata; remove it after editing the part')
            if channel == 10: raise ValueError('Percussion tracks cannot use tablature')
            if guitar_config is not None and guitar_config != (settings.guitar.tuning, settings.guitar.capo):
                raise ValueError('Conflicting MusicXML guitar tuning and Sonqelra tablature metadata')
            if max_fret > settings.guitar.frets - settings.guitar.capo:
                raise ValueError('MusicXML fret exceeds Sonqelra guitar configuration')
            if (settings.display == 'standard_and_tab') != (staves == 2):
                raise ValueError('Conflicting MusicXML staves and Sonqelra tablature metadata')
            expected_clefs = ({'1': 'G', '2': 'TAB'} if settings.display == 'standard_and_tab' else
                              {'1': 'TAB' if settings.display == 'tab' else 'G'})
            clefs = {clef.get('number', '1'): clef.findtext('sign')
                     for clef in part.findall('./measure[1]/attributes/clef')}
            if clefs != expected_clefs or settings.display != 'standard' and guitar_config is None:
                raise ValueError('Conflicting MusicXML clefs or tuning and Sonqelra tablature metadata')
        elif guitar_config is not None:
            if channel == 10: raise ValueError('Percussion tracks cannot use tablature')
            tuning, capo = guitar_config
            settings = TablatureSettings(GuitarConfig(frets=max(22, capo + max_fret), tuning=tuning, capo=capo),
                                         display='standard_and_tab' if staves == 2 else 'tab')
        tracks.append(Track(Parallel((*notes, Rest(position))), _GM_INSTRUMENTS[program - 1], name, channel == 10,
                            tablature=settings))
    if not tracks: raise ValueError('MusicXML score contains no parts')
    return Score(tuple(tracks), root.findtext('./work/work-title') or root.findtext('movement-title') or Path(file).stem,
                 TempoMap(tuple(sorted(tempos.items()))), MeterMap(tuple(sorted(meters.items()))))
