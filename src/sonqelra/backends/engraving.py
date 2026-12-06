"""Optional MuseScore command-line engraving; core exports need no renderer."""
from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import tempfile
import re
from xml.etree import ElementTree as ET

from sonqelra.core import Pitch


@dataclass(frozen=True)
class EngravingResult:
    outputs: tuple[Path, ...]
    stdout: str
    stderr: str


class EngravingError(RuntimeError):
    def __init__(self, code, message, *, stdout='', stderr=''):
        self.code, self.stdout, self.stderr = code, stdout, stderr
        super().__init__(f'{code}: {message}')


def _musescore_input(source, directory):
    """Compensate for MuseScore 4.7 ignoring MusicXML's capo when displaying TAB.

    Only the private render copy is changed: the original MusicXML retains
    its physical open-string tuning and separately encoded capo.
    """
    try:
        tree = ET.parse(source)
    except ET.ParseError:
        return source
    changed = False
    # Alternate TAB notes are silent cue notes for playback compatibility.
    # MuseScore renders them smaller even when size="full"; remove the cue
    # marker only in this PDF/SVG-only copy to preserve normal-sized numbers.
    for part in (e for e in tree.getroot().iter() if e.tag.split('}')[-1] == 'part'):
        alternate = set()
        for details in (e for e in part.iter() if e.tag.split('}')[-1] == 'staff-details'):
            if any(e.tag.split('}')[-1] == 'staff-type' and e.text == 'alternate' for e in details):
                alternate.add(details.get('number', '1'))
        for note in (e for e in part.iter() if e.tag.split('}')[-1] == 'note'):
            staff = next((e.text for e in note if e.tag.split('}')[-1] == 'staff'), '1')
            cue = next((e for e in note if e.tag.split('}')[-1] == 'cue'), None)
            if staff in alternate and cue is not None:
                note.remove(cue)
                changed = True
    for details in tree.getroot().iter():
        if details.tag.split('}')[-1] != 'staff-details': continue
        def child(name):
            return next((e for e in details if e.tag.split('}')[-1] == name), None)
        capo_node = child('capo')
        if capo_node is None or int(capo_node.text or '0') == 0: continue
        capo = int(capo_node.text)
        for tuning in (e for e in details if e.tag.split('}')[-1] == 'staff-tuning'):
            def field(name):
                return next((e for e in tuning if e.tag.split('}')[-1] == name), None)
            step, alter, octave = field('tuning-step'), field('tuning-alter'), field('tuning-octave')
            try:
                original = Pitch(step.text, int(alter.text) if alter is not None else 0, int(octave.text))
                effective = Pitch.from_midi(original.midi + capo)
            except (AttributeError, TypeError, ValueError) as exc:
                raise EngravingError('RENDER_TUNING', 'Cannot adapt capo tuning for MuseScore') from exc
            step.text, octave.text = effective.step, str(effective.octave)
            if alter is not None: tuning.remove(alter)
            if effective.accidental:
                namespace = step.tag[:-len('tuning-step')]
                tuning.insert(1, ET.Element(namespace + 'tuning-alter'))
                tuning[1].text = str(effective.accidental)
            changed = True
    if not changed: return source
    adapted = Path(directory) / 'input.musicxml'
    tree.write(adapted, encoding='utf-8', xml_declaration=True)
    return adapted


def render_musicxml(input_file, output_file, *, executable='mscore', timeout=60):
    """Render a MusicXML file with MuseScore; SVG may produce numbered pages.

    The tool writes into an isolated directory, so an existing output cannot
    masquerade as a successful render. Output paths are returned explicitly.
    """
    source, destination = Path(input_file).resolve(), Path(output_file).resolve()
    if destination.suffix.lower() not in ('.pdf', '.svg'):
        raise ValueError('output format must be PDF or SVG')
    if not source.is_file():
        raise ValueError('input MusicXML file does not exist')
    if timeout <= 0:
        raise ValueError('timeout must be positive')
    with tempfile.TemporaryDirectory(prefix='sonqelra-render-') as directory:
        temporary = Path(directory) / ('score' + destination.suffix.lower())
        render_source = _musescore_input(source, directory)
        try:
            process = subprocess.run([str(executable), '-o', str(temporary), str(render_source)],
                                     capture_output=True, text=True, timeout=timeout, check=False)
        except FileNotFoundError as exc:
            raise EngravingError('RENDER_TOOL_MISSING', f'Engraver not found: {executable}') from exc
        except subprocess.TimeoutExpired as exc:
            def output_text(value):
                if value is None: return ''
                return value.decode(errors='replace') if isinstance(value, bytes) else value
            raise EngravingError('RENDER_TIMEOUT', f'Engraver exceeded {timeout} seconds',
                                 stdout=output_text(exc.stdout), stderr=output_text(exc.stderr)) from exc
        except OSError as exc:
            raise EngravingError('RENDER_TOOL_ERROR', str(exc)) from exc
        if process.returncode:
            raise EngravingError('RENDER_FAILED', f'Engraver exited with status {process.returncode}',
                                 stdout=process.stdout, stderr=process.stderr)
        pages = []
        if destination.suffix.lower() == '.svg':
            numbered = ((int(match.group(1)), page) for page in Path(directory).glob('score-*.svg')
                        if (match := re.fullmatch(r'score-(\d+)\.svg', page.name)))
            pages = [page for _, page in sorted(numbered, key=lambda item: (item[0], item[1].name))]
        if temporary.is_file():
            pages.insert(0, temporary)
        if not pages:
            raise EngravingError('RENDER_OUTPUT_MISSING', 'Engraver produced no output',
                                 stdout=process.stdout, stderr=process.stderr)
        outputs = []
        for page in pages:
            suffix = page.stem[len('score'):]
            target = destination.with_name(destination.stem + suffix + destination.suffix)
            shutil.copyfile(page, target)
            outputs.append(target)
        return EngravingResult(tuple(outputs), process.stdout, process.stderr)
