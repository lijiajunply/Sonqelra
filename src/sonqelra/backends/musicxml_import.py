"""Import the timed notes of a MusicXML partwise score."""
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat

from sonqelra.core import Note, Parallel, Pitch, Rest, Sequence
from sonqelra.core.work import Score, Track, TempoMap, MeterMap, TimeSignature, _GM_INSTRUMENTS
from sonqelra.tablature import constrain, TabSourcePosition, TabSourceSpan
from sonqelra.tablature.annotations import SourcedMusic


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
        for measure in part.findall('measure'):
            start = position
            cursor = start
            end = start
            last_start = None
            for item in measure:
                if item.tag == 'attributes':
                    value = item.findtext('divisions')
                    if value is not None:
                        divisions = int(value)
                        if divisions <= 0: raise ValueError('MusicXML divisions must be positive')
                    time = item.find('time')
                    if time is not None:
                        meters[cursor] = TimeSignature(int(time.findtext('beats')), int(time.findtext('beat-type')))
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
                            pitch = Pitch(pitch_node.findtext('step'), int(alter), int(pitch_node.findtext('octave')))
                            pitch.midi
                            voice = item.findtext('voice', '1')
                            technical = item.find('./notations/technical')
                            string_text = technical.findtext('string') if technical is not None else None
                            fret_text = technical.findtext('fret') if technical is not None else None
                            if fret_text is not None and string_text is None:
                                raise ValueError('MusicXML fret requires a string')
                            string = int(string_text) if string_text is not None else None
                            fret = int(fret_text) if fret_text is not None else None
                            constraint_source = note_source if string is not None else None
                            related_sources = ()
                            if string is not None and not 1 <= string <= 6 or fret is not None and fret < 0:
                                raise ValueError('Invalid MusicXML guitar string or fret')
                            key = (voice, pitch.step, pitch.accidental, pitch.octave, string)
                            types = {tie.get('type') for tie in item.findall('tie')}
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
        tracks.append(Track(Parallel((*notes, Rest(position))), _GM_INSTRUMENTS[program - 1], name, channel == 10))
    if not tracks: raise ValueError('MusicXML score contains no parts')
    return Score(tuple(tracks), root.findtext('./work/work-title') or root.findtext('movement-title') or Path(file).stem,
                 TempoMap(tuple(sorted(tempos.items()))), MeterMap(tuple(sorted(meters.items()))))
