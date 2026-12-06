"""Budgeted, deterministic search over simultaneous guitar string occupancy."""
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Mapping

from .candidates import candidates
from .model import TabArrangement, TabConstraints, TabDiagnostic, TabRelatedEvent, TabError, TabEventRef
from .normalize import normalize_track
from .annotations import music_constraints, music_sources, validate_constraint, _merge


@dataclass(frozen=True)
class SearchResult:
    status: str
    arrangement: TabArrangement | None
    optimal: bool
    expansions: int
    candidates: int = 0
    pruned_candidates: int = 0
    pruned_states: int = 0
    diagnostics: tuple[TabDiagnostic, ...] = ()
    states_generated: int = 0
    peak_states: int = 0


def arrange_polyphonic(score, track_index=0, constraints: Mapping[TabEventRef, TabConstraints] | None = None,
                       *, max_expansions=100000, max_candidates=None, max_states=None):
    """Search in stable event order; ends are released before equal-time starts.

    The integer cost extends phase one's sequential cost: each note contributes
    its fret and adjacent attacks add movement, except across a positive rest.
    Limits are deterministic counts. Candidate and state pruning can produce a
    legal but unproven result; a pruned search cannot prove unsatisfiability.
    """
    if not isinstance(max_expansions, int) or isinstance(max_expansions, bool) or max_expansions < 0:
        raise ValueError('max_expansions must be a non-negative integer')
    for name, limit in (('max_candidates', max_candidates), ('max_states', max_states)):
        if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool) or limit < 0):
            raise ValueError(f'{name} must be a non-negative integer or None')
    if type(track_index) is not int or not 0 <= track_index < len(score.tracks):
        raise TabError('TAB_TRACK', 'track index out of range')
    track = score.tracks[track_index]
    if track.tablature is None:
        raise TabError('TAB_SETTINGS', 'track has no tablature settings')
    events, ordered = normalize_track(track, track_index)
    sources = music_sources(track.music, track_index)
    try:
        music_declared = music_constraints(track.music, track_index)
    except TabError as exc:
        diagnostic = exc.diagnostic
        related = tuple(replace(item, note_source=sources.get(item.ref)) for item in diagnostic.related)
        raise TabError(diagnostic.code, diagnostic.message, diagnostic.ref, diagnostic.source, related,
                       sources.get(diagnostic.ref)) from exc
    declared = dict(music_declared)
    for ref, constraint in declared.items():
        validate_constraint(constraint, ref)
    for ref, constraint in (constraints or {}).items():
        if not isinstance(ref, TabEventRef) or ref.track_index != track_index or not 0 <= ref.event_index < len(events):
            raise TabError('TAB_REFERENCE', 'constraint refers to an unknown event', ref)
        validate_constraint(constraint, ref)
        try:
            declared[ref] = _merge(declared.get(ref), constraint)
        except TabError as exc:
            previous = declared.get(ref)
            related = (() if previous is None else tuple(TabRelatedEvent(ref, source, sources.get(ref))
                       for source in (previous.source, *previous.related_sources) if source is not None))
            related += tuple(TabRelatedEvent(ref, source, sources.get(ref)) for source in constraint.related_sources)
            raise TabError('TAB_CONSTRAINT', 'conflicting constraints on the same event',
                           ref, constraint.source or sources.get(ref), related, sources.get(ref)) from exc
    constraints = declared
    choices = []
    candidate_count = 0
    pruned_candidates = 0
    for index, event in ordered:
        ref = TabEventRef(track_index, index)
        if event.start < 0 or event.duration <= 0 or event.start + event.duration > track.music.duration:
            raise TabError('TAB_EVENT', 'event outside track duration', ref)
        try:
            options = candidates(event.pitch.midi, track.tablature.guitar)
        except ValueError as exc:
            raise TabError('TAB_PITCH', str(exc), ref) from exc
        if not options:
            raise TabError('TAB_RANGE', 'pitch outside guitar range', ref, sources.get(ref), note_source=sources.get(ref))
        constraint = constraints.get(ref)
        if constraint:
            if constraint.fret is not None and constraint.string is None:
                raise TabError('TAB_CONSTRAINT', 'fret requires a string', ref)
            options = tuple(p for p in options if (constraint.string is None or p.string == constraint.string)
                            and (constraint.fret is None or p.fret == constraint.fret)
                            and (constraint.min_fret is None or p.fret >= constraint.min_fret)
                            and (constraint.max_fret is None or p.fret <= constraint.max_fret))
            if not options:
                raise TabError('TAB_CONSTRAINT', 'position does not match pitch or guitar', ref, constraint.source or sources.get(ref),
                               (TabRelatedEvent(ref, source, sources.get(ref)) for source in constraint.related_sources),
                               note_source=sources.get(ref))
        options = tuple(p for p in options if p.fret >= track.tablature.min_fret and
                        (track.tablature.max_fret is None or p.fret <= track.tablature.max_fret))
        if not options:
            if constraint:
                raise TabError('TAB_CONSTRAINT', 'position violates the hard fret range', ref, constraint.source or sources.get(ref),
                               (TabRelatedEvent(ref, source, sources.get(ref)) for source in constraint.related_sources),
                               note_source=sources.get(ref))
            raise TabError('TAB_RANGE', 'pitch has no position in the hard fret range', ref, sources.get(ref),
                           note_source=sources.get(ref))
        candidate_count += len(options)
        if max_candidates is not None and len(options) > max_candidates:
            pruned_candidates += len(options) - max_candidates
            options = options[:max_candidates]
        choices.append(options)

    # State is (cost, chosen positions). Paths are processed lexicographically;
    # equivalent active assignments and previous position retain only the best.
    states = {((), None): (0, ())}
    expansions = 0
    pruned_states = 0
    states_generated = 0
    peak_states = 1
    previous_end = Fraction(0)
    def result(status, arrangement=None, optimal=False, ref=None, related=()):
        if status == 'no_solution':
            constraint = declared.get(ref)
            if constraint:
                related = (*related, *(TabRelatedEvent(ref, source, sources.get(ref)) for source in constraint.related_sources))
            diagnostics = (TabDiagnostic('TAB_NO_SOLUTION', 'no legal string assignment', ref,
                                         constraint.source if constraint and constraint.source else sources.get(ref),
                                         tuple(related), sources.get(ref)),)
        else:
            diagnostics = (() if optimal else (TabDiagnostic('TAB_BUDGET_EXHAUSTED',
                           'search was limited before optimality or infeasibility was proven'),))
        if arrangement is not None:
            arrangement = replace(arrangement, optimal=optimal, diagnostics=diagnostics)
        return SearchResult(status, arrangement, optimal, expansions, candidate_count,
                            pruned_candidates, pruned_states, diagnostics, states_generated, peak_states)

    def make_arrangement(cost, path):
        positions = [None] * len(events)
        for (index, _), pos in zip(ordered, path):
            positions[index] = pos
        return TabArrangement(track_index, track.tablature, Fraction(track.music.duration),
                              events, tuple(positions), cost,
                              declarations=tuple(music_declared.get(TabEventRef(track_index, i))
                                                 for i in range(len(events))),
                              effective_constraints=tuple(declared.get(TabEventRef(track_index, i))
                                                          for i in range(len(events))))

    for step, (event_index, event) in enumerate(ordered):
        next_states = {}
        for (active, previous), (cost, path) in sorted(states.items(), key=lambda item: (item[1][0], item[1][1])):
            active = tuple((i, p) for i, p in active
                           if ordered[i][1].start + ordered[i][1].duration > event.start)
            occupied = {p.string for _, p in active}
            for pos in choices[step]:
                if pos.string in occupied:
                    continue
                if expansions >= max_expansions:
                    states_generated += len(next_states)
                    peak_states = max(peak_states, len(next_states))
                    if step == len(ordered) - 1 and next_states:
                        cost, path = min(next_states.values())
                        return result('success', make_arrangement(cost, path))
                    return result('budget_exhausted')
                expansions += 1
                movement = 0 if previous is None or event.start > previous_end else (
                    track.tablature.shift_cost * abs(pos.fret - previous.fret) + abs(pos.string - previous.string))
                fretted = [p.fret for _, p in active if p.fret > 0]
                if pos.fret > 0:
                    fretted.append(pos.fret)
                span = max(fretted) - min(fretted) if len(fretted) > 1 else 0
                preference = (0 if track.tablature.preferred_fret is None else
                              2 * abs(pos.fret - track.tablature.preferred_fret))
                preference += 2 if track.tablature.prefer_open and pos.fret else 0
                new_path = path + (pos,)
                key = (active + ((step, pos),), pos)
                candidate = (cost + pos.fret + movement + span + preference, new_path)
                if key not in next_states or candidate < next_states[key]:
                    next_states[key] = candidate
        if not next_states:
            if pruned_candidates or pruned_states:
                return result('budget_exhausted')
            related = []
            for previous_index, previous_event in ordered[:step]:
                if previous_event.start + previous_event.duration > event.start:
                    ref = TabEventRef(track_index, previous_index)
                    declared_constraint = declared.get(ref)
                    related.append(TabRelatedEvent(ref, declared_constraint.source if declared_constraint else None,
                                                   sources.get(ref)))
                    if declared_constraint:
                        related.extend(TabRelatedEvent(ref, source, sources.get(ref))
                                       for source in declared_constraint.related_sources)
            return result('no_solution', optimal=True, ref=TabEventRef(track_index, event_index), related=related)
        states_generated += len(next_states)
        peak_states = max(peak_states, len(next_states))
        if max_states is not None and len(next_states) > max_states:
            kept = sorted(next_states.items(), key=lambda item: item[1])[:max_states]
            pruned_states += len(next_states) - len(kept)
            if not kept and step == len(ordered) - 1:
                cost, path = min(next_states.values())
                return result('success', make_arrangement(cost, path))
            next_states = dict(kept)
            if not next_states:
                return result('budget_exhausted')
        states = next_states
        previous_end = max(previous_end, event.start + event.duration)
    cost, path = min(states.values())
    return result('success', make_arrangement(cost, path), optimal=not (pruned_candidates or pruned_states))
