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
    require(re.search(r'^APPGLHUB GLES renderer=FD630 size=854x480 pixel=ok$', text, re.M) and
            re.search(r'^APPGLHUB GLES swaps=[1-9]\d* draws=[1-9]\d* uploads=[1-9]\d* programs=1 errors=0$',
                      text, re.M), 'application GL worker did not render')
    return dict(appgl=int(pid))


def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in APPGL_SHOTS, 'unknown application GL view or resolution')
    require(key in PAGES and sha(rgb[36*1440:]) == PAGES[key], 'wrong application GL view '+key)
