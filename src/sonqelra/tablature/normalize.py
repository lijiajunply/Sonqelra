"""Snapshot events while preserving their original expansion identities."""
from .model import TabError, TabEventRef


def normalize_track(track, track_index):
    if track.music.duration < 0:
        raise TabError('TAB_EVENT', 'negative track duration')
    events = tuple(track.music.iter_events())
    for index, event in enumerate(events):
        try:
            event.pitch.midi
        except ValueError as exc:
            raise TabError('TAB_PITCH', str(exc), TabEventRef(track_index, index)) from exc
    ordered = sorted(enumerate(events), key=lambda pair: (pair[1].start, pair[1].pitch.midi, pair[0]))
    return events, ordered
