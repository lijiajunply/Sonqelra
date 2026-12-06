"""Convenient arrangement entry point using the shared polyphonic solver."""
from typing import Mapping

from .model import TabConstraints, TabError, TabEventRef
from .polyphonic import arrange_polyphonic


def arrange_guitar(score, track_index=0, constraints: Mapping[TabEventRef, TabConstraints] | None = None,
                   *, max_expansions=100000, max_candidates=None, max_states=None):
    """Return a legal arrangement, or raise a structured error if none was found.

    Inspect ``optimal`` and ``diagnostics`` on a successful arrangement to
    distinguish a proven optimum from an answer found under a search budget.
    """
    result = arrange_polyphonic(score, track_index, constraints, max_expansions=max_expansions,
                                max_candidates=max_candidates, max_states=max_states)
    if result.arrangement is not None:
        return result.arrangement
    diagnostic = result.diagnostics[0]
    raise TabError(diagnostic.code, diagnostic.message, diagnostic.ref, diagnostic.source, diagnostic.related, diagnostic.note_source)
