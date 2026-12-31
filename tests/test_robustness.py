"""Regression tests. Run with python3 tests/test_robustness.py."""
import io
import os
import sys
from contextlib import redirect_stdout
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
from bash_write_targets.extract import extract
from bash_write_targets import cli


def check(cases):
    for command, expected in cases:
        actual = extract(command)
        assert actual == expected, (command, actual, expected)


def test_malformed_and_types():
    extract('echo "unclosed > f.txt')
    extract('echo trailing\\')
    for value in (None, 1, b'echo'):
        try: extract(value)
        except TypeError as e: assert 'str' in str(e)
        else: assert False


def test_quotes_comments():
    check([( "echo '>' out.txt", []), ("grep '>' file.txt", []), (r'echo hi \> notafile.txt', []), ('echo "a|b" > f.txt', ['f.txt']), ("printf '%s' '>>' log", []), ('echo hi # comment > fake.txt', []), ('echo a#b > f.txt', ['f.txt'])])


def test_expansions():
    check([('echo $(( x > y ))', []), ('echo $((1 + 2)) > real.txt', ['real.txt']), ("echo '$(date > fake.txt)'", []), ('echo "$(date > inner.txt)"', ['inner.txt']), ('tee >(cat > inner.txt)', ['inner.txt']), ('echo ${x:-a>b} > f.txt', ['f.txt']), ("bash -lc 'echo hi > inner.txt'", ['inner.txt']), ("eval 'echo hi > eval.txt'", ['eval.txt'])])


def test_heredocs():
    check([("cat <<'EOF-1'\nbody > fake.txt\nEOF-1\necho done > real.txt", ['real.txt']), ('cat <<-EOF\n\tbody > fake.txt\n\tEOF\necho done > real.txt', ['real.txt']), ("cat <<< 'hello > fake.txt'", []), ('cat <<< hi > out.txt', ['out.txt']), ('cat <<A <<B\nfoo > x\nA\nbar > y\nB\necho > z', ['z'])])


def test_output_flags():
    check([(x, [y]) for x, y in [('curl -oapp.tar.gz URL','app.tar.gz'), ('curl -so app.tar.gz URL','app.tar.gz'), ('curl -soapp.tar.gz URL','app.tar.gz'), ('wget -Oout.zip URL','out.zip'), ('wget -qO out.zip URL','out.zip'), ('gcc -oapp main.c','app'), ('sort -oout.txt in.txt','out.txt'), ('sort -uo out.txt in.txt','out.txt'), ('pandoc -oout.html in.md','out.html'), ('psql -oout.txt','out.txt'), ('tar -farchive.tgz','archive.tgz'), ('tar -czf archive.tgz src/','archive.tgz'), ('tar -czfarchive.tgz src/','archive.tgz'), ('tar czf archive.tgz src/','archive.tgz'), ('tar cf archive.tgz src/','archive.tgz'), ('cp -tdestdir a.txt b.txt','destdir'), ("sed -ni 's/a/b/p' file.txt",'file.txt'), ("sed --in-place=.bak 's/a/b/' file.txt",'file.txt'), ("perl -pi -e 's/a/b/' file.txt",'file.txt'), ("perl -i -pe 's/a/b/' file.txt",'file.txt')]] + [(x, []) for x in ('wget -qO- URL', 'tar -xf archive.tgz', 'tar tf archive.tgz', 'tar -tzf archive.tgz')])


def test_downloads():
    check([('curl -O https://e.com/dir/app.tar.gz?dl=1', ['app.tar.gz']), ('curl -sO https://e.com/dir/app.tar.gz', ['app.tar.gz']), ('curl --remote-name https://e.com/a', ['a']), ('curl --output-dir downloads -O https://e.com/app.tar.gz', ['downloads/app.tar.gz']), ('wget https://e.com/dir/app.tar.gz', ['app.tar.gz']), ('wget https://e.com/', ['index.html']), ('wget -P downloads https://e.com/app.tar.gz', ['downloads/app.tar.gz']), ('wget --directory-prefix=downloads https://e.com/app.tar.gz', ['downloads/app.tar.gz']), ('wget -O out.zip https://e.com/a', ['out.zip']), ('curl -o out https://e.com/a', ['out']), ('curl -O https://e.com/dir/', [])])


def test_wrappers():
    check([(x, ['app.log']) for x in ('sudo -- tee app.log', 'env -i tee app.log', 'env -u HOME tee app.log', 'env FOO=bar tee app.log', 'nice -n 5 tee app.log', 'timeout 5 tee app.log', 'timeout -k 2 5 tee app.log', 'command -p tee app.log', 'time -p tee app.log', 'nohup tee app.log', 'stdbuf -oL tee app.log', 'if true; then tee app.log; fi')] + [('sudo -u root tee /var/log/app.log', ['/var/log/app.log']), ('xargs cp -t destdir/', ['destdir/']), ('xargs -I{} cp {} destdir/', ['destdir/']), ('for f in a b; do cp x.txt dest.txt; done', ['dest.txt']), (r'find . -exec cp {} destdir/ \;', ['destdir/']), ("find . -exec sed -i 's/a/b/' {} +", [])])


def test_commands():
    check([(x, y) for x, y in [('ln -s /etc/hosts myhosts',['myhosts']), ('ln target.txt link.txt',['link.txt']), ('ln -t linkdir a.txt b.txt',['linkdir']), ('mkdir -p build/out',['build/out']), ('mkdir a b',['a','b']), ('install -d dir1 dir2',['dir1','dir2']), ('install -m 755 src.bin dest.bin',['dest.bin']), ('rsync -a src/ dest/',['dest/']), ('rsync -a src/ user@host:/srv/dest/',[]), ('rsync -a user@host:/srv/src/ localdest/',['localdest/']), ('gpg -o out.gpg -c secret.txt',['out.gpg']), ('gpg --output=out.gpg --encrypt secret.txt',['out.gpg']), ('openssl req -x509 -out cert.pem -keyout key.pem',['cert.pem','key.pem']), ('ssh-keygen -t ed25519 -f id_test',['id_test','id_test.pub']), ('unzip -d extracted archive.zip',['extracted']), ('git clone https://github.com/a/b.git',['b']), ('git clone https://github.com/a/b.git mydir',['mydir']), ('git clone git@github.com:a/b.git',['b']), ('git clone --depth 1 https://github.com/a/b.git',['b']), ('git clone --depth=1 https://github.com/a/b.git',['b']), ('git clone -b main https://github.com/a/b.git mydir',['mydir']), ('git -C repos clone https://github.com/a/b.git',['repos/b']), ('tar -C dir -czf a.tgz .',['a.tgz']), ('tar -Cdir -czf a.tgz .',['a.tgz']), ('touch -d "2024-01-01" file.txt',['file.txt']), ('touch -r ref.txt file.txt',['file.txt']), ('shred -n 3 secret.txt',['secret.txt'])]])


def test_end_flags_and_devices():
    check([('tee -- -dashfile.log', ['-dashfile.log']), ('cp -- -weird.txt dest.txt', ['dest.txt']), ('touch -- -file.txt', ['-file.txt']), ('mkdir -- -dir', ['-dir'])] + [('echo hi > ' + x, []) for x in ('/dev/stdout', '/dev/stderr', '/dev/tty', '/dev/fd/1', '/dev/tcp/host/80', '/dev/udp/host/53')])


def test_cli():
    out = io.StringIO()
    with redirect_stdout(out): assert cli.main(['echo', 'hi', '>', 'f.txt']) == 0
    assert out.getvalue() == 'f.txt\n'
    old = sys.stdin
    try:
        sys.stdin = io.StringIO('echo > stdin.txt')
        out = io.StringIO()
        with redirect_stdout(out): assert cli.main(['-']) == 0
        assert out.getvalue() == 'stdin.txt\n'
    finally: sys.stdin = old


if __name__ == '__main__':
    tests = [v for k, v in sorted(globals().items()) if k.startswith('test_')]
    failed = 0
    for test in tests:
        try:
            test(); print('PASS', test.__name__)
        except AssertionError as e:
            failed += 1; print('FAIL', test.__name__, e)
    print('{}/{} passed'.format(len(tests) - failed, len(tests)))
    sys.exit(bool(failed))
