"""Check a previously calculated arrangement against its current snapshot."""
from .model import TabConstraints, TabError, TabEventRef
from .solver import arrange_guitar


def validate_arrangement(score, index, arrangement):
    track = score.tracks[index]
    if (arrangement.track_index != index or arrangement.settings != track.tablature or
        arrangement.duration != track.music.duration or arrangement.events != tuple(track.music.iter_events()) or
        len(arrangement.positions) != len(arrangement.events)):
        raise TabError('TAB_STALE', 'arrangement does not match track snapshot')
    locks = {TabEventRef(index, i): TabConstraints(p.string, p.fret) for i, p in enumerate(arrangement.positions)}
    checked = arrange_guitar(score, index, locks)
    if checked.events != arrangement.events or checked.duration != arrangement.duration or checked.settings != arrangement.settings:
        raise TabError('TAB_STALE', 'track changed during validation')
