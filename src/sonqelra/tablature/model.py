"""Immutable guitar configuration, constraints, snapshots and diagnostics."""
from dataclasses import dataclass, field
from fractions import Fraction
from sonqelra.core.atomic import Event


@dataclass(frozen=True)
class GuitarConfig:
    frets: int = 22
    tuning: tuple[int, ...] = (64, 59, 55, 50, 45, 40)
    capo: int = 0

    def __post_init__(self):
        if not isinstance(self.frets, int) or isinstance(self.frets, bool) or not 1 <= self.frets <= 2**31 - 1:
            raise ValueError('frets must be a positive 32-bit integer')
        if self.tuning != (64, 59, 55, 50, 45, 40) or self.capo != 0:
            raise ValueError('only standard tuning and capo 0 are supported')

    @classmethod
    def standard(cls, frets=22):
        return cls(frets=frets)


@dataclass(frozen=True)
class TablatureSettings:
    guitar: GuitarConfig = GuitarConfig()
    display: str = 'tab'
    min_fret: int = 0
    max_fret: int | None = None
    preferred_fret: int | None = None
    prefer_open: bool = False

    def __post_init__(self):
        if self.display != 'tab':
            raise ValueError('only tab display is supported')
        for name in ('min_fret', 'max_fret', 'preferred_fret'):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or not 0 <= value <= self.guitar.frets):
                raise ValueError(f'{name} must be within the guitar fret range')
        if self.min_fret is None or self.max_fret is not None and self.min_fret > self.max_fret:
            raise ValueError('min_fret must not exceed max_fret')
        if type(self.prefer_open) is not bool:
            raise ValueError('prefer_open must be a boolean')


@dataclass(frozen=True, order=True)
class TabEventRef:
    track_index: int
    event_index: int


@dataclass(frozen=True, order=True)
class TabPosition:
    string: int
    fret: int


@dataclass(frozen=True)
class TabSourcePosition:
    line: int
    column: int


@dataclass(frozen=True)
class TabSourceSpan:
    filename: str
    start: TabSourcePosition
    end: TabSourcePosition


@dataclass(frozen=True)
class TabConstraints:
    string: int | None = None
    fret: int | None = None
    min_fret: int | None = None
    max_fret: int | None = None
    source: object | None = field(default=None, compare=False, kw_only=True)
    related_sources: tuple[object, ...] = field(default=(), compare=False, kw_only=True)


@dataclass(frozen=True)
class TabRelatedEvent:
    ref: TabEventRef
    source: object | None = None
    note_source: object | None = None


@dataclass(frozen=True)
class TabDiagnostic:
    code: str
    message: str
    ref: TabEventRef | None = None
    source: object | None = None
    related: tuple[TabRelatedEvent, ...] = ()
    note_source: object | None = None


class TabError(ValueError):
    def __init__(self, code, message, ref=None, source=None, related=(), note_source=None):
        self.diagnostic = TabDiagnostic(code, message, ref, source, tuple(related), note_source)
        self.code, self.ref = code, ref
        self.status = {'TAB_NO_SOLUTION': 'no_solution', 'TAB_BUDGET_EXHAUSTED': 'budget_exhausted'}.get(code, 'invalid_input')
        super().__init__(f'{code}: {message}')


@dataclass(frozen=True)
class TabArrangement:
    track_index: int
    settings: TablatureSettings
    duration: Fraction
    events: tuple[Event, ...]
    positions: tuple[TabPosition, ...]  # original expansion order
    cost: int
    optimal: bool = True
    diagnostics: tuple[TabDiagnostic, ...] = ()
    declarations: tuple[TabConstraints | None, ...] | None = None
    effective_constraints: tuple[TabConstraints | None, ...] | None = None

    @property
    def status(self) -> str:
        return 'success'
