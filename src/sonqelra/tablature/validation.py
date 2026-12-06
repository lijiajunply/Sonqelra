"""Check a previously calculated arrangement against its current snapshot."""
from .model import TabError, TabEventRef
from .candidates import candidates
from .annotations import music_constraints


def validate_arrangement(score, index, arrangement):
    if type(index) is not int or not 0 <= index < len(score.tracks):
        raise TabError('TAB_TRACK', 'track index out of range')
    track = score.tracks[index]
    if (arrangement.track_index != index or arrangement.settings != track.tablature or
        arrangement.duration != track.music.duration or arrangement.events != tuple(track.music.iter_events()) or
        len(arrangement.positions) != len(arrangement.events)):
        raise TabError('TAB_STALE', 'arrangement does not match track snapshot')
    declared = music_constraints(track.music, index)
    if arrangement.declarations != tuple(declared.get(TabEventRef(index, i)) for i in range(len(arrangement.events))):
        raise TabError('TAB_STALE', 'arrangement constraints do not match track snapshot')
    if arrangement.effective_constraints is None or len(arrangement.effective_constraints) != len(arrangement.events):
        raise TabError('TAB_STALE', 'arrangement has no effective constraint snapshot')
    ordered = sorted(enumerate(arrangement.events), key=lambda pair: (pair[1].start, pair[1].pitch.midi, pair[0]))
    active = []
    for i, event in ordered:
        ref = TabEventRef(index, i)
        pos = arrangement.positions[i]
        if event.start < 0 or event.duration <= 0 or event.start + event.duration > arrangement.duration:
            raise TabError('TAB_EVENT', 'event outside track duration', ref)
        if pos not in candidates(event.pitch.midi, arrangement.settings.guitar):
            raise TabError('TAB_CONSTRAINT', 'position does not match pitch or guitar', ref)
        if pos.fret < arrangement.settings.min_fret or (arrangement.settings.max_fret is not None and
                                                        pos.fret > arrangement.settings.max_fret):
            raise TabError('TAB_CONSTRAINT', 'position violates the hard fret range', ref)
        for constraint in (declared.get(ref), arrangement.effective_constraints[i]):
            if constraint and ((constraint.string is not None and pos.string != constraint.string) or
                               (constraint.fret is not None and pos.fret != constraint.fret) or
                               (constraint.min_fret is not None and pos.fret < constraint.min_fret) or
                               (constraint.max_fret is not None and pos.fret > constraint.max_fret)):
                raise TabError('TAB_CONSTRAINT', 'position does not satisfy declared constraint', ref, constraint.source)
        active = [(end, string) for end, string in active if end > event.start]
        if any(string == pos.string for _, string in active):
            raise TabError('TAB_STRING_CONFLICT', 'overlapping notes occupy the same string', ref)
        active.append((event.start + event.duration, pos.string))
    if tuple(track.music.iter_events()) != arrangement.events:
        raise TabError('TAB_STALE', 'track changed during validation')
