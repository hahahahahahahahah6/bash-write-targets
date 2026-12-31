"""Best-effort static shell write-target extraction; never executes commands."""
import re
from urllib.parse import urlsplit

_ASSIGN = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')
_URL = re.compile(r'^(?:https?|ftp)://', re.I)
_OPS = ('&>>', '<<<', '<<-', '>>', '<<', '>|', '<>', '>&', '&>', '&&', '||', '|', '&', ';', '(', ')', '>', '<', '\n')
_SEP = {'|', '&', ';', '&&', '||', '(', ')', '\n'}


def _valid(s):
    return bool(s and s not in ('-', '{}') and not re.fullmatch(r'&?\d+', s)
                and not re.search(r'[$*?\[]', s) and s not in ('/dev/null', '/dev/stdout', '/dev/stderr', '/dev/tty')
                and not s.startswith(('/dev/fd/', '/dev/tcp/', '/dev/udp/')))


def _heredocs(text):
    # Discover delimiters only outside quotes and comments, then discard body lines.
    lines = text.splitlines(True)
    result = []
    pending = []
    for line in lines:
        if pending:
            delim, tabs = pending[0]
            candidate = line.rstrip('\r\n')
            if tabs:
                candidate = candidate.lstrip('\t')
            if candidate == delim:
                pending.pop(0)
            continue
        tokens = _tokens(line)
        for i, (value, op) in enumerate(tokens[:-1]):
            if op and value in ('<<', '<<-') and not tokens[i + 1][1]:
                pending.append((tokens[i + 1][0], value == '<<-'))
        result.append(line)
    return ''.join(result)


def _tokens(text):
    result, word = [], []
    active = False
    quote = None
    i = 0
    def flush():
        nonlocal word, active
        if active:
            result.append((''.join(word), False))
            word, active = [], False
    while i < len(text):
        c = text[i]
        if quote:
            if c == quote:
                quote = None
            elif c == '\\' and quote == '"' and i + 1 < len(text):
                i += 1
                word.append(text[i])
            else:
                word.append(c)
            active = True
            i += 1
            continue
        if c in "'\"":
            quote = c
            active = True
            i += 1
        elif c == '\\':
            active = True
            if i + 1 < len(text):
                i += 1
                word.append(text[i])
            i += 1
        elif c == '#' and not active:
            while i < len(text) and text[i] != '\n':
                i += 1
        elif c.isspace() and c != '\n':
            flush()
            i += 1
        else:
            op = next ( (x for x in _OPS if text.startswith(x, i)), None)
            if op:
                flush()
                result.append((op, True))
                i += len(op)
            else:
                word.append(c)
                active = True
                i += 1
    flush()
    return result


def _substitutions(text):
    out, inner = [], []
    quote = None
    i = 0
    while i < len(text):
        c = text[i]
        if c == '\\' and quote != "'":
            out.append(text[i:i + 2]); i += 2; continue
        if c == "'" and quote != '"':
            quote = None if quote else "'"
        elif c == '"' and quote != "'":
            quote = None if quote else '"'
        if quote != "'" and (text.startswith('$(', i) or text.startswith('${', i) or text.startswith('<(', i) or text.startswith('>(', i)):
            arithmetic = text.startswith('$((', i)
            parameter = text.startswith('${', i)
            start = i + (3 if arithmetic else 2)
            opening, closing = ('{', '}') if parameter else ('(', ')')
            depth = 2 if arithmetic else 1
            j, q = start, None
            while j < len(text) and depth:
                ch = text[j]
                if ch == '\\' and q != "'":
                    j += 2; continue
                if ch in "'\"":
                    if q == ch: q = None
                    elif q is None: q = ch
                elif q is None:
                    if ch == opening: depth += 1
                    elif ch == closing: depth -= 1
                j += 1
            if depth == 0:
                if not arithmetic and not parameter:
                    inner.append(text[start:j - 1])
                out.append('$EXPANSION')
                i = j; continue
            # An incomplete expansion cannot safely be interpreted as shell syntax.
            out.append('$EXPANSION'); break
        if c == '`' and quote != "'":
            j = i + 1
            while j < len(text) and text[j] != '`':
                j += 2 if text[j] == '\\' else 1
            if j < len(text):
                inner.append(text[i + 1:j]); out.append('$EXPANSION'); i = j + 1; continue
        out.append(c); i += 1
    return ''.join(out), inner


def _basename(url, wget=False):
    path = urlsplit(url).path
    if not path or path.endswith('/'):
        return 'index.html' if wget else None
    return path.rsplit('/', 1)[-1]


def _command(words, add, recurse):
    if not words: return
    # Strip wrappers and their own options.
    wrappers = {'sudo', 'env', 'nice', 'timeout', 'command', 'time', 'nohup', 'stdbuf', 'xargs'}
    takes = {'sudo': {'-u', '-g', '-h', '-p', '-C', '-r', '-t'}, 'env': {'-u', '--unset', '-C', '--chdir'},
             'nice': {'-n', '--adjustment'}, 'timeout': {'-k', '--kill-after', '-s', '--signal'},
             'stdbuf': {'-i', '-o', '-e'}, 'xargs': {'-I', '-i', '-n', '-P', '-s', '-d', '-E'}}
    while words:
        name = words[0].rsplit('/', 1)[-1]
        if _ASSIGN.match(words[0]): words = words[1:]; continue
        if name in ('if', 'then', 'do', 'else', 'elif', 'while', 'until', '!'):
            words = words[1:]; continue
        if name not in wrappers: break
        words = words[1:]; i = 0
        while i < len(words):
            w = words[i]
            if w == '--': i += 1; break
            if name == 'env' and _ASSIGN.match(w): i += 1; continue
            if not w.startswith('-') or w == '-': break
            i += 2 if w in takes.get(name, set()) and i + 1 < len(words) else 1
        if name == 'timeout' and i < len(words): i += 1
        words = words[i:]
    if not words: return
    cmd, args = words[0].rsplit('/', 1)[-1], words[1:]
    if cmd in ('bash', 'sh', 'zsh'):
        for i, arg in enumerate(args):
            if arg.startswith('-') and not arg.startswith('--') and 'c' in arg[1:] and i + 1 < len(args):
                recurse(args[i + 1]); break
    if cmd == 'eval':
        if args: recurse(' '.join(args))
    if cmd == 'find':
        for i, arg in enumerate(args):
            if arg in ('-exec', '-execdir'):
                end = i + 1
                while end < len(args) and args[end] not in (';', '+'): end += 1
                _command(args[i + 1:end], add, recurse)
        return
    outputs = {'curl': ('o', '--output'), 'wget': ('O', '--output-document'), 'gcc': ('o', None), 'cc': ('o', None), 'g++': ('o', None), 'clang': ('o', None), 'clang++': ('o', None), 'sort': ('o', '--output'), 'pandoc': ('o', '--output'), 'psql': ('o', '--output'), 'gpg': ('o', '--output')}
    operands, flags = [], []
    targetdir = directory = gitdir = None
    explicit = remote = inplace = expr = False
    tarflags = ''
    tarfile = None
    i, endflags = 0, False
    skip = {'touch': {'-d', '--date', '-r', '--reference', '-t'}, 'shred': {'-n', '--iterations', '-s', '--size'}, 'truncate': {'-s', '--size', '-r', '--reference'}, 'install': {'-m', '--mode', '-o', '--owner', '-g', '--group'}, 'sed': {'-e', '--expression', '-f', '--file'}, 'perl': {'-e', '-E'}, 'ssh-keygen': {'-t', '-b', '-N', '-C'}, 'unzip': {'-d'}, 'openssl': {'-outform', '-inform'}, 'tar': {'-C', '--directory'}, 'git': {'-c', '-b', '--branch', '-o', '--origin', '--depth', '-j', '--jobs', '--config', '--template', '--separate-git-dir', '--reference', '--reference-if-able', '-u', '--upload-pack', '--filter', '--server-option'}}
    while i < len(args):
        a = args[i]
        if not endflags and a == '--': endflags = True; i += 1; continue
        if not endflags and a.startswith('-') and a != '-':
            flags.append(a)
            key, eq, val = a.partition('=')
            if cmd in ('cp', 'mv', 'install', 'ln') and (key in ('-t', '--target-directory') or a.startswith('-t') and len(a) > 2):
                if key == '-t' or key == '--target-directory':
                    if eq: targetdir = val
                    elif i + 1 < len(args): i += 1; targetdir = args[i]
                else: targetdir = a[2:]
            elif cmd in ('curl', 'wget') and (key in ('--output-dir', '--directory-prefix', '-P')):
                if eq: directory = val
                elif i + 1 < len(args): i += 1; directory = args[i]
            elif cmd == 'wget' and a.startswith('-P') and len(a) > 2: directory = a[2:]
            elif cmd in outputs and (key == outputs[cmd][1] or (a.startswith('-') and not a.startswith('--') and outputs[cmd][0] in a[1:])):
                short, long = outputs[cmd]
                if key == long:
                    value = val if eq else None
                else:
                    pos = a.find(short, 1); value = a[pos + 1:] or None
                if value is None and i + 1 < len(args): i += 1; value = args[i]
                if value is not None: add(value); explicit = True
                if cmd == 'curl' and 'O' in a[1:a.find(short, 1)] : remote = True
            elif cmd == 'curl' and (a == '--remote-name' or (not a.startswith('--') and 'O' in a[1:])): remote = True
            elif cmd == 'tar':
                if key == '--file':
                    if eq: tarfile = val
                    elif i + 1 < len(args): i += 1; tarfile = args[i]
                elif not a.startswith('--') and not a.startswith('-C'):
                    tarflags += a[1:a.index('f') + 1] if 'f' in a[1:] else a[1:]
                    if 'f' in a[1:]:
                        pos = a.index('f'); tarfile = a[pos + 1:] or None
                        if tarfile is None and i + 1 < len(args): i += 1; tarfile = args[i]
            elif cmd == 'openssl' and key in ('-out', '-keyout'):
                if eq: add(val)
                elif i + 1 < len(args): i += 1; add(args[i])
            elif cmd == 'ssh-keygen' and a == '-f':
                if i + 1 < len(args): i += 1; add(args[i]); add(args[i] + '.pub')
            elif cmd == 'git' and a == '-C' and not operands:
                if i + 1 < len(args): i += 1; gitdir = args[i]
            elif cmd == 'unzip' and a == '-d':
                if i + 1 < len(args): i += 1; add(args[i])
            elif cmd in ('sed', 'perl') and (key == '--in-place' or (not a.startswith('--') and 'i' in a[1:])): inplace = True
            if cmd in ('sed', 'perl') and (key in ('-e', '--expression', '-f', '--file', '-E') or (not a.startswith('--') and ('e' in a[1:] or (cmd == 'sed' and 'f' in a[1:])))):
                expr = True
                if (a in skip.get(cmd, set()) or (not a.startswith('--') and a.endswith('e'))) and i + 1 < len(args): i += 1
            elif a in skip.get(cmd, set()) and not (cmd in ('unzip', 'sed', 'perl')) and i + 1 < len(args): i += 1
            i += 1; continue
        operands.append(a); i += 1
    if cmd == 'tar' and not flags and operands and not operands[0].startswith('-') and re.fullmatch(r'[A-Za-z]+', operands[0]):
        old = operands.pop(0); tarflags += old
        if 'f' in old and operands: tarfile = operands.pop(0)
    if cmd == 'tar' and tarfile and not any(x in tarflags for x in 'xtd'): add(tarfile)
    if cmd in ('curl', 'wget') and not explicit and (cmd == 'wget' or remote):
        for a in operands:
            if _URL.match(a):
                base = _basename(a, cmd == 'wget')
                if base: add((directory.rstrip('/') + '/' if directory else '') + base)
    if cmd == 'tee':
        for x in operands: add(x)
    elif cmd in ('cp', 'mv', 'install', 'ln', 'rsync'):
        if targetdir is not None: add(targetdir)
        elif cmd == 'install' and any(x == '-d' or (x.startswith('-') and not x.startswith('--') and 'd' in x[1:]) or x == '--directory' for x in flags):
            for x in operands: add(x)
        elif len(operands) >= 2:
            dest = operands[-1]
            if cmd != 'rsync' or not re.match(r'^(?:[^/]+@)?[^/]+:', dest): add(dest)
    elif cmd in ('mkdir', 'touch', 'shred', 'truncate'):
        for x in operands: add(x)
    elif cmd in ('sed', 'perl') and inplace and (cmd != 'perl' or expr):
        for x in (operands if expr else operands[1:]): add(x)
    elif cmd == 'dd':
        for x in operands:
            if x.startswith('of='): add(x[3:])
    elif cmd == 'zip' and operands: add(operands[0])
    elif cmd == 'git' and operands and operands[0] == 'clone' and len(operands) >= 2:
        repo = operands[1]
        dest = operands[2] if len(operands) > 2 else repo.rstrip('/').rsplit('/', 1)[-1].rsplit(':', 1)[-1]
        dest = dest[:-4] if len(operands) == 2 and dest.endswith('.git') else dest
        add(gitdir.rstrip('/') + '/' + dest if gitdir and not dest.startswith('/') else dest)


def extract(command):
    """Return ordered, deduplicated plausible write targets from a shell string."""
    if not isinstance(command, str): raise TypeError('command must be a str')
    targets = []
    def add(value):
        if _valid(value) and value not in targets: targets.append(value)
    def recurse(value):
        for item in extract(value): add(item)
    outer, inner = _substitutions(_heredocs(command))
    for value in inner: recurse(value)
    tokens = _tokens(outer)
    segment = []
    i = 0
    while i < len(tokens):
        value, op = tokens[i]
        if op and value in _SEP:
            # A find -exec terminator is part of its argument list.
            if value == ';' and segment and segment[0].rsplit('/', 1)[-1] == 'find' and '-exec' in segment:
                segment.append(value)
            else:
                _command(segment, add, recurse); segment = []
            i += 1; continue
        if op and value in ('>', '>>', '>|', '&>', '&>>', '<>', '>&', '<', '<<', '<<-', '<<<'):
            if segment and segment[-1].isdigit(): segment.pop()
            if i + 1 < len(tokens) and not tokens[i + 1][1]:
                if value not in ('<', '<<', '<<-', '<<<'): add(tokens[i + 1][0])
                i += 2; continue
            if value in ('>', '>>') and i + 2 < len(tokens) and tokens[i + 1] == ('&', True):
                add(tokens[i + 2][0]); i += 3; continue
            i += 1; continue
        segment.append(value); i += 1
    _command(segment, add, recurse)
    return targets
