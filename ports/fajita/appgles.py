"""Application-level GLES2 bridge and its isolated diagnostic."""
from image import require, sha
import re

APPGL_SHOTS = ('appgl',)
PAGES = {
    'appgl': 'f0141bc39e94a099d04d852101935ecc6df8acca54c030a2930ec270bc16879c',
}
CLIENTS = ('AppGLTest',)


def verify(tree, meta, late):
    probe = meta.get('probe') == 'appgl'
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    require((('bin/appgl-test' in tree.rows) == probe) and (not probe or enabled),
            'unexpected application GL diagnostic')
    require((b'WM appgl=' in tree.resolve('bin/xbridge')) ==
            (b'/run/appgl-viewed' in tree.resolve('init')) == probe,
            'wrong application GL inspection')
    if not probe:
        return
    test = tree.resolve('bin/appgl-test')
    require(test.startswith(b'\x7fELF\x01') and b'APPGLTEST result=ok' in test and
            b'libGLESv2.so' in test, 'wrong application GL client')


def check_flow(text):
    owners = re.findall(r'^OWNER AppGLTest pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing application GL process')
    pid = owners[0]
    require(re.search(r'^PROCESS AppGLTest /bin/appgl-test pid='+pid+
                      r' QtGui=0 libGLESv2.so=1 emulation=0$', text, re.M) is not None,
            'application GL client did not load the bridge')
    rows = re.findall(r'^WM appgl=(\S+) pid=([1-9]\d*)$', text, re.M)
    require(rows == [('appgl', pid)], 'wrong application GL window owner')
    require(re.search(r'^APPGLAPP APPGLTEST result=ok width=854 height=480 alpha=8 depth=24$', text, re.M),
            'application GL API check failed')
    for line in ('APPGLTEST extensions=ok egl=0 gles=0 image=0 core=1',
                 'APPGLTEST uniform=ok', 'APPGLTEST buffers=ok', 'APPGLTEST lifecycle=ok'):
        require(re.findall(r'^APPGLAPP '+re.escape(line)+r'$', text, re.M) == ['APPGLAPP '+line],
                'missing application GL check '+line)
    require(not re.search(r'^EXIT app-gles-hub=', text, re.M), 'application GL hub exited')
    hub = [line[len('APPGLHUB '):] for line in text.splitlines() if line.startswith('APPGLHUB ')]
    require(hub and hub[0] == 'APPGLES hub=1' and hub.count('APPGLES hub=1') == 1,
            'missing or duplicate application GL hub startup')
    bad = re.compile(r'^(?:APPGLES (?:reject|listen|render fd missing)|'
                     r'GLES (?:error|failed|fault|rejected))')
    require(not any(bad.match(line) for line in hub), 'application GL worker or hub failure')
    joined = '\n'.join(hub)
    workers = [(int(w), int(a)) for w, a in re.findall(r'^APPGLES worker=(\d+) app=(\d+)$', joined, re.M)]
    starts = [(int(w), int(a)) for w, a in re.findall(r'^APPGLES start worker=(\d+) app=(\d+)$', joined, re.M)]
    disconnects = [(int(w), int(a)) for w, a in
                   re.findall(r'^APPGLES disconnect worker=(\d+) app=(\d+)$', joined, re.M)]
    exits = [(int(w), int(a)) for w, a, code in
             re.findall(r'^APPGLES exit worker=(\d+) app=(\d+) status=(\d+)$', joined, re.M) if code == '0']
    require(workers and len(workers) == len(set(workers)) == len(starts) == len(disconnects) == len(exits) and
            set(workers) == set(starts) == set(disconnects) == set(exits) and
            all(w > 1 and a == int(pid) for w, a in workers),
            'incomplete application GL worker lifecycle')
    order = {}
    counters = []
    for index, line in enumerate(hub):
        match = re.fullmatch(r'APPGLES worker=(\d+) app=(\d+)', line)
        if match:
            key, worker = 'worker', int(match[1])
        else:
            match = re.fullmatch(r'APPGLES (start|disconnect) worker=(\d+) app=(\d+)', line)
            if match:
                key, worker = match[1], int(match[2])
            else:
                match = re.fullmatch(r'APPGLES exit worker=(\d+) app=(\d+) status=0', line)
                if match:
                    key, worker = 'exit', int(match[1])
                else:
                    key = None
        if key:
            order.setdefault(worker, {})[key] = index
        elif line.startswith('GLES swaps='):
            row = re.fullmatch(r'GLES swaps=(\d+) draws=(\d+) uploads=(\d+) programs=(\d+) errors=0', line)
            require(row, 'invalid application GL counters or errors')
            counters.append(tuple(map(int, row.groups())))
        elif line not in ('APPGLES hub=1', 'GLES texture_image=1', 'GLES linear=1 bgra=1',
                          'GLES renderer=FD630 size=854x480 pixel=ok'):
            require(False, 'unexpected application GL diagnostic '+line)
    for worker, _ in workers:
        positions = order.get(worker, {})
        require(positions.get('worker', 99) < positions.get('start', -1) <
                positions.get('disconnect', -1) < positions.get('exit', -1),
                'out-of-order application GL lifecycle')
    n = len(workers)
    require(hub.count('GLES renderer=FD630 size=854x480 pixel=ok') == n and
            hub.count('GLES texture_image=1') == n and hub.count('GLES linear=1 bgra=1') == n,
            'application GL worker did not render')
    require(counters and all(a[0] >= 1 and a[1] >= 1 and a[3] >= 1 for a in counters) and
            all(a[0] <= b[0] and a[1] <= b[1] and a[2] <= b[2] and a[3] <= b[3]
                for a, b in zip(counters, counters[1:])),
            'application GL worker did not render')
    return dict(appgl=int(pid))

def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in APPGL_SHOTS, 'unknown application GL view or resolution')
    require(key in PAGES and sha(rgb[36*1440:]) == PAGES[key], 'wrong application GL view '+key)
