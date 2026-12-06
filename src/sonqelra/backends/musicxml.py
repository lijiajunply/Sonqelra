"""Export Sonqelra scores as MusicXML 4.0 partwise documents."""

from fractions import Fraction
from math import lcm
from pathlib import Path
import hashlib
import json
from xml.etree import ElementTree as ET

from sonqelra.core import Event, Score


def _child(parent, name, value=None, **attributes):
    element = ET.SubElement(parent, name, attributes)
    if value is not None:
        element.text = str(value)
    return element


def _xml_pitch(pitch, octave_shift=0):
    """Keep MusicXML's 0..9 octave while preserving the represented pitch."""
    octave = pitch.octave + octave_shift
    bounded = min(9, max(0, octave))
    return pitch.step, pitch.accidental + 12 * (octave - bounded), bounded


def _part_digest(part):
    """Hash the measure timeline, independent of notation and fingering."""
    def pack(value):
        return f'{len(value.encode("utf-8"))}:{value}'
    tokens = []
    for measure in part.findall('measure'):
        tokens.append('measure')
        for item in measure:
            if item.tag == 'attributes' and item.find('divisions') is not None:
                tokens.extend(('divisions', (item.findtext('divisions') or '').strip()))
            elif item.tag in ('backup', 'forward'):
                tokens.extend((item.tag, (item.findtext('duration') or '').strip()))
            elif item.tag == 'note':
                tokens.extend(('note', (item.findtext('duration') or '').strip(),
                               'chord' if item.find('chord') is not None else '',
                               'rest' if item.find('rest') is not None else 'pitched',
                               (item.findtext('voice') or '1').strip(),
                               (item.findtext('staff') or '1').strip()))
    return hashlib.sha256(''.join(map(pack, tokens)).encode('utf-8')).hexdigest()


def sonqelra_to_musicxml(score: Score, file: str | Path, *, tablature=None) -> None:
    """Write a MusicXML score, preserving exact musical timing.

    Meter changes must fall at bar boundaries. MIDI controls and pitch bends
    are not represented; percussion is written as pitched notes.
    """
    from sonqelra.tablature import arrange_polyphonic, validate_arrangement, TabError, TabEventRef, music_constraints
    arrangements = {}
    supplied = tablature or {}
    for index, arrangement in supplied.items():
        if not 0 <= index < len(score.tracks) or score.tracks[index].tablature is None:
            raise ValueError("Invalid tablature track index")
        validate_arrangement(score, index, arrangement)
    for index, track in enumerate(score.tracks):
        if track.tablature is not None:
            if index in supplied:
                arrangements[index] = supplied[index]
            else:
                result = arrange_polyphonic(score, index)
                if result.arrangement is None:
                    code = 'TAB_BUDGET_EXHAUSTED' if result.status == 'budget_exhausted' else 'TAB_NO_SOLUTION'
                    diagnostic = result.diagnostics[0] if result.diagnostics else None
                    raise TabError(code, 'unable to arrange guitar track',
                                   diagnostic.ref if diagnostic else None,
                                   diagnostic.source if diagnostic else None,
                                   diagnostic.related if diagnostic else (),
                                   diagnostic.note_source if diagnostic else None)
                arrangements[index] = result.arrangement
    events = [list(arrangements[i].events) if i in arrangements else list(track.music.iter_events())
              for i, track in enumerate(score.tracks)]
    end = max((Fraction(track.music.duration) for track in score.tracks), default=Fraction(0))
    metadata_end = max(score.tempo_map.tempo[-1][0], score.meter_map.meter[-1][0])
    meters = score.meter_map.meter
    bars = []
    position = Fraction(0)
    meter_index = 0
    while not bars or position < end or position <= metadata_end:
        if meter_index + 1 < len(meters) and meters[meter_index + 1][0] == position:
            meter_index += 1
        signature = meters[meter_index][1]
        bar_end = position + Fraction(4 * signature.numerator, signature.denominator)
        if meter_index + 1 < len(meters) and meters[meter_index + 1][0] < bar_end:
            raise ValueError("MusicXML meter changes must fall on measure boundaries")
        bars.append((position, bar_end, signature, meter_index))
        position = bar_end

    times = [end, *(p for p, _ in score.tempo_map.tempo), *(p for p, _ in meters)]
    for start, stop, _, _ in bars:
        times.extend((start, stop))
    for track_events in events:
        for event in track_events:
            if event.start < 0 or event.start + event.duration > end:
                raise ValueError("Event lies outside the score duration")
            times.extend((Fraction(event.start), Fraction(event.duration)))
    divisions = lcm(*(Fraction(t).denominator for t in times))

    root = ET.Element("score-partwise", version="4.0")
    _child(_child(root, "work"), "work-title", score.title)
    identification = _child(root, 'identification')
    miscellaneous = _child(identification, 'miscellaneous')
    part_list = _child(root, "part-list")
    for index, track in enumerate(score.tracks, 1):
        part_info = _child(part_list, "score-part", id=f"P{index}")
        _child(part_info, "part-name", track.name)
        instrument = _child(part_info, "score-instrument", id=f"I{index}")
        _child(instrument, "instrument-name", track.instrument)
        try:
            program = track.instrument_to_midi_program()
        except ValueError:
            pass
        else:
            midi = _child(part_info, "midi-instrument", id=f"I{index}")
            _child(midi, "midi-program", program + 1)

    for index, track_events in enumerate(events, 1):
        part = _child(root, "part", id=f"P{index}")
        arrangement = arrangements.get(index - 1)
        declared_positions = music_constraints(score.tracks[index - 1].music, index - 1) if arrangement is None else {}
        display = arrangement.settings.display if arrangement else None
        dual = display == 'standard_and_tab'
        # Conventional guitar notation is written an octave higher. At the
        # MIDI upper boundary use concert-octave notation to avoid octave 10.
        written_shift = 1 if arrangement and all(e.pitch.octave < 9 for e in track_events) else 0
        voices = []
        ends: list[Fraction] = []
        for event_index, event in sorted(enumerate(track_events), key=lambda pair: (pair[1].start, pair[1].pitch.midi, pair[0])):
            chord_voice = next((i for i, voice in enumerate(voices)
                                if arrangement and voice[-1][1].start == event.start and
                                voice[-1][1].duration == event.duration), None)
            voice = chord_voice if chord_voice is not None else next(
                (i for i, last in enumerate(ends) if last <= event.start), len(ends))
            if voice == len(ends):
                voices.append([])
                ends.append(Fraction(0))
            voices[voice].append((event_index, event))
            ends[voice] = event.start + event.duration
        if not voices:
            voices.append([])
        for number, (start, stop, signature, meter_index) in enumerate(bars, 1):
            measure = _child(part, "measure", number=str(number))
            if number == 1 or meters[meter_index][0] == start:
                attributes = _child(measure, "attributes")
                if number == 1:
                    _child(attributes, "divisions", divisions)
                time = _child(attributes, "time")
                _child(time, "beats", signature.numerator)
                _child(time, "beat-type", signature.denominator)
                if number == 1:
                    if dual:
                        _child(attributes, "staves", 2)
                    if not arrangement or display != 'tab':
                        clef = _child(attributes, "clef", **({'number': '1'} if dual else {}))
                        _child(clef, "sign", "G")
                        _child(clef, "line", 2)
                    if arrangement and display != 'standard':
                        clef = _child(attributes, "clef", **({'number': '2'} if dual else {}))
                        _child(clef, "sign", "TAB")
                        _child(clef, "line", 5)
                        details = _child(attributes, "staff-details", **({'number': '2'} if dual else {}))
                        if dual:
                            _child(details, "staff-type", "alternate")
                        _child(details, "staff-lines", 6)
                        for string, midi in enumerate(arrangement.settings.guitar.tuning, 1):
                            from sonqelra.core import Pitch
                            pitch = Pitch.from_midi(midi)
                            step, alter, octave = _xml_pitch(pitch)
                            tuning = _child(details, "staff-tuning", line=str(7 - string))
                            _child(tuning, "tuning-step", step)
                            if alter:
                                _child(tuning, "tuning-alter", alter)
                            _child(tuning, "tuning-octave", octave)
                        if arrangement.settings.guitar.capo:
                            _child(details, "capo", arrangement.settings.guitar.capo)
                    if arrangement and display != 'tab':
                        transpose = _child(attributes, 'transpose', **({'number': '1'} if dual else {}))
                        _child(transpose, 'chromatic', 0)
                        _child(transpose, 'octave-change', -written_shift)
            for tempo_start, bpm in score.tempo_map.tempo:
                if start <= tempo_start < stop:
                    direction = _child(measure, "direction")
                    dtype = _child(direction, "direction-type")
                    metronome = _child(dtype, "metronome")
                    _child(metronome, "beat-unit", "quarter")
                    _child(metronome, "per-minute", format(float(bpm), ".15g"))
                    if tempo_start != start:
                        _child(direction, "offset", int((tempo_start - start) * divisions))
                    _child(direction, "sound", tempo=format(float(bpm), ".15g"))
            for staff_index in range(1, 3 if dual else 2):
              for voice_index, voice in enumerate(voices, 1):
                if voice_index > 1 or staff_index > 1:
                    _child(_child(measure, "backup"), "duration", int((stop - start) * divisions))
                cursor = start
                previous = None
                staff = staff_index if dual else None
                written_octave = written_shift if arrangement and (display == 'standard' or dual and staff_index == 1) else 0
                xml_voice = voice_index + (len(voices) if dual and staff_index == 2 else 0)
                for event_index, event in voice:
                    event_end = event.start + event.duration
                    if event.start >= stop or event_end <= start:
                        continue
                    onset, offset = max(start, event.start), min(stop, event_end)
                    if onset > cursor:
                        _write_note(measure, None, onset - cursor, divisions, xml_voice, staff=staff)
                    chord = previous is not None and previous.start == event.start and previous.duration == event.duration
                    _write_note(measure, event, offset - onset, divisions, xml_voice,
                                event.start < onset, event_end > offset,
                                (arrangement.positions[event_index] if not (dual and staff_index == 1) else None)
                                if arrangement else declared_positions.get(TabEventRef(index - 1, event_index)),
                                chord=chord, staff=staff, written_octave=written_octave,
                                silent=dual and staff_index == 2)
                    cursor = offset
                    previous = event
                if cursor < stop:
                    _write_note(measure, None, stop - cursor, divisions, xml_voice, staff=staff)
    # Full bar padding is needed for the existing notation path. Record each
    # shorter source track duration with a checksum, so our importer can
    # distinguish padding from an intentional trailing rest without trusting
    # metadata that survived an external score edit.
    for i, (track, part) in enumerate(zip(score.tracks, root.findall('part')), 1):
        duration = Fraction(track.music.duration)
        if duration != bars[-1][1]:
            field = ET.SubElement(miscellaneous, 'miscellaneous-field', {'name': f'sonqelra:part-duration:P{i}'})
            field.text = f'{duration}|{_part_digest(part)}'
        settings = track.tablature
        if settings is not None:
            config = {'version': 1, 'frets': settings.guitar.frets, 'tuning': settings.guitar.tuning,
                      'capo': settings.guitar.capo, 'display': settings.display,
                      'min_fret': settings.min_fret, 'max_fret': settings.max_fret,
                      'preferred_fret': settings.preferred_fret, 'prefer_open': settings.prefer_open,
                      'shift_cost': settings.shift_cost}
            field = ET.SubElement(miscellaneous, 'miscellaneous-field', {'name': f'sonqelra:tablature:P{i}'})
            field.text = json.dumps(config, separators=(',', ':')) + '|' + _part_digest(part)
    if not list(miscellaneous):
        root.remove(identification)
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(file, encoding="utf-8", xml_declaration=True)


def _write_note(measure, event, duration, divisions, voice, tie_stop=False, tie_start=False, position=None, *, chord=False, staff=None, written_octave=False, silent=False):
    note = _child(measure, "note")
    if silent and event is not None:
        _child(note, 'cue')
    if chord:
        _child(note, "chord")
    if event is None:
        _child(note, "rest")
    else:
        pitch = _child(note, "pitch")
        step, alter, octave = _xml_pitch(event.pitch, int(written_octave))
        _child(pitch, "step", step)
        if alter:
            _child(pitch, "alter", alter)
        _child(pitch, "octave", octave)
    _child(note, "duration", int(duration * divisions))
    if tie_stop and not silent:
        _child(note, "tie", type="stop")
    if tie_start and not silent:
        _child(note, "tie", type="start")
    _child(note, "voice", voice)
    types = [("maxima", 32), ("long", 16), ("breve", 8), ("whole", 4),
             ("half", 2), ("quarter", 1), ("eighth", Fraction(1, 2)),
             ("16th", Fraction(1, 4)), ("32nd", Fraction(1, 8)),
             ("64th", Fraction(1, 16)), ("128th", Fraction(1, 32)),
             ("256th", Fraction(1, 64)), ("512th", Fraction(1, 128)),
             ("1024th", Fraction(1, 256))]
    chosen = None
    for name, base in types:
        for dots, multiplier in ((0, 1), (1, Fraction(3, 2)), (2, Fraction(7, 4)), (3, Fraction(15, 8))):
            if duration == base * multiplier:
                chosen = (name, dots, None)
                break
        if chosen:
            break
    if chosen is None:
        name, base = min(types, key=lambda item: abs(Fraction(duration) / item[1] - 1))
        ratio = Fraction(duration) / base
        chosen = (name, 0, ratio)
    _child(note, "type", chosen[0], **({'size': 'full'} if silent and event is not None else {}))
    for _ in range(chosen[1]):
        _child(note, "dot")
    if chosen[2] is not None:
        modification = _child(note, "time-modification")
        _child(modification, "actual-notes", chosen[2].denominator)
        _child(modification, "normal-notes", chosen[2].numerator)
    if staff is not None:
        _child(note, 'staff', staff)
    if position is not None and position.string is None:
        position = None
    if tie_stop or tie_start or position is not None:
        notations = _child(note, "notations")
        if tie_stop:
            _child(notations, "tied", type="stop")
        if tie_start:
            _child(notations, "tied", type="start")

        if position is not None:
            technical = _child(notations, "technical")
            _child(technical, "string", position.string)
            if position.fret is not None:
                _child(technical, "fret", position.fret)
