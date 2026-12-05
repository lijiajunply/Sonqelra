"""Exact deterministic dynamic programming for monophonic guitar."""
from fractions import Fraction
from typing import Mapping
from .model import TabArrangement, TabConstraints, TabError, TabEventRef
from .candidates import candidates
from .normalize import normalize_track


def arrange_guitar(score, track_index=0, constraints: Mapping[TabEventRef, TabConstraints] | None = None):
    if not 0 <= track_index < len(score.tracks):
        raise TabError('TAB_TRACK', 'track index out of range')
    track = score.tracks[track_index]
    if track.tablature is None:
        raise TabError('TAB_SETTINGS', 'track has no tablature settings')
    events, ordered = normalize_track(track, track_index)
    constraints = constraints or {}
    for ref in constraints:
        if ref.track_index != track_index or not 0 <= ref.event_index < len(events):
            raise TabError('TAB_REFERENCE', 'constraint refers to an unknown event', ref)
    previous_end = Fraction(0)
    paths = {}  # position -> (cost, lexicographic path)
    for index, event in ordered:
        ref = TabEventRef(track_index, index)
        if event.start < 0 or event.duration <= 0 or event.start + event.duration > track.music.duration:
            raise TabError('TAB_EVENT', 'event outside track duration', ref)
        if event.start < previous_end:
            raise TabError('TAB_OVERLAP', 'overlapping notes are not supported', ref)
        try:
            choices = candidates(event.pitch.midi, track.tablature.guitar)
        except ValueError as exc:
            raise TabError('TAB_PITCH', str(exc), ref) from exc
        if not choices:
            raise TabError('TAB_RANGE', 'pitch outside guitar range', ref)
        constraint = constraints.get(ref)
        if constraint:
            if constraint.fret is not None and constraint.string is None:
                raise TabError('TAB_CONSTRAINT', 'fret requires a string', ref)
            choices = tuple(p for p in choices if (constraint.string is None or p.string == constraint.string)
                            and (constraint.fret is None or p.fret == constraint.fret))
            if not choices:
                raise TabError('TAB_CONSTRAINT', 'position does not match pitch or guitar', ref)
        # Rest of any positive length begins a new phrase; previous cost remains,
        # but no movement cost crosses the gap. Lexicographic path breaks ties.
        next_paths = {}
        for pos in choices:
            local = pos.fret
            if paths:
                alternatives = [(cost + local + (0 if event.start > previous_end else
                                  2 * abs(pos.fret - old.fret) + abs(pos.string - old.string)), path + (pos,))
                                for old, (cost, path) in paths.items()]
                next_paths[pos] = min(alternatives)
            else:
                next_paths[pos] = (local, (pos,))
        paths = next_paths
        previous_end = event.start + event.duration
    cost, path = min(paths.values()) if paths else (0, ())
    positions = [None] * len(events)
    for (index, _), position in zip(ordered, path):
        positions[index] = position
    return TabArrangement(track_index, track.tablature, Fraction(track.music.duration), events, tuple(positions), cost)

