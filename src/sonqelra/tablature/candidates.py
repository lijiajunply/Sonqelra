"""Legal string and fret candidates in physical string order."""
from .model import GuitarConfig, TabPosition


def candidates(pitch: int, guitar: GuitarConfig) -> tuple[TabPosition, ...]:
    if not 0 <= pitch <= 127:
        raise ValueError('Pitch outside MIDI range')
    return tuple(TabPosition(i, pitch - base - guitar.capo) for i, base in enumerate(guitar.tuning, 1)
                 if 0 <= pitch - base - guitar.capo <= guitar.frets - guitar.capo)

