"""First-run sources and optional, read-only HTTPS samples. No phone or installers."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

import fajita
import start_host

PYPI = 'https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple'
RUST = 'https://mirrors.ustc.edu.cn/rust-static'


def archives(host):
    rows = fajita.tool_sources(host, shaders=True) + fajita.dep.plan('offline')
    return list({r.digest: r for r in rows}.values())


def media_urls(item, config):
    name = item['filename']
    return fajita.dep.candidates(config, item['kind'], name, name, item['url'])


def sources(rows, media, config):
    for item in media:
        print(item['sha256'], 'downloads/guest-media/'+item['filename'], *media_urls(item, config))
    for row in rows:
        print(row.digest, 'downloads/public/'+row.filename, *row.urls(config))


def samples(rows, media, config, china):
    for item in media:
        yield item['filename'], media_urls(item, config)[0], item['bytes']
    # Test the small standalone archives individually and sample large repositories.
    seen = set()
    for row in rows:
        kind = row.origin.partition('/')[0]
        if kind in ('alpine', 'postmarketOS') and kind in seen:
            continue
        seen.add(kind)
        yield row.filename, row.urls(config)[0], None
    index = PYPI if china else 'https://pypi.org/simple'
    rust = RUST if china else 'https://static.rust-lang.org'
    yield 'PyPI', index+'/cmake/', None
    yield 'Rust', rust+'/dist/channel-rust-'+start_host.RUST+'.toml.sha256', None
    if start_host.MAC:
        api = 'https://mirrors.ustc.edu.cn/homebrew-bottles/api' if china else 'https://formulae.brew.sh/api'
        yield 'Homebrew', api+'/formula.jws.json', None
        yield 'platform-tools.zip', 'https://dl.google.com/android/repository/platform-tools-latest-darwin.zip', None


def probe(sample, direct=False):
    label, url, size = sample
    # Media probes must stay HEAD-only, including after a redirect.
    request = Request(url, method='HEAD') if size else Request(url, headers={'Range': 'bytes=0-63'})
    try:
        handlers = [ProxyHandler({})] if direct else []
        with build_opener(fajita.dep.SecureRedirect, *handlers).open(request, timeout=12) as reply:
            if reply.status not in (200, 206):
                return 'HTTP '+str(reply.status)
            if size:
                length = reply.headers.get('Content-Length')
                if reply.headers.get_content_type() == 'text/html' or (length and length != str(size)):
                    return 'unexpected headers'
            else:
                data = reply.read(64)
                if label == 'PyPI':
                    return 'OK' if b'html' in data.lower() else 'unexpected index'
                if label == 'Rust':
                    return 'OK' if len(data) == 64 and all(c in b'0123456789abcdef' for c in data) else 'unexpected manifest'
                if label == 'Homebrew':
                    return 'OK' if data.startswith(b'{') else 'unexpected API'
                magic = {'xz': b'\xfd7zXZ', 'bz2': b'BZh', 'deb': b'!<arch>', 'zip': b'PK'}
                if not data.startswith(magic.get(label.rsplit('.', 1)[-1], b'\x1f\x8b')):
                    return 'unexpected file'
            return 'OK'
    except (OSError, HTTPException, ValueError) as error:
        code = getattr(error, 'code', None)
        return 'HTTP '+str(code) if code else type(error).__name__


def check(rows, media, config, china, direct):
    tests = list(samples(rows, media, config, china))
    failed = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (name, url, _), status in zip(tests, pool.map(lambda sample: probe(sample, direct), tests)):
            print(status, urlsplit(url).hostname, name, flush=True)
            if status != 'OK':
                failed.append(name)
    return failed
