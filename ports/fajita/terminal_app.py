"""Nokia's stock N9 developer-mode Terminal, without the developer-mode services."""
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile

from image import require, sha

PIN = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['meego_terminal']
BINARY = 'usr/bin/meego-terminal'
BUS_NAME = 'com.nokia.meego-terminal'
ORIGINALS = {
    'usr/share/themes/blanco/meegotouch/icons/icon-l-terminal.png':
        'b84193e5204ac8a136f3ce23e02d0bf923cbad77f845408704de89b2b6e9ac2b',
    'usr/share/fonts/web/andalemo.ttf':
        '48d9bc613917709d3b0e0f4a6d4fe33a5c544c5035dffe9e90bc11e50e822071',
}
# PR1.3 /etc/fonts/local.conf, NB#285701. A weak alias loses to the CJK locale.
FONT_RULE = (b'<dir>/usr/share/fonts/web</dir><match target="pattern">'
             b'<test name="family"><string>monospace</string></test>'
             b'<edit name="family" mode="prepend" binding="strong">'
             b'<string>Andale Mono</string></edit></match>')
# Only links to applets present in the locked PR1.3 filesystem.
COMMANDS = ('bin/ls bin/pwd bin/cat bin/uname bin/stty bin/echo bin/mkdir bin/rmdir bin/cp bin/touch '
            'bin/df bin/more bin/ps bin/grep bin/sed bin/ln bin/chmod usr/bin/id usr/bin/tty usr/bin/whoami '
            'usr/bin/du usr/bin/free usr/bin/tail usr/bin/head usr/bin/which usr/bin/vi usr/bin/top usr/bin/env '
            'usr/bin/clear usr/bin/wc usr/bin/cut usr/bin/sort usr/bin/find usr/bin/printf usr/bin/awk').split()


def install(tree, retail, cache):
    package = cache/PIN['package']
    require(package.is_file() and sha(package.read_bytes()) == PIN['archive_sha256'],
            'missing or changed Nokia Terminal package '+PIN['package'])
    # No extraction to disk and no maintainer scripts.
    payload = subprocess.check_output(['ar', 'p', package, 'data.tar.gz'])
    with tarfile.open(fileobj=io.BytesIO(payload), mode='r:gz') as archive:
        for name, digest in PIN['files'].items():
            entry = archive.getmember('./'+name)
            require(entry.isfile(), 'not a regular Terminal file '+name)
            data = archive.extractfile(entry).read()
            require(sha(data) == digest, 'changed Nokia Terminal member '+name)
            tree.file(name, data, 0o755 if name == BINARY else 0o644)
    for name in ORIGINALS:
        retail.include('/'+name)
    for name in COMMANDS:
        require(retail.resolve('/'+name)[0] == '/bin/busybox', 'not a retail applet '+name)
        tree.link(name, '/bin/busybox')


def verify(tree, meta):
    # Historical images lack both the manifest pin and Terminal runtime.
    enabled = 'meego_terminal' in meta
    probe = meta.get('probe') == 'terminal'
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    require((b'/dev/pts' in init) == (b'meego-terminal' in bridge) == enabled and
            (not probe or enabled), 'wrong Terminal desktop profile')
    require((b'/run/terminal-view' in init) == (b'/run/terminal-view' in bridge) == probe,
            'wrong Terminal probe profile')
    if not enabled:
        require(not PIN['files'].keys() & tree.rows.keys(), 'unexpected Terminal payload')
        return
    require((meta.get('hardware') or {}).get('desktop') is True and
            meta['meego_terminal'] == PIN['archive_sha256'] and b'mode=0600' in init and
            FONT_RULE in tree.resolve('etc/fonts/fonts.conf'), 'wrong Terminal runtime')
    for name, digest in (PIN['files'] | ORIGINALS).items():
        mode = 0o100755 if name == BINARY else 0o100644
        require(name in tree.rows and tree.rows[name].mode == mode and sha(tree.rows[name].data) == digest,
                'wrong Nokia Terminal file '+name)
        source = dict(source='/'+name, sha256=digest) if name in ORIGINALS else None
        require(meta['sources'].get(name) == source, 'wrong Terminal origin '+name)
    for name in ('bin/sh', *COMMANDS):
        require(name in tree.rows and tree.rows[name].mode == 0o120777 and
                tree.target(name) == 'bin/busybox', 'wrong Terminal applet '+name)


# Exact 6T readbacks of the one added cell. Check it before comparing every
# other pixel against the existing PR1.3 Home, menu and scrolled references.
TILE = '9cd14c2534e099e37afeb00367f7cb8ac580e5de0ee166db1a3c9b320aaf555b'
SHADED = '3168b5d798b0df277c4934fc59c85289fed7a7d68a14210cce15ebbc4de38504'
SCROLLED = '0062583479f2d93dbdc7bb4ebbc15127185124e6d9276213d73924dc840fe6ad'


def check_tile(rgb, *, scroll=0, shaded=False):
    import launcher_grid
    x, y, width, _ = launcher_grid.cell_box('TERMINAL_APP')
    page, cell = bytearray(rgb), bytearray()
    for row in range(y-scroll, 854):
        start = (480*row+x)*3
        cell.extend(page[start:start+width*3])
        page[start:start+width*3] = bytes(width*3)
    require(sha(cell) == (SCROLLED if scroll else SHADED if shaded else TILE),
            'missing or changed Terminal tile')
    return bytes(page)


# Original Maliit shell toolbar and keyboard, BusyBox prompt and "id" output.
# Include the complete scrolled text and card. Only the live status bar varies.
PROMPT = '4a160c2f9ec76f877ecfe8dd5ce58ca9dbc0c4d42daa6549fc34253b428c6f1f'
OUTPUT = 'd18ef0f8f703b6cc9f516ac3c0e1bad73dc9f5b3bf7081bc15b19dd461d327b4'
TASK = '9a207aa701dded693926704c09841d533b549a77abac3db27fd2acdf287db655'
CLOSED = '70bcdbe2a32264350b066c3d4a56bc7f7e1736731c221f342644dcfa30feae8b'


def check_frame(key, rgb):
    expected = dict(terminal=PROMPT, output=OUTPUT, task=TASK, resumed=OUTPUT, closed=CLOSED, fresh_shell=PROMPT)
    require(len(rgb) == 854*1440 and sha(rgb[36*1440:]) == expected[key], 'wrong Terminal frame '+key)


def check_flow(text):
    records = re.findall(r'^TERMINAL (.*)$', text, re.M)
    require(len(records) == 5, 'incomplete Terminal session')
    start = re.fullmatch(r'stage=terminal pid=([1-9]\d*) shell=([1-9]\d*) pts=(\d+)', records[0])
    restart = re.fullmatch(r'stage=fresh_shell pid=([1-9]\d*) shell=([1-9]\d*) pts=(\d+)', records[4])
    home = re.findall(r'^X pid=\d+ Home pid=(\d+) bridge pid=\d+$', text, re.M)
    require(start and restart and len(home) == 1 and
            len({home[0], start[1], start[2], restart[1], restart[2]}) == 5,
            'wrong Terminal process lifetime')
    app, shell, pts = start.groups()
    require(records[1:4] == [f'stage={key} pid={app} shell={shell} pts={pts}' for key in ('output', 'resumed')] +
            [f'closed={app} shell={shell} gone=1'], 'Terminal lost its PTY or left a process running')
    require(re.findall(r'^WM terminal=(.*)$', text, re.M) ==
            [f'{key} pid={app}' for key in ('terminal', 'output', 'resumed')] +
            [f'closed pid={home[0]}', f'fresh_shell pid={restart[1]}'], 'wrong Terminal window owner')
    require(re.findall(r'^\[(\w+)\] PR1\.3 Terminal owner (.*)\n(.*)$', text, re.M) ==
            [('OK', 'rc=0', app), ('OK', 'rc=0', restart[1])], 'wrong Terminal bus owner')
    for prefix, pid, child in (('', app, shell), ('Reopened', restart[1], restart[2])):
        require(re.findall(rf'^OWNER {prefix}Terminal (.*)$', text, re.M) == [f'pid={pid} uid=1000 gid=1000'] and
                re.findall(rf'^OWNER {prefix}Shell (.*)$', text, re.M) == [f'pid={child} uid=1000 gid=1000'] and
                re.findall(rf'^PROCESS {prefix}Shell (.*)$', text, re.M) ==
                [f'/bin/busybox pid={child} QtGui=0 libc.so.6=1 emulation=0'],
                'wrong Terminal or shell process')
