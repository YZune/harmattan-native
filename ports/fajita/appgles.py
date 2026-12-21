"""Application-level GLES2 bridge and its isolated diagnostic."""
from image import require, sha
import re

APPGL_SHOTS = ('appgl',)
PAGES = {
    'appgl': 'f0141bc39e94a099d04d852101935ecc6df8acca54c030a2930ec270bc16879c',
}
CLIENTS = ('AppGLTest',)
UNIFORM_RECEIPT = 'APPGLTEST uniform=ok candidate_oom=2'
CONTEXT_RECEIPT = 'APPGLTEST contexts=ok exit_flush=1'
BINDING_RECEIPT = 'APPGLTEST surfaces=ok pair_rollback=2'
PROTOCOL_RECEIPT = 'APPGLTEST protocol=ok queries=4 recovery=2'
OWNERSHIP_RECEIPT = 'APPGLTEST lifecycle=ok cross_thread=1 split=1'
REFERENCE = 'bin/gles-reference'

# Deterministic workload of the AppGL diagnostic, derived from the GLES
# phases in tests/appgl.c, not from the report being checked:
# (swaps, draws, uploads, programs) at each checkpoint and at disconnect.
APPGL_MAIN_CHECKPOINTS = ((1, 2, 2, 1), (2, 23, 2, 8),
                          (3, 25, 2, 8), (10, 29, 2, 8))
APPGL_MAIN_FINAL = (20, 75, 6, 16)
APPGL_CLIENT_CHECKPOINTS = ((1, 0, 0, 0),)
APPGL_CLIENT_FINAL = (1, 0, 0, 0)
APPGL_REINIT_CHECKPOINTS = ()
APPGL_REINIT_FINAL = (0, 0, 0, 1)
APPGL_RESTORE_CHECKPOINTS = ((1, 2, 2, 1),)
APPGL_RESTORE_FINAL = (1, 2, 2, 1)


def _counter_tuple(counter):
    return (counter['swaps'], counter['draws'], counter['uploads'], counter['programs'])


def _check_workload(counters, checkpoints, final, role):
    require([_counter_tuple(c) for c in counters[:-1]] == list(checkpoints),
            'application GL '+role+' swap checkpoints do not match the required workload')
    require(counters[-1]['final'] and _counter_tuple(counters[-1]) == final,
            'application GL '+role+' final counters do not match the required workload')


def check_reference_base(meta):
    import linux739
    require(meta.get('kernel_release') == linux739.RELEASE and meta['mode'] == 'ui-check' and
            meta.get('probe') == 'appgl' and meta.get('appgl_images') and meta.get('chinese') and
            'gles_reference' not in meta and not meta['hardware'].get('resident'),
            'need an ordinary 7.3.9 AppGL reference with EGLImage lifetime checks')


def stage_reference(tree, folder, rootfs):
    # Retain only the executable from the tree checked against the original
    # filesystem and shader. No path supplied by the host reaches PID 1.
    import verify
    meta, worker, _ = verify.check_retail_build(folder, rootfs, check_shader=True, worker_reference=True)
    client = 'bin/egl-image-test'
    require(meta['entries'][client]['sha256'] == sha(tree.resolve(client)) and
            worker != tree.resolve('bin/gles-worker'), 'need the same EGLImage client and a different worker')
    tree.file(REFERENCE, worker, 0o755)
    return sha(worker)


def verify_reference(tree, meta):
    import linux739
    init = tree.resolve('init')
    require(('gles_reference' in meta) == (REFERENCE in tree.rows) ==
            (b'/bin/gles-reference' in init) == (b'EGLTRIAL run=' in init),
            'inconsistent worker comparison')
    if 'gles_reference' not in meta:
        return
    worker = tree.resolve(REFERENCE)
    require(meta.get('kernel_release') == linux739.RELEASE and meta['mode'] == 'ui-check' and
            meta.get('probe') == 'appgl' and meta.get('appgl_images') and meta.get('chinese') and
            not meta['hardware'].get('resident') and worker.startswith(b'\x7fELF\x02') and
            b'GLES renderer=FD630' in worker and b'GLES texture_image=1' in worker and
            sha(worker) == meta['gles_reference'] and worker != tree.resolve('bin/gles-worker'),
            'invalid 7.3.9 AppGL reference worker')


def verify(tree, meta, late):
    probe = meta.get('probe') == 'appgl'
    if 'appgl_pixels' in meta:
        require(probe and meta['appgl_pixels'] is True, 'unexpected pixel transfer diagnostic')
    if 'appgl_images' in meta:
        require(meta.get('appgl_pixels') and meta['appgl_images'] is True,
                'unexpected EGLImage lifetime diagnostic')
    if 'appgl_uniforms' in meta:
        require(meta.get('appgl_images') and meta['appgl_uniforms'] is True,
                'unexpected uniform recovery diagnostic')
    if 'appgl_bindings' in meta:
        require(meta.get('appgl_uniforms') and meta['appgl_bindings'] is True,
                'unexpected EGL binding diagnostic')
    if 'appgl_protocol' in meta:
        require(meta.get('appgl_bindings') and meta['appgl_protocol'] is True,
                'unexpected GLES protocol diagnostic')
    if 'appgl_ownership' in meta:
        require(meta.get('appgl_protocol') and meta['appgl_ownership'] is True,
                'unexpected EGL ownership diagnostic')
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    require((('bin/appgl-test' in tree.rows) == probe) and
            (('bin/egl-image-test' in tree.rows) == probe) and
            (not probe or enabled),
            'unexpected application GL diagnostic')
    require((b'WM appgl=' in tree.resolve('bin/xbridge')) ==
            (b'/run/appgl-viewed' in tree.resolve('init')) == probe,
            'wrong application GL inspection')
    if not probe:
        return
    test = tree.resolve('bin/appgl-test')
    require(test.startswith(b'\x7fELF\x01') and b'APPGLTEST result=ok' in test and
            b'libGLESv2.so' in test, 'wrong application GL client')
    imgtest = tree.resolve('bin/egl-image-test')
    require(imgtest.startswith(b'\x7fELF\x01') and b'EGLIMGTEST result=ok' in imgtest,
            'wrong compositor EGLImage test client')
    # Bind the expected receipt to both clients, including for older captures.
    require((b'restore=1 pixels=1' in imgtest) == (b'pvrtc' in test) == meta.get('appgl_pixels', False),
            'pixel transfer diagnostic does not match the clients')
    require((b'pixels=1 lifetime=1' in imgtest) == meta.get('appgl_images', False),
            'EGLImage lifetime diagnostic does not match the client')
    # printf may be compiled as puts. Match the complete count in either case.
    def contains(binary, line):
        return any(line.encode()+end in binary for end in (b'\n\0', b'\0'))

    require(contains(test, OWNERSHIP_RECEIPT) == contains(imgtest, 'lifetime=1 units=1') ==
            meta.get('appgl_ownership', False), 'EGL ownership diagnostic does not match the clients')
    worker = tree.resolve('bin/gles-worker')
    for label, flag, lines, fault in (
            ('uniform', 'appgl_uniforms', (UNIFORM_RECEIPT,), b'uniform-candidate\0'),
            ('EGL binding', 'appgl_bindings', (CONTEXT_RECEIPT, BINDING_RECEIPT), b'make-current-targets\0'),
            ('GLES protocol', 'appgl_protocol', (PROTOCOL_RECEIPT,), b'query-target\0')):
        enabled = meta.get(flag, False)
        receipts = [contains(test, line) for line in lines]
        require(all(r == enabled for r in receipts) and (fault in test) == (fault in worker) == enabled,
                label+' diagnostic does not match client and worker')


def check_trials(text, expected):
    records = [line for line in text.splitlines() if line.startswith(('EGLTRIAL ', 'EGLIMG '))]
    pids, times = set(), []
    for index, role in enumerate(('current', 'reference', 'current')):
        header = records.pop(0) if records else ''
        row = re.fullmatch(f'EGLTRIAL run={index} role={role} ' +
                           r'worker=(\d+) client=(\d+) ms=(\d+)', header)
        require(row and 0 < int(row[3]) <= 10000 and records[:len(expected)] ==
                ['EGLIMG '+line for line in expected], 'missing or failed EGLImage worker trial')
        del records[:len(expected)]
        pids.update((int(row[1]), int(row[2])))
        times.append(int(row[3]))
    require(not records and len(pids) == 6 and min(pids) > 1, 'reused or extra EGLImage worker trial')
    return times


def check_flow(text, *, pixels=False, images=False, uniforms=False, bindings=False, protocol=False,
               ownership=False, compare=False):
    require(not images or pixels, 'incomplete EGLImage lifetime diagnostic')
    require(not uniforms or images, 'incomplete uniform recovery diagnostic')
    require(not bindings or uniforms, 'incomplete EGL binding diagnostic')
    require(not protocol or bindings, 'incomplete GLES protocol diagnostic')
    require(not ownership or protocol, 'incomplete EGL ownership diagnostic')
    owners = re.findall(r'^OWNER AppGLTest pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing application GL process')
    pid = int(owners[0])
    require(re.search(r'^PROCESS AppGLTest /bin/appgl-test pid='+str(pid)+
                      r' QtGui=0 libGLESv2.so=1 emulation=0$', text, re.M) is not None,
            'application GL client did not load the bridge')
    rows = re.findall(r'^WM appgl=(\S+) pid=([1-9]\d*)$', text, re.M)
    require(rows == [('appgl', str(pid))], 'wrong application GL window owner')

    # The client writes one ordered log. Every API phase must complete before
    # one unique final success record; failures or appended records are fatal.
    app_lines = [line[len('APPGLAPP '):] for line in text.splitlines() if line.startswith('APPGLAPP ')]
    require(app_lines, 'missing application GL API log')
    phases = []
    locations = 'APPGLTEST uniform_locations scalar=0 vec=1 ivec=2 arr=3 varr=6 m2=8 marr=9 flag=11'
    seen_locations = 0
    for line in app_lines:
        require(line != 'TRUNCATED', 'truncated application GL API log')
        if line in ('EGL surface=854x480 depth=24', 'EGL shared_swap=1'):
            continue
        if line == locations:
            seen_locations += 1
            continue
        if line.startswith('APPGLTEST uniform_locations '):
            require(False, 'unexpected application GL uniform locations')
        if 'failed' in line or 'error' in line or 'invalid' in line or line.startswith('shader_'):
            require(False, 'application GL failure record')
        phases.append(line)
    require(seen_locations == 1, 'missing or duplicated application GL uniform locations')
    if protocol:
        require(len(phases) == 13 and phases[1] == PROTOCOL_RECEIPT, 'missing GLES protocol phase')
        phases.pop(1)
    require(len(phases) == 12, 'incomplete or duplicated application GL API records')
    require(phases[0] == 'APPGLTEST extensions=ok egl=0 gles=0 image=0 core=1',
            'missing application GL extensions record')
    require(phases[1] == (UNIFORM_RECEIPT if uniforms else 'APPGLTEST uniform=ok'),
            'missing application GL uniform phase')
    for index, label in ((2, 'buffers'), (5, 'alloc_recovery')):
        require(phases[index] == 'APPGLTEST '+label+'=ok',
                'missing application GL '+label+' phase')
    require(phases[3] == (OWNERSHIP_RECEIPT if ownership else 'APPGLTEST lifecycle=ok'),
            'missing application GL lifecycle phase')
    require(phases[4] == (CONTEXT_RECEIPT if bindings else 'APPGLTEST contexts=ok'),
            'missing application GL contexts phase')
    gc_row = re.fullmatch(
        r'APPGLTEST object_gc=ok tex=0/0/0 rb=0/0/0 fbo=0/0/0 '
        r'peaks=(\d+)/(\d+)/(\d+) tex_us=(\d+)/(\d+) rb_us=(\d+)/(\d+) fbo_us=(\d+)/(\d+)',
        phases[6])
    require(gc_row is not None and all(0 < int(x) <= 16 for x in gc_row.groups()[:3]),
            'missing or unbounded application GL object GC phase')
    require(phases[7] == 'APPGLTEST pbuffer_destroy_fail=ok',
            'missing application GL pbuffer destruction phase')
    require(phases[8] == (BINDING_RECEIPT if bindings else 'APPGLTEST surfaces=ok'),
            'missing application GL surfaces phase')
    hub_row = re.fullmatch(r'APPGLTEST hub=ok clients=([1-9]\d*),([1-9]\d*)', phases[9])
    require(hub_row is not None, 'missing application GL hub client phase')
    img_lines = [line[len('EGLIMG '):] for line in text.splitlines() if line.startswith('EGLIMG ')]
    result = 'EGLIMGTEST result=ok same=1 shared=1 cross=1 no_current=1 invalid=1 slots=63 restore=1'
    expected = ['EGL live_pixmap=1', result+' pixels=1'] if pixels else [result]
    if images:
        expected[-1] += ' lifetime=1'
    if ownership:
        expected[-1] += ' units=1'
    if compare:
        require(pixels and images, 'incomplete EGLImage comparison')
        times = check_trials(text, expected)
    else:
        require(img_lines == expected and not re.search(r'^EGLTRIAL ', text, re.M),
                'missing or failed compositor EGLImage source context test')
    clients = [int(hub_row[1]), int(hub_row[2])]
    require(clients[0] != clients[1] and pid not in clients, 'invalid application GL hub clients')
    require(phases[10] == 'APPGLTEST reinit=ok rounds=2', 'missing application GL reinit phase')
    require(phases[11] == 'APPGLTEST result=ok width=854 height=480 alpha=8 depth=24',
            'application GL final record is not the unique terminal success')

    require(not re.search(r'^EXIT app-gles-hub=', text, re.M), 'application GL hub exited')
    hub = [line[len('APPGLHUB '):] for line in text.splitlines() if line.startswith('APPGLHUB ')]
    require(hub and hub[0] == 'APPGLES hub=1' and hub.count('APPGLES hub=1') == 1,
            'missing or duplicate application GL hub startup')
    bad = re.compile(r'^(?:APPGLES (?:reject|listen|render fd missing)|'
                     r'GLES (?:error|failed|fault|rejected|uniform_error)|'
                     r'GLES worker=\d+ (?:error|failed|fault|rejected|uniform_error))')
    require(not any(bad.match(line) for line in hub), 'application GL worker or hub failure')

    # Worker counts and lifecycle belong to one worker id and one application.
    workers = {}
    order = []
    for index, line in enumerate(hub):
        require(line != 'TRUNCATED', 'truncated application GL hub log')
        match = re.fullmatch(r'APPGLES worker=(\d+) app=(\d+)', line)
        if match:
            worker, app = int(match[1]), int(match[2])
            require(worker > 1 and app > 1 and worker not in workers,
                    'duplicate or invalid application GL worker')
            workers[worker] = dict(app=app, events={}, counters=[])
            order.append(worker)
            workers[worker]['events']['worker'] = index
            continue
        match = re.fullmatch(r'APPGLES (start|disconnect) worker=(\d+) app=(\d+)', line)
        if match:
            worker, app = int(match[2]), int(match[3])
            require(worker in workers and workers[worker]['app'] == app,
                    'unmatched application GL worker lifecycle')
            key = match[1]
            require(key not in workers[worker]['events'],
                    'duplicate application GL worker lifecycle')
            workers[worker]['events'][key] = index
            continue
        match = re.fullmatch(r'APPGLES exit worker=(\d+) app=(\d+) status=0', line)
        if match:
            worker, app = int(match[1]), int(match[2])
            require(worker in workers and workers[worker]['app'] == app,
                    'unmatched application GL worker exit')
            require('exit' not in workers[worker]['events'],
                    'duplicate application GL worker exit')
            workers[worker]['events']['exit'] = index
            continue
        match = re.fullmatch(r'GLES worker=(\d+) (texture_image=1|linear=1 bgra=1|'
                             r'renderer=FD630 size=854x480 pixel=ok)', line)
        if match:
            worker = int(match[1])
            require(worker in workers, 'unattributed application GL worker diagnostic')
            key = match[2].split('=')[0]
            require(key not in workers[worker]['events'],
                    'duplicate application GL worker diagnostic')
            workers[worker]['events'][key] = index
            continue
        match = re.fullmatch(r'GLES worker=(\d+) swaps=(\d+) draws=(\d+) uploads=(\d+) '
                             r'programs=(\d+) errors=(\d+)( final=1)?', line)
        if match:
            worker = int(match[1])
            require(worker in workers, 'unattributed application GL worker counter')
            swaps, draws, uploads, programs, errors = map(int, match.groups()[1:6])
            final = match[7] is not None
            require(errors == 0, 'application GL worker reported an error')
            workers[worker]['counters'].append(dict(
                index=index, swaps=swaps, draws=draws, uploads=uploads,
                programs=programs, errors=errors, final=final))
            continue
        if line == 'APPGLES hub=1' or re.fullmatch(r'GLES worker=\d+ frames=100 finish_us=\d+ read_us=\d+', line):
            continue
        require(False, 'unexpected application GL diagnostic '+line)

    require(len(workers) == 6, 'incomplete application GL worker set')
    require(sorted(workers[w]['app'] for w in workers).count(pid) == 4,
            'wrong maker attribution for application GL workers')
    for child in clients:
        require(sum(1 for w in workers if workers[w]['app'] == child) == 1,
                'missing application GL hub client worker')
    require(all(workers[w]['app'] == pid or workers[w]['app'] in clients for w in workers),
            'unexpected application GL worker application')
    for worker in order:
        info = workers[worker]
        ev = info['events']
        for key in ('worker', 'start', 'texture_image', 'linear', 'renderer',
                    'disconnect', 'exit'):
            require(key in ev, 'incomplete application GL worker lifecycle')
        require(ev['worker'] < ev['start'] < ev['texture_image'] < ev['linear'] < ev['renderer'] <
                ev['disconnect'] < ev['exit'], 'out-of-order application GL worker lifecycle')
        counters = info['counters']
        require(counters and sum(1 for c in counters if c['final']) == 1,
                'missing unique final application GL worker counters')
        require(counters[-1]['final'], 'application GL final counters not last')
        last = None
        seen_swaps = []
        for counter in counters:
            require(ev['start'] < counter['index'] < ev['disconnect'],
                    'application GL counters outside worker lifetime')
            if last is not None:
                require(all(counter[k] >= last[k] for k in ('swaps', 'draws', 'uploads', 'programs')),
                        'application GL counters decreased')
            if not counter['final']:
                require(counter['swaps'] not in seen_swaps,
                        'duplicate application GL swap checkpoint')
                seen_swaps.append(counter['swaps'])
            last = counter
        require(seen_swaps == sorted(seen_swaps),
                'out-of-order application GL swap checkpoints')

    # Creation order: parent main worker, two hub clients, two reinit rounds,
    # then the final appgl page restore worker.
    parent_workers = [w for w in order if workers[w]['app'] == pid]
    require(len(parent_workers) == 4, 'incomplete parent application GL workers')
    _check_workload(workers[parent_workers[0]]['counters'],
                    APPGL_MAIN_CHECKPOINTS, APPGL_MAIN_FINAL, 'primary worker')
    for worker in parent_workers[1:3]:
        _check_workload(workers[worker]['counters'],
                        APPGL_REINIT_CHECKPOINTS, APPGL_REINIT_FINAL, 'reinit worker')
    _check_workload(workers[parent_workers[3]]['counters'],
                    APPGL_RESTORE_CHECKPOINTS, APPGL_RESTORE_FINAL, 'restore worker')
    for child in clients:
        worker = next(w for w in workers if workers[w]['app'] == child)
        _check_workload(workers[worker]['counters'],
                        APPGL_CLIENT_CHECKPOINTS, APPGL_CLIENT_FINAL, 'hub client worker')
        require(workers[worker]['events']['exit'] <
                workers[parent_workers[1]]['events']['worker'],
                'hub did not reap disconnecting worker before next client')
    return dict(appgl=pid, trial_ms=times) if compare else dict(appgl=pid)

def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in APPGL_SHOTS, 'unknown application GL view or resolution')
    require(key in PAGES and sha(rgb[36*1440:]) == PAGES[key], 'wrong application GL view '+key)
