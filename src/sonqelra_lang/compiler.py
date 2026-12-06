"""Compile Sonqelra syntax to core music objects and explicit export plans."""
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
import re
from sonqelra.backends import midi_to_sonqelra, musicxml_to_sonqelra
from sonqelra.core import Pitch, Note, Rest, Sequence, Parallel
from sonqelra.core.base import Music
from sonqelra.core.work import Score, Track, TempoMap, MeterMap, TimeSignature
from sonqelra.tablature.annotations import SourcedMusic
from .exporters import DEFAULT_EXPORTERS, Exporter
from .errors import SemanticError, ExportError
from .parser import parse

@dataclass(frozen=True)
class KeySignature:
    root: str
    mode: str

@dataclass(frozen=True)
class ScoreResult:
    score: Score
    key: KeySignature | None
    functions: dict | None = None

@dataclass(frozen=True)
class ExportPlan:
    score: ScoreResult
    path: str
    span: object
    format: str = 'midi'

@dataclass(frozen=True)
class CompilationResult:
    scores: tuple[ScoreResult, ...]
    exports: tuple[ExportPlan, ...]

@dataclass(frozen=True)
class Interval:
    semitones: int

@dataclass(frozen=True)
class Function:
    node: object
    closure: dict

BUILTINS = {'note','rest','transpose','repeat','chord','sequence'}

def fail(node, message): raise SemanticError(message, node.span)
def type_name(value):
    if isinstance(value, Music): return 'Music'
    if isinstance(value, Pitch): return 'Pitch'
    if isinstance(value, Interval): return 'Interval'
    if isinstance(value, tuple): return 'List<Pitch>'
    if type(value) is int: return 'Int'
    if isinstance(value, Fraction): return 'Number'
    return 'unknown'
def accepts(value, expected): return type_name(value)==expected or expected=='Number' and type_name(value)=='Int'
def require(node, value, expected):
    if not accepts(value,expected): fail(node, f'Expected {expected}, got {type_name(value)}')
    return value

def bind(env, name, value, node):
    if name in BUILTINS: fail(node, f'Cannot shadow builtin {name}')
    if name in env: fail(node, f'Duplicate declaration {name}')
    env[name] = value

def evaluate(n, env):
    try: return _evaluate(n,env)
    except SemanticError: raise
    except (ValueError, ZeroDivisionError, OverflowError) as exc: raise SemanticError(str(exc),n.span,cause=exc) from exc

def _evaluate(n, env):
    k=n.kind
    if k=='number':
        a,b=n.value
        if b <= 0: fail(n,'Number denominator must be positive')
        return a if b==1 else Fraction(a,b)
    if k=='pitch':
        p=Pitch.parse(n.value); p.midi; return p
    if k=='interval': return Interval(n.value)
    if k=='name':
        if n.value not in env: fail(n, f'Unknown name {n.value}')
        return env[n.value]
    if k=='list':
        if not n.children: fail(n,'Pitch list must not be empty')
        return tuple(require(c,evaluate(c,env),'Pitch') for c in n.children)
    if k in ('+','|'):
        a=evaluate(n.children[0],env); b=evaluate(n.children[1],env)
        if k=='+' and isinstance(a,Pitch) and isinstance(b,Interval): return a.transpose(b.semitones)
        require(n,a,'Music'); require(n,b,'Music'); return a+b if k=='+' else a|b
    if k == 'qualified':
        value = resolve_qualified(n, env)
        if n.value[2] == 'track': return value
        if any(a.value is not None for a in n.children): fail(n, 'Named arguments are not supported here')
        return call(n, '__qualified__', [evaluate(a.children[0],env) for a in n.children], {}, env | {'__qualified__': value})
    if k in ('call','pipe'):
        if k=='pipe':
            if n.value not in ('transpose','repeat'): fail(n,'Pipeline only supports transpose and repeat')
            positional=[evaluate(n.children[0],env)]; args=n.children[1:]
        else: positional=[]; args=n.children
        named={}; seen_named=False
        for arg in args:
            v=evaluate(arg.children[0],env)
            if arg.value is None:
                if seen_named: fail(arg,'Positional argument follows named argument')
                positional.append(v)
            else:
                seen_named=True
                if arg.value in named: fail(arg,f'Duplicate argument {arg.value}')
                named[arg.value]=v
        return call(n,n.value,positional,named,env)
    fail(n,f'Unsupported expression {k}')

def call(n,name,args,kwargs,env):
    if name == 'retab' and name not in env:
        if len(args) != 1 or kwargs: fail(n, 'retab expects one music argument')
        from sonqelra.tablature import retab
        return retab(require(n, args[0], 'Music'))
    if name == 'tab' and name not in env:
        if len(args) != 1 or not kwargs or set(kwargs) - {'string', 'fret', 'min_fret', 'max_fret'}:
            fail(n, 'tab expects music and named guitar constraints')
        from sonqelra.tablature import constrain
        music = require(n, args[0], 'Music')
        string = require(n, kwargs['string'], 'Int') if 'string' in kwargs else None
        fret = require(n, kwargs['fret'], 'Int') if 'fret' in kwargs else None
        lower = require(n, kwargs['min_fret'], 'Int') if 'min_fret' in kwargs else None
        upper = require(n, kwargs['max_fret'], 'Int') if 'max_fret' in kwargs else None
        return constrain(music, string=string, fret=fret, min_fret=lower, max_fret=upper, _source=n.span)
    if name in ('chord','sequence'):
        if len(args)!=1 or set(kwargs)-{'duration','velocity'} or 'duration' not in kwargs: fail(n,f'{name} expects a pitch list and named duration, with optional velocity')
        pitches=require(n,args[0],'List<Pitch>'); duration=require(n,kwargs['duration'],'Number'); velocity=kwargs.get('velocity',80)
        require(n,velocity,'Int')
        if duration<=0 or not 0<=velocity<=127: fail(n,'Invalid duration or velocity')
        notes=tuple(Note(p,Fraction(duration)*4,velocity) for p in pitches)
        return SourcedMusic(Parallel(notes) if name=='chord' else Sequence(notes), n.span)
    if kwargs: fail(n,'Named arguments are not supported here')
    if name in BUILTINS:
        counts={'note':(2,3),'rest':(1,),'transpose':(2,),'repeat':(2,)}
        if len(args) not in counts[name]: fail(n,f'Wrong number of arguments for {name}')
        if name=='note':
            p=require(n,args[0],'Pitch'); duration=require(n,args[1],'Number'); velocity=args[2] if len(args)==3 else 80
            require(n,velocity,'Int')
            if duration<=0 or not 0<=velocity<=127: fail(n,'Invalid duration or velocity')
            return SourcedMusic(Note(p,Fraction(duration),velocity), n.span)
        if name=='rest':
            duration=require(n,args[0],'Number')
            if duration<0: fail(n,'Rest duration must be non-negative')
            return Rest(Fraction(duration))
        music=require(n,args[0],'Music'); count=require(n,args[1],'Int')
        if name=='repeat' and count<0: fail(n,'Repeat count must be non-negative')
        return music.repeat(count) if name=='repeat' else music.transpose(count)
    fn=env.get(name)
    if not isinstance(fn,Function): fail(n,f'Unknown function {name}')
    params=[x for x in fn.node.children if x.kind=='param']
    if len(args)!=len(params): fail(n,f'Wrong number of arguments for {name}')
    local={}
    for p,v in zip(params,args): require(p,v,p.value[1]); bind(local,p.value[0],v,p)
    for stmt in fn.node.children[len(params):-1]:
        value=evaluate(stmt.children[0],fn.closure|local); bind(local,stmt.value,value,stmt)
    result=evaluate(fn.node.children[-1],fn.closure|local)
    return require(fn.node,result,fn.node.value[1])

def resolve_qualified(n, env):
    module, title, category, member = n.value
    if module is None:
        result = env.get(('score', title))
    else:
        scores = env.get(('module', module))
        if scores is None: fail(n, f'Unknown module {module}')
        result = scores.get(title)
    if result is None: fail(n, f'Unknown score {title}')
    if category == 'fn':
        value = (result.functions or {}).get(member)
        if value is None: fail(n, f'Unknown function {member} in score {title}')
        return value
    matches = [track for track in result.score.tracks if track.name == member]
    if len(matches) != 1: fail(n, f'Unknown or ambiguous track {member} in score {title}')
    return matches[0].music

def infer(n, env):
    k = n.kind
    if k == 'qualified':
        value = resolve_qualified(n, env)
        if n.value[2] == 'track': return 'Music'
        fn = value
        params = [p for p in fn.node.children if p.kind == 'param']
        if len(n.children) != len(params): fail(n, 'Wrong number of arguments')
        for arg, param in zip(n.children, params):
            if arg.value is not None: fail(arg, 'Named arguments are not supported here')
            actual = infer(arg.children[0], env); expected = param.value[1]
            if actual != expected and not (expected == 'Number' and actual == 'Int'): fail(arg, f'Expected {expected}, got {actual}')
        return fn.node.value[1]
    if k == 'number':
        if n.value[1] <= 0: fail(n, 'Number denominator must be positive')
        return 'Int' if n.value[1] == 1 else 'Number'
    if k == 'pitch':
        try: Pitch.parse(n.value).midi
        except ValueError as exc: raise SemanticError(str(exc), n.span, cause=exc) from exc
        return 'Pitch'
    if k == 'interval': return 'Interval'
    if k == 'name':
        if n.value not in env: fail(n, f'Unknown name {n.value}')
        value = env[n.value]
        return value if isinstance(value, str) else type_name(value)
    if k == 'list':
        if not n.children: fail(n, 'Pitch list must not be empty')
        for child in n.children:
            if infer(child, env) != 'Pitch': fail(child, 'Expected Pitch')
        return 'List<Pitch>'
    if k in ('+', '|'):
        a, b = (infer(c, env) for c in n.children)
        if k == '+' and (a,b) == ('Pitch','Interval'): return 'Pitch'
        if (a,b) != ('Music','Music'): fail(n, 'Expected Music operands')
        return 'Music'
    if k in ('call','pipe'):
        name=n.value; args=[]; named={}; seen=False
        if k=='pipe':
            if name not in ('transpose','repeat'): fail(n, 'Pipeline only supports transpose and repeat')
            args.append(infer(n.children[0],env)); children=n.children[1:]
        else: children=n.children
        for arg in children:
            ty=infer(arg.children[0],env)
            if arg.value is None:
                if seen: fail(arg,'Positional argument follows named argument')
                args.append(ty)
            else:
                seen=True
                if arg.value in named: fail(arg,'Duplicate named argument')
                named[arg.value]=ty
        def check(actual, expected):
            if actual != expected and not (expected=='Number' and actual=='Int'): fail(n,f'Expected {expected}, got {actual}')
        if name == 'retab' and name not in env:
            if len(args) != 1 or named: fail(n, 'retab expects one music argument')
            check(args[0], 'Music')
            return 'Music'
        if name == 'tab' and name not in env:
            if len(args) != 1 or not named or set(named) - {'string', 'fret', 'min_fret', 'max_fret'}:
                fail(n, 'tab expects music and named guitar constraints')
            check(args[0], 'Music')
            for value in named.values(): check(value, 'Int')
            return 'Music'
        if name in ('chord','sequence'):
            if len(args)!=1 or set(named)-{'duration','velocity'} or 'duration' not in named: fail(n,'Invalid named arguments')
            check(args[0],'List<Pitch>'); check(named['duration'],'Number')
            if 'velocity' in named: check(named['velocity'],'Int')
            return 'Music'
        if named: fail(n,'Named arguments are not supported here')
        signatures={'note':(['Pitch','Number','Int'],(2,3)), 'rest':(['Number'],(1,)), 'repeat':(['Music','Int'],(2,)), 'transpose':(['Music','Int'],(2,))}
        if name in signatures: expected,counts=signatures[name]; result='Music'
        else:
            f=env.get(name)
            if not isinstance(f,Function): fail(n,f'Unknown function {name}')
            expected=[p.value[1] for p in f.node.children if p.kind=='param']; counts=(len(expected),); result=f.node.value[1]
        if len(args) not in counts: fail(n,f'Wrong number of arguments for {name}')
        for actual, want in zip(args,expected): check(actual,want)
        return result
    fail(n,'Invalid expression')

def declare_function(n, outer, local):
    names=set()
    for p in n.children:
        if p.kind!='param': break
        if p.value[0] in names or p.value[0] in BUILTINS: fail(p,'Duplicate or reserved parameter')
        names.add(p.value[0])
    closure=dict(outer)|dict(local)
    scope=dict(closure)
    for p in n.children:
        if p.kind!='param': break
        scope[p.value[0]]=p.value[1]
    declared=set(names)
    params_count=len(names)
    for stmt in n.children[params_count:-1]:
        if stmt.value in declared or stmt.value in BUILTINS: fail(stmt, 'Duplicate or reserved local name')
        scope[stmt.value]=infer(stmt.children[0],scope); declared.add(stmt.value)
    actual=infer(n.children[-1],scope); expected=n.value[1]
    if actual != expected and not (expected=='Number' and actual=='Int'): fail(n.children[-1],f'Expected {expected}, got {actual}')
    bind(local,n.value[0],Function(n,closure),n)

def compile_source(source, *, filename='<string>'):
    path = Path(filename).resolve() if filename != '<string>' else None
    return _compile_source(source, filename, (path,) if path else ())

def _compile_source(source, filename, active):
    program=parse(source,filename=filename); globals_={}; results=[]; exports=[]
    for item in program:
        if item.kind=='import':
            format_name, import_path = item.value
            if format_name not in ('midi', 'musicxml', 'sonqelra'): fail(item, f'Unknown import format: {format_name}')
            if not import_path: fail(item, 'Import path must not be empty')
            target = Path(import_path)
            if not target.is_absolute():
                if filename == '<string>': fail(item, 'Relative import requires a source filename')
                target = Path(filename).resolve().parent / target
            target = target.resolve()
            module_name = target.stem
            if ('module', module_name) in globals_: fail(item, f'Duplicate module {module_name}')
            try:
                if format_name == 'sonqelra':
                    if target in active: fail(item, f'Circular import: {target}')
                    imported = _compile_source(target.read_text(encoding='utf-8'), str(target), (*active, target)).scores
                else:
                    loader = midi_to_sonqelra if format_name == 'midi' else musicxml_to_sonqelra
                    imported = (ScoreResult(loader(str(target)), None),)
                scores = {}
                for result in imported:
                    if result.score.title in scores: fail(item, f'Duplicate score title {result.score.title} in module {module_name}')
                    scores[result.score.title] = result
                globals_[('module', module_name)] = scores
            except SemanticError: raise
            except Exception as exc: raise SemanticError(f'{format_name} import failed: {exc}', item.span, cause=exc) from exc
            continue
        if item.kind=='fn': declare_function(item,{},globals_); continue
        if not item.value: fail(item,'Score title must not be empty')
        local={}; tracks=[]; plans=[]; fields={}; key=None; tempo=120; meter=TimeSignature(4,4)
        for n in item.children:
            env=globals_|local
            try:
                if n.kind in ('tempo','meter','key'):
                    if n.kind in fields: fail(n,f'Duplicate {n.kind}')
                    fields[n.kind]=True
                    if n.kind=='tempo':
                        tempo=require(n,evaluate(n.children[0],env),'Number')
                        if tempo<=0: fail(n,'Tempo must be positive')
                    elif n.kind=='meter': meter=TimeSignature(*n.value)
                    else:
                        if not re.fullmatch(r'[A-G](?:#+|b+)?',n.value[0]): fail(n,'Invalid key root')
                        key=KeySignature(*n.value)
                elif n.kind=='let': bind(local,n.value,evaluate(n.children[0],env),n)
                elif n.kind=='fn': declare_function(n,globals_,local)
                elif n.kind=='melody':
                    if not n.children: fail(n,'Melody must not be empty')
                    notes=[]
                    for note in n.children:
                        pitch,a,b,velocity=note.value
                        if a<=0 or b<=0: fail(note,'Duration must be positive')
                        if pitch=='rest':
                            if velocity is not None: fail(note,'Rest cannot have velocity')
                            notes.append(Rest(Fraction(a,b)*4))
                        else:
                            velocity=80 if velocity is None else velocity
                            if not 0<=velocity<=127: fail(note,'Velocity must be 0–127')
                            
                            try: p=Pitch.parse(pitch); p.midi
                            except ValueError as exc: raise SemanticError(str(exc),note.span,cause=exc) from exc
                            notes.append(SourcedMusic(Note(p,Fraction(a,b)*4,velocity), note.span))
                    bind(local,n.value,Sequence(tuple(notes)),n)
                elif n.kind=='track':
                    if not n.value: fail(n,'Track name must not be empty')
                    parts={}
                    for part in n.children:
                        if part.kind in parts: fail(part,f'Duplicate {part.kind}')
                        parts[part.kind]=part
                    if 'instrument' not in parts or 'play' not in parts: fail(n,'Track requires instrument and play')
                    music=require(parts['play'],evaluate(parts['play'].children[0],env),'Music')
                    settings = None
                    if 'tablature' in parts:
                        from sonqelra.tablature import GuitarConfig, TablatureSettings
                        tab = parts['tablature']; options = {}
                        for option in tab.children:
                            if option.kind in options: fail(option, f'Duplicate {option.kind}')
                            options[option.kind] = option
                        for name, expected in (('fingering', 'auto'),):
                            if name in options and options[name].value != expected:
                                fail(options[name], f'Unsupported {name}')
                        display = options['display'].value if 'display' in options else 'tab'
                        if display not in ('tab', 'standard', 'standard_and_tab'):
                            fail(options['display'], 'Unsupported display')
                        frets = options['frets'].value if 'frets' in options else 22
                        if not 1 <= frets <= 2**31 - 1: fail(options['frets'], 'frets must be positive and fit in an integer')
                        capo = options['capo'].value if 'capo' in options else 0
                        if not 0 <= capo <= frets: fail(options['capo'], 'capo must be within the physical fret range')
                        tuning = options['tuning'].value if 'tuning' in options else 'standard'
                        if tuning is None:
                            tuning_node = options['tuning']
                            if len(tuning_node.children) != 6: fail(tuning_node, 'tuning must contain six pitches')
                            pitches = []
                            for pitch in tuning_node.children:
                                try: pitches.append(Pitch.parse(pitch.value).midi)
                                except ValueError as exc: raise SemanticError(str(exc), pitch.span, cause=exc) from exc
                            guitar = GuitarConfig(frets=frets, tuning=tuple(pitches), capo=capo)
                        elif tuning in ('standard', 'drop_d'):
                            guitar = GuitarConfig.drop_d(frets, capo) if tuning == 'drop_d' else GuitarConfig.standard(frets, capo)
                        else: fail(options['tuning'], 'Unsupported tuning')
                        for name in ('min_fret', 'max_fret', 'preferred_fret'):
                            if name in options and not 0 <= options[name].value <= frets - capo:
                                fail(options[name], f'{name} must be within the guitar fret range')
                        if 'min_fret' in options and 'max_fret' in options and options['min_fret'].value > options['max_fret'].value:
                            fail(options['min_fret'], 'min_fret must not exceed max_fret')
                        if 'prefer_open' in options and options['prefer_open'].value not in ('true', 'false'):
                            fail(options['prefer_open'], 'prefer_open must be true or false')
                        shift_cost = options['shift_cost'].value if 'shift_cost' in options else 2
                        if not 0 <= shift_cost <= 2**31 - 1:
                            fail(options['shift_cost'], 'shift_cost must be a nonnegative 32-bit integer')
                        if 'percussion' in parts and parts['percussion'].value:
                            fail(tab, 'Percussion tracks cannot use tablature')
                        settings = TablatureSettings(guitar, display=display,
                            min_fret=options['min_fret'].value if 'min_fret' in options else 0,
                            max_fret=options['max_fret'].value if 'max_fret' in options else None,
                            preferred_fret=options['preferred_fret'].value if 'preferred_fret' in options else None,
                            prefer_open='prefer_open' in options and options['prefer_open'].value == 'true',
                            shift_cost=shift_cost)
                    track=Track(music,parts['instrument'].value,n.value,parts['percussion'].value if 'percussion' in parts else False, tablature=settings)
                    try: track.instrument_to_midi_program()
                    except ValueError as exc: raise SemanticError(str(exc),parts['instrument'].span,cause=exc) from exc
                    tracks.append(track)
                elif n.kind=='import':
                    format_name, title = n.value
                    if format_name != 'score': fail(n, 'Only import score is allowed inside a score')
                    matches = [result for result in results if result.score.title == title]
                    if len(matches) != 1: fail(n, f'Unknown or ambiguous score {title}')
                    if ('score', title) in local: fail(n, f'Duplicate score import {title}')
                    local[('score', title)] = matches[0]
                elif n.kind=='export': plans.append(n)
            except SemanticError: raise
            except (ValueError, ZeroDivisionError, OverflowError) as exc: raise SemanticError(str(exc),n.span,cause=exc) from exc
        if not tracks: fail(item,'Score must have at least one track')
        result=ScoreResult(Score(tuple(tracks),item.value,TempoMap(((Fraction(0),tempo),)),MeterMap(((Fraction(0),meter),))),key,{name: value for name, value in local.items() if isinstance(name, str) and isinstance(value, Function)})
        results.append(result); exports.extend(ExportPlan(result,p.value[1],p.span,p.value[0]) for p in plans)
    return CompilationResult(tuple(results),tuple(exports))

def execute_exports(result, *, base_dir, exporters: dict[str, Exporter] | None = None):
    """Execute plans using built-in and optionally supplied format exporters."""
    available = dict(DEFAULT_EXPORTERS)
    if exporters is not None: available.update(exporters)
    targets=[]; seen=set()
    for plan in result.exports:
        exporter = available.get(plan.format)
        if exporter is None: raise ExportError(f'Unknown export format: {plan.format}', plan.span)
        target=Path(plan.path)
        if not target.is_absolute(): target=Path(base_dir)/target
        target=target.resolve()
        if target in seen: raise ExportError(f'Duplicate export target: {target}',plan.span)
        seen.add(target); targets.append((plan,target,exporter))
    for plan,target,exporter in targets:
        try: exporter(plan.score.score,str(target))
        except Exception as exc:
            diagnostic = getattr(exc, 'diagnostic', None)
            span = diagnostic.source if diagnostic is not None and diagnostic.source is not None else plan.span
            related = getattr(diagnostic, 'related', ())
            locations = [f'{location.filename}:{location.start.line}:{location.start.column}'
                         for r in related if (location := r.source or r.note_source) is not None]
            suffix = f" (related: {', '.join(locations)})" if locations else ''
            raise ExportError(f'{plan.format} export failed: {exc}{suffix}',span,cause=exc) from exc
