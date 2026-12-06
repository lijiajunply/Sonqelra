"""Run with the project Python; report a reproducible search benchmark as JSON."""
import json
import platform
import resource
import sys
import time

from sonqelra.core import N, Score, Track
from sonqelra.tablature import TablatureSettings, arrange_polyphonic

music = (N('E4', 1) | N('G4', 1) | N('B4', 1)).repeat(8)
score = Score((Track(music, 'Acoustic Guitar (steel)', 'Guitar',
                     tablature=TablatureSettings()),), 'Benchmark')
start = time.perf_counter()
result = arrange_polyphonic(score, max_expansions=100000, max_states=200)
elapsed = time.perf_counter() - start
print(json.dumps({
    'runtime': platform.python_version(), 'platform': platform.platform(),
    'events': 24, 'max_expansions': 100000, 'max_states': 200,
    'status': result.status, 'optimal': result.optimal, 'expansions': result.expansions,
    'candidates': result.candidates, 'pruned_states': result.pruned_states,
    'states_generated': result.states_generated, 'peak_states': result.peak_states,
    'cost': result.arrangement.cost if result.arrangement else None,
    'elapsed_seconds': round(elapsed, 6), 'peak_rss_bytes': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024),
}, sort_keys=True))
