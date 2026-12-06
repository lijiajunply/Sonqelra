from pathlib import Path
import sys

import pytest

from sonqelra.backends.engraving import EngravingError, render_musicxml


def fake_tool(tmp_path, body):
    path = tmp_path / 'tool with spaces'
    path.write_text('#!' + sys.executable + '\n' + body, encoding='utf-8')
    path.chmod(0o755)
    return path


def test_render_pages_and_paths_with_spaces(tmp_path):
    source = tmp_path / 'input score.musicxml'
    source.write_text('<score-partwise/>')
    tool = fake_tool(tmp_path, "import sys\nfrom pathlib import Path\np = Path(sys.argv[2])\nfor n in (10, 2, 1): p.with_name(p.stem + '-' + str(n) + '.svg').write_text('page' + str(n))\np.with_name(p.stem + '-part.svg').write_text('not a page')\n")
    result = render_musicxml(source, tmp_path / 'my score.svg', executable=tool)
    assert [p.name for p in result.outputs] == ['my score-1.svg', 'my score-2.svg', 'my score-10.svg']
    assert [p.read_text() for p in result.outputs] == ['page1', 'page2', 'page10']


def test_render_failures_do_not_accept_existing_output(tmp_path):
    source = tmp_path / 'score.xml'
    source.write_text('<score-partwise/>')
    output = tmp_path / 'score.pdf'
    output.write_text('old')
    for tool, expected in [
        (tmp_path / 'absent', 'RENDER_TOOL_MISSING'),
        (fake_tool(tmp_path, 'pass\n'), 'RENDER_OUTPUT_MISSING'),
    ]:
        with pytest.raises(EngravingError) as error:
            render_musicxml(source, output, executable=tool)
        assert error.value.code == expected
    assert output.read_text() == 'old'
    tool = fake_tool(tmp_path, "import sys\nprint('diagnostic', file=sys.stderr)\nsys.exit(3)\n")
    with pytest.raises(EngravingError) as error:
        render_musicxml(source, output, executable=tool)
    assert error.value.code == 'RENDER_FAILED'
    assert 'diagnostic' in error.value.stderr
    tool = fake_tool(tmp_path, "import sys, time\nprint('starting', file=sys.stderr, flush=True)\ntime.sleep(1)\n")
    with pytest.raises(EngravingError) as error:
        render_musicxml(source, output, executable=tool, timeout=0.2)
    assert error.value.code == 'RENDER_TIMEOUT'
    assert 'starting' in error.value.stderr


def test_capo_adaptation_only_changes_private_render_copy(tmp_path):
    source = tmp_path / 'score.musicxml'
    source.write_text('''<score-partwise><part><measure><attributes><staff-details>
<staff-tuning line="1"><tuning-step>D</tuning-step><tuning-octave>2</tuning-octave></staff-tuning>
<capo>2</capo></staff-details></attributes></measure></part></score-partwise>''')
    original = source.read_text()
    tool = fake_tool(tmp_path, 'import shutil, sys\nshutil.copyfile(sys.argv[3], sys.argv[2])\n')
    output = tmp_path / 'result.pdf'
    render_musicxml(source, output, executable=tool)
    from xml.etree import ElementTree as ET
    root = ET.parse(output)
    assert root.findtext('.//tuning-step') == 'E'
    assert root.findtext('.//tuning-octave') == '2'
    assert root.findtext('.//capo') == '2'
    assert source.read_text() == original


def test_alternate_cue_is_full_sized_only_in_render_copy(tmp_path):
    source = tmp_path / 'score.musicxml'
    source.write_text('''<score-partwise><part><measure><attributes>
<staff-details number="2"><staff-type>alternate</staff-type></staff-details></attributes>
<note><cue/><pitch><step>E</step><octave>4</octave></pitch><staff>2</staff></note>
</measure></part></score-partwise>''')
    tool = fake_tool(tmp_path, 'import shutil, sys\nshutil.copyfile(sys.argv[3], sys.argv[2])\n')
    output = tmp_path / 'result.pdf'
    render_musicxml(source, output, executable=tool)
    from xml.etree import ElementTree as ET
    assert ET.parse(source).find('.//cue') is not None
    assert ET.parse(output).find('.//cue') is None
