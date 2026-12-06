"""Compile and export a Sonqelra source file: python -m sonqelra_lang file.sonqelra."""
import argparse
from pathlib import Path
import sys
from . import SonqelraError, compile_source, execute_exports

def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'render':
        from sonqelra.backends.engraving import render_musicxml, EngravingError
        render_parser = argparse.ArgumentParser(description='Render MusicXML with MuseScore')
        render_parser.add_argument('input', type=Path)
        render_parser.add_argument('output', type=Path)
        render_parser.add_argument('--tool', default='mscore')
        render_parser.add_argument('--timeout', type=float, default=60)
        args = render_parser.parse_args(sys.argv[2:])
        try:
            result = render_musicxml(args.input, args.output, executable=args.tool, timeout=args.timeout)
            for output in result.outputs: print(output)
        except (EngravingError, OSError, ValueError) as exc:
            print(exc, file=sys.stderr)
            if isinstance(exc, EngravingError) and exc.stderr:
                print(exc.stderr, file=sys.stderr, end='' if exc.stderr.endswith('\n') else '\n')
            return 1
        return 0
    parser = argparse.ArgumentParser(description='Compile and export Sonqelra scores')
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    try:
        result = compile_source(args.source.read_text(encoding='utf-8'), filename=str(args.source))
        execute_exports(result, base_dir=args.source.resolve().parent)
    except (SonqelraError, OSError, UnicodeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
