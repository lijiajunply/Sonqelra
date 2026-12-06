"""Composition-aware guitar constraints without changing the Music protocol.

Unknown Music subclasses are opaque leaves: their existing iter_events contract
continues to determine both event order and duration.
"""
from dataclasses import dataclass

from sonqelra.core.base import Music
from sonqelra.core.compose import Parallel, Repeat, Sequence, Transpose

from .model import TabConstraints, TabError, TabEventRef, TabRelatedEvent


@dataclass(frozen=True)
class ConstrainedMusic(Music):
    source: Music
    constraint: TabConstraints

    @property
    def duration(self):
        return self.source.duration

    def iter_events(self):
        yield from self.source.iter_events()


@dataclass(frozen=True)
class SourcedMusic(Music):
    source: Music
    location: object

    @property
    def duration(self):
        return self.source.duration

    def iter_events(self):
        yield from self.source.iter_events()


@dataclass(frozen=True)
class UnconstrainedMusic(Music):
    """Explicitly discard constraints inside a fragment, preserving its events."""
    source: Music

    @property
    def duration(self):
        return self.source.duration

    def iter_events(self):
        yield from self.source.iter_events()


def retab(music: Music) -> UnconstrainedMusic:
    """Allow new fingering for a fragment; constraints added outside still apply."""
    if not isinstance(music, Music):
        raise TypeError('retab expects Music')
    return UnconstrainedMusic(music)


def constrain(music: Music, *, string: int | None = None, fret: int | None = None,
              min_fret: int | None = None, max_fret: int | None = None, _source=None,
              _related_sources=()) -> ConstrainedMusic:
    """Apply hard string, position, or fret-range constraints to a fragment."""
    if string is not None and (not isinstance(string, int) or isinstance(string, bool) or not 1 <= string <= 6):
        raise ValueError('string must be an integer from 1 to 6')
    for name, value in (('fret', fret), ('min_fret', min_fret), ('max_fret', max_fret)):
        if value is not None and (type(value) is not int or not 0 <= value <= 2**31 - 1):
            raise ValueError(f'{name} must be a non-negative 32-bit integer')
    if fret is not None and string is None:
        raise ValueError('fret requires a string')
    if all(value is None for value in (string, fret, min_fret, max_fret)):
        raise ValueError('at least one guitar constraint is required')
    if min_fret is not None and max_fret is not None and min_fret > max_fret:
        raise ValueError('min_fret must not exceed max_fret')
    if fret is not None and (min_fret is not None and fret < min_fret or max_fret is not None and fret > max_fret):
        raise ValueError('fret must be inside the hard fret range')
    return ConstrainedMusic(music, TabConstraints(string, fret, min_fret, max_fret, source=_source,
                                                  related_sources=tuple(_related_sources)))


def _merge(left, right):
    if left is None:
        return right
    if right is None:
        return left
    if (left.string is not None and right.string is not None and left.string != right.string or
        left.fret is not None and right.fret is not None and left.fret != right.fret):
        raise TabError('TAB_CONSTRAINT', 'conflicting constraints on the same event')
    lower = max((v for v in (left.min_fret, right.min_fret) if v is not None), default=None)
    upper = min((v for v in (left.max_fret, right.max_fret) if v is not None), default=None)
    fret = left.fret if left.fret is not None else right.fret
    if lower is not None and upper is not None and lower > upper or fret is not None and (
            lower is not None and fret < lower or upper is not None and fret > upper):
        raise TabError('TAB_CONSTRAINT', 'conflicting constraints on the same event')
    primary = right.source or left.source
    sources = []
    for source in (left.source, *left.related_sources, right.source, *right.related_sources):
        if source is not None and source != primary and source not in sources:
            sources.append(source)
    return TabConstraints(left.string if left.string is not None else right.string, fret,
                          lower, upper, source=primary, related_sources=tuple(sources))


def validate_constraint(constraint, reference):
    if not isinstance(constraint, TabConstraints):
        raise TabError('TAB_CONSTRAINT', 'expected TabConstraints', reference)
    def fail(message):
        raise TabError('TAB_CONSTRAINT', message, reference, constraint.source)
    if constraint.string is not None and (type(constraint.string) is not int or not 1 <= constraint.string <= 6):
        fail('string must be an integer from 1 to 6')
    for name in ('fret', 'min_fret', 'max_fret'):
        value = getattr(constraint, name)
        if value is not None and (type(value) is not int or not 0 <= value <= 2**31 - 1):
            fail(f'{name} must be a non-negative 32-bit integer')
    if constraint.fret is not None and constraint.string is None:
        fail('fret requires a string')
    if (constraint.min_fret is not None and constraint.max_fret is not None and
            constraint.min_fret > constraint.max_fret):
        fail('min_fret must not exceed max_fret')
    if constraint.fret is not None and ((constraint.min_fret is not None and constraint.fret < constraint.min_fret) or
                                        (constraint.max_fret is not None and constraint.fret > constraint.max_fret)):
        fail('fret must be inside the hard fret range')


def _expanded_constraints(music, inherited=()):
    # Exact types are intentional: subclasses may override iter_events.
    if type(music) is ConstrainedMusic:
        yield from _expanded_constraints(music.source, (*inherited, music.constraint))
    elif type(music) is UnconstrainedMusic:
        for _ in music.source.iter_events():
            yield inherited
    elif type(music) is SourcedMusic:
        yield from _expanded_constraints(music.source, inherited)
    elif type(music) in (Sequence, Parallel):
        for child in music.children:
            yield from _expanded_constraints(child, inherited)
    elif type(music) is Repeat:
        for _ in range(music.count):
            yield from _expanded_constraints(music.source, inherited)
    elif type(music) is Transpose:
        yield from _expanded_constraints(music.source, inherited)
    else:
        for _ in music.iter_events():
            yield inherited


def music_constraints(music: Music, track_index: int = 0):
    """Return locks keyed by the same occurrence indices as iter_events()."""
    result = {}
    for i, constraints in enumerate(_expanded_constraints(music)):
        reference = TabEventRef(track_index, i)
        merged = None
        for constraint in constraints:
            validate_constraint(constraint, reference)
            try:
                merged = _merge(merged, constraint)
            except TabError as exc:
                related = (() if merged is None else tuple(TabRelatedEvent(reference, source)
                    for source in (merged.source, *merged.related_sources) if source is not None))
                related += tuple(TabRelatedEvent(reference, source) for source in constraint.related_sources)
                raise TabError('TAB_CONSTRAINT', 'conflicting constraints on the same event',
                               reference, constraint.source, related) from exc
        if merged is not None:
            result[reference] = merged
    return result


def _expanded_sources(music, inherited=None):
    if type(music) is SourcedMusic:
        yield from _expanded_sources(music.source, music.location)
    elif type(music) is UnconstrainedMusic:
        yield from _expanded_sources(music.source, inherited)
    elif type(music) is ConstrainedMusic:
        yield from _expanded_sources(music.source, inherited)
    elif type(music) in (Sequence, Parallel):
        for child in music.children:
            yield from _expanded_sources(child, inherited)
    elif type(music) is Repeat:
        for _ in range(music.count):
            yield from _expanded_sources(music.source, inherited)
    elif type(music) is Transpose:
        yield from _expanded_sources(music.source, inherited)
    else:
        for _ in music.iter_events():
            yield inherited


def music_sources(music: Music, track_index: int = 0):
    return {TabEventRef(track_index, i): source for i, source in enumerate(_expanded_sources(music))
            if source is not None}
