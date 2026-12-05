"""Immutable guitar configuration, constraints, snapshots and diagnostics."""
from dataclasses import dataclass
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

    def __post_init__(self):
        if self.display != 'tab':
            raise ValueError('only tab display is supported')


@dataclass(frozen=True, order=True)
class TabEventRef:
    track_index: int
    event_index: int


@dataclass(frozen=True, order=True)
class TabPosition:
    string: int
    fret: int


@dataclass(frozen=True)
class TabConstraints:
    string: int | None = None
    fret: int | None = None


@dataclass(frozen=True)
class TabDiagnostic:
    code: str
    message: str
    ref: TabEventRef | None = None


class TabError(ValueError):
    def __init__(self, code, message, ref=None):
        self.diagnostic = TabDiagnostic(code, message, ref)
        self.code, self.ref = code, ref
        super().__init__(f'{code}: {message}')


@dataclass(frozen=True)
class TabArrangement:
    track_index: int
    settings: TablatureSettings
    duration: Fraction
    events: tuple[Event, ...]
    positions: tuple[TabPosition, ...]  # original expansion order
    cost: int


    @property
    def status(self) -> str:
        return 'success'

    @property
    def diagnostics(self) -> tuple[TabDiagnostic, ...]:
        return ()
