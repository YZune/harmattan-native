#!/usr/bin/env python3
"""List or prepare the pinned public inputs for one 6T build. Network access is opt-in."""
import argparse
from dataclasses import dataclass
from functools import cache
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import time
from urllib.parse import urlsplit
import urllib.request

import inputs
from tools.host import host_work as scratch
import build_dummy
import collect_packages
from tools.host import cross
import freedreno
import hardware
from tools.host import host_resources as resources
from image import require, valid_name
import packages
import sensors

PROFILES = ('kernel', 'offline', 'wlancond', 'daily', 'resident')
ALPINE = 'alpine/v3.23/main/aarch64/'
PIXMAN = 'pixman-dev-0.46.4-r0.apk'
PIXMAN_SHA = 'b025e6b5960cb31ba8240216481f9361ca093653c17f1afecbcec24740b45e82'
PCI = 'libpciaccess-dev-0.18.1-r1.apk'
HOSTS = {
    'llvm': 'https://github.com/llvm/llvm-project/releases/download/llvmorg-'+cross.VERSION+'/',
    'gnu': 'https://ftp.gnu.org/gnu/make/',
    'glslang': 'https://codeload.github.com/KhronosGroup/glslang/tar.gz/refs/tags/',
    'alpine': 'https://dl-cdn.alpinelinux.org/alpine/',
    'postmarketOS': 'https://mirror.postmarketos.org/postmarketos/',
    'linux': 'https://gitlab.com/sdm845-mainline/linux/-/archive/sdm845-7.3.7-r0/',
    'patch': 'https://cdn.kernel.org/pub/linux/kernel/v7.x/incr/',
    'musl': 'https://sources.buildroot.net/musl/',
    'mesa': 'https://archive.mesa3d.org/',
    'xorg': 'https://xorg.freedesktop.org/archive/individual/',
    'n9': 'https://n9.mpw.sh/n9mirror/tools/',
    'debian': 'https://archive.debian.org/debian/pool/main/',
}
CHINA = Path(__file__).resolve().parents[1]/'docs/mirrors.json'


@cache
def read_mirrors(path):
    """Only locations are configurable. Identity, size and digest come from the locks."""
    try:
        config = json.loads(path.read_bytes())
        if not isinstance(config, dict) or config.keys() - (HOSTS.keys() | {'firmware', 'sdk'}):
            raise ValueError
        for urls in config.values():
            if not isinstance(urls, list):
                raise ValueError
            for url in urls:
                if not isinstance(url, str) or not url.isascii() or not url.isprintable():
                    raise ValueError
                parts = urlsplit(url)
                if (not url.startswith('https://') or not parts.hostname or parts.username is not None
                        or parts.port == 0 or '{' in parts.netloc
                        or any(c in url for c in ' ?#\\')
                        or re.search('[{}]', url.replace('{file}', '').replace('{path}', ''))):
                    raise ValueError
        return config
    except (OSError, ValueError):
        raise ValueError('Check HTTPS mirror settings / 请检查 HTTPS 镜像配置 (HARMATTAN_MIRRORS)') from None


def mirrors(environ):
    defaults = read_mirrors(CHINA) if environ.get('HARMATTAN_CHINA') == '1' else {}
    path = environ.get('HARMATTAN_MIRRORS')
    return defaults | read_mirrors(Path(path).expanduser()) if path else defaults


def candidates(config, kind, filename, path, upstream):
    urls = [url.replace('{file}', filename).replace('{path}', path) for url in config.get(kind, ())]
    return tuple(dict.fromkeys([*urls, upstream]))


@dataclass(frozen=True)
class Source:
    target: str
    origin: str
    digest: str
    variable: str

    def __post_init__(self):
        for name in (self.target, self.origin):
            require(valid_name(name) and re.fullmatch(r'[a-zA-Z0-9_+./~-]+', name), 'invalid input path')
        require(re.fullmatch('[0-9a-f]{64}', self.digest), 'invalid SHA-256')

    @property
    def url(self):
        kind, _, tail = self.origin.partition('/')
        require(kind in HOSTS and tail, 'unknown public origin')
        return HOSTS[kind] + tail

    def urls(self, config):
        kind, _, tail = self.origin.partition('/')
        return candidates(config, kind, self.filename, tail, self.url)

    @property
    def filename(self):
        # The codeload URL ends in a tag rather than a filename.
        return Path(self.target if self.origin.startswith('glslang/') else self.origin).name

    def local(self, environ):
        folder = environ.get(self.variable)
        if not folder:
            if environ.get('HARMATTAN_PUBLIC'):
                path = Path(environ['HARMATTAN_PUBLIC'])/self.filename
                if path.is_file():
                    return path
            return None
        # Preserve the existing mirror, original filename, cache-name priority.
        name = self.target.split('/', 1)[1]
        return collect_packages.locate(Path(folder), Path(self.origin), name)


def desktop_packages(profile):
    """Follow the same file sets as hardware.prepare() for supported desktops."""
    stage = {'daily': 'daily', 'resident': 'station'}.get(profile)
    selected = hardware.files(False, desktop=True, modem_check=stage, interactive=stage == 'station')
    names = set(selected) | set(sensors.files()) | set(hardware.HEADERS) | set(sensors.HEADERS)
    if stage == 'station':
        names.add('xz-libs')
    if stage == 'daily':
        names.add('curl-dev')
    if profile == 'wlancond':
        names.add('wireless-regdb')
    return {name+'.apk' for name in names}


def plan(profile):
    require(profile in PROFILES, 'unknown dependency profile')
    groups, aliases = inputs.inventory()
    rows = []
    for name, digest in groups['kernel'].items():
        kind = 'musl' if name == cross.MUSL else 'patch' if name.endswith('.xz') else 'linux'
        rows.append(Source('kernel/'+name, kind+'/'+name, digest, 'LINUX_INPUTS'))
    if profile == 'kernel':
        return rows
    needed = desktop_packages(profile)
    for group, folder, variable in [('base', 'packages', 'APK_SOURCE'), ('hardware', 'hw-cache', 'HW_SOURCE')]:
        for origin, digest in groups[group].items():
            name = aliases[group, origin]
            if group == 'base' and name == 'x11pkg/xvfb.apk':
                continue
            if group == 'hardware' and name not in needed:
                continue
            rows.append(Source(folder+'/'+name, origin, digest, variable))
    require(needed == {row.target.removeprefix('hw-cache/') for row in rows if row.variable == 'HW_SOURCE'},
            'missing desktop hardware pins')
    for name, digest in groups['decoder'].items():
        subdir = 'g/gst-plugins-bad0.10/' if name.startswith('gstreamer') else 'x/xvidcore/'
        rows.append(Source('hw-cache/'+name, 'debian/'+subdir+name, digest, 'DECODER_INPUTS'))
    for name, digest in groups['terminal'].items():
        rows.append(Source('hw-cache/'+name, 'n9/'+name, digest, 'TERMINAL_INPUTS'))
    for name, digest in groups['mesa'].items():
        origin = (ALPINE if name.endswith('.apk') else 'mesa/') + name
        rows.append(Source('mesa/'+name, origin, digest, 'MESA_INPUTS'))
    for part, name in (('driver', build_dummy.DRIVER), ('xserver', build_dummy.SERVER)):
        name += '.tar.bz2'
        rows.append(Source('xorg/'+name, 'xorg/'+part+'/'+name, groups['xorg'][name], 'DUMMY_INPUTS'))
    rows.append(Source('xorg/'+PIXMAN, ALPINE+PIXMAN, PIXMAN_SHA, 'DUMMY_INPUTS'))
    return rows


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require(urlsplit(newurl).scheme == 'https', 'refusing a non-HTTPS redirect')
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected and req.get_method() == 'HEAD':
            redirected.method = 'HEAD'
        return redirected


def download(url):
    return urllib.request.build_opener(SecureRedirect).open(url, timeout=90)


def open_source(urls, filename):
    for url in urls[:-1]:
        try:
            return download(url)
        except (OSError, HTTPException):
            print('Trying next source / 尝试下一个来源', filename, flush=True)
    # Never retry a bad digest or replace a local copy.
    return download(urls[-1])


def verified_copy(stream, dst, digest, label, limit, *, downloading=False):
    h = hashlib.sha256()
    total = 0
    # Small network reads keep slow transfers visible. Only the public input
    # label and byte count are safe to show, never a redirect URL or local path.
    last = time.monotonic() if downloading else None
    with dst.open('xb') as out:
        while data := stream.read(128*1024 if downloading else 1024*1024):
            total += len(data)
            require(total <= limit, 'oversized '+label)
            h.update(data)
            out.write(data)
            if last is not None and time.monotonic()-last >= 20:
                print('Downloading / 下载中', label, total//1024, 'KiB', flush=True)
                last = time.monotonic()
    require(total and h.hexdigest() == digest, 'wrong SHA-256 for '+label)


def acquire(row, target, cache, fetch, environ):
    local = row.local(environ)
    saved = cache/row.digest if cache else None
    if saved and (saved.exists() or saved.is_symlink()):
        require(saved.is_file() and not saved.is_symlink(), 'invalid cache entry for '+row.origin)
    if not local and saved and saved.exists():
        local = saved
    label = row.origin
    require(local or fetch, 'missing '+label+' (set '+row.variable+' or use --fetch)')
    target.parent.mkdir(parents=True, exist_ok=True)
    limit = (64 if row.target.endswith('.apk') else 3072 if row.origin.startswith('llvm/') else 512) * 1024**2
    try:
        with local.open('rb') if local else open_source(row.urls(mirrors(environ)), row.filename) as stream:
            verified_copy(stream, target, row.digest, label, limit, downloading=local is None)
    except (OSError, HTTPException) as exc:
        status = getattr(exc, 'code', None)
        raise ValueError(f'cannot read {label}'+(f' (HTTP {status})' if status else '')+
                         f', supply {row.filename} in {row.variable}') from None
    if saved and local != saved:
        remember(target, cache, row.digest, label)


def remember(target, cache, digest, label):
    # Publish only verified bytes. A concurrent writer can win.
    if not cache:
        return
    saved = cache/digest
    if not saved.exists():
        with scratch.session(cache) as tmp:
            candidate = tmp/'object'
            shutil.copyfile(target, candidate)
            try:
                os.link(candidate, saved)
                return
            except FileExistsError:
                pass
    require(not saved.is_symlink() and inputs.check(cache, digest, digest, None) is None,
            'wrong SHA-256 in cache for '+label)


def header_source(name, local, cache):
    if local and (local/name).is_file():
        return local/name
    if cache:
        saved = cache/build_dummy.INPUTS[name]
        require(not saved.is_symlink(), 'invalid header cache entry')
        if saved.is_file():
            return saved
    return None


def display_headers(root, local, cache, pixman):
    """Keep only the three original headers used to build the dummy driver."""
    for name in ('pciaccess.h', 'pixman.h', 'pixman-version.h'):
        dest = root/'xorg'/name
        digest = build_dummy.INPUTS[name]
        existing = header_source(name, local, cache)
        if existing:
            with existing.open('rb') as source:
                verified_copy(source, dest, digest, name, 1024**2)
        else:
            pci = name == 'pciaccess.h'
            path, pin = ((root/'mesa'/PCI, freedreno.PACKAGES[PCI]) if pci else (pixman, PIXMAN_SHA))
            with packages.payload(path, {'sha256': pin}) as tar:
                member = tar.getmember(('usr/include/' if pci else 'usr/include/pixman-1/')+name)
                require(member.isfile(), 'missing header '+name)
                with tar.extractfile(member) as source:
                    verified_copy(source, dest, digest, name, 1024**2)
        remember(dest, cache, digest, name)


def prepare(rows, out, cache, *, fetch=False, environ=None):
    environ = os.environ if environ is None else environ
    require(not out.exists() and not out.is_symlink(), 'use a fresh output directory')
    require(not fetch or cache, 'fetch needs a private cache directory')
    require(not cache or not cache.resolve().is_relative_to(out.resolve()), 'keep the cache outside the output')
    out.parent.mkdir(parents=True, exist_ok=True)
    if cache:
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    local = Path(environ['DUMMY_INPUTS']) if environ.get('DUMMY_INPUTS') else None
    with scratch.session(out.parent) as tmp:
        root = tmp/'inputs'
        root.mkdir(mode=0o700)
        pixman = tmp/PIXMAN
        for index, row in enumerate(rows, 1):
            if fetch and index % 20 == 0:
                print('Preparing / 准备输入', index, 'of', len(rows), flush=True)
            if row.target == 'xorg/'+PIXMAN:
                if not all(header_source(n, local, cache) for n in ('pixman.h', 'pixman-version.h')):
                    acquire(row, pixman, cache, fetch, environ)
            else:
                acquire(row, root/row.target, cache, fetch, environ)
        if (root/'xorg').exists():
            display_headers(root, local, cache, pixman)
        require(not out.exists() and not out.is_symlink(), 'output appeared during preparation')
        root.rename(out)


def check(rows, folder):
    expected = {row.target: row.digest for row in rows if row.target != 'xorg/'+PIXMAN}
    if any(name.startswith('xorg/') for name in expected):
        expected.update({'xorg/'+k: v for k, v in build_dummy.INPUTS.items()})
    for name, digest in expected.items():
        issue = inputs.check(folder, name, digest, None)
        require(issue is None, f'{issue} {name}')
    return len(expected)


def cache_budget(rows, cache, gib=1):
    return gib if cache and any(not (cache/row.digest).is_file() for row in rows) else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', choices=PROFILES)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--out', type=Path, help='fresh directory, omit to print the manifest')
    mode.add_argument('--check', type=Path, help='check a previously prepared directory offline')
    parser.add_argument('--cache', type=Path, help='private SHA-256 cache')
    parser.add_argument('--fetch', action='store_true', help='fetch missing public archives over HTTPS')
    args = parser.parse_args(argv)
    os.umask(0o077)
    rows = plan(args.profile)
    if not args.out and (args.fetch or args.cache):
        parser.error('--cache and --fetch require --out')
    if not args.out and not args.check:
        for row in rows:
            print(row.digest, row.target, row.url)
        return
    try:
        if args.check:
            print('Checked', check(rows, args.check), 'files')
        else:
            scratch.check(clean=True)
            with resources.reserve_space(args.out, 1, args.cache, cache_budget(rows, args.cache)):
                prepare(rows, args.out, args.cache, fetch=args.fetch)
    except (OSError, ValueError) as error:
        parser.exit(1, (str(error) if isinstance(error, ValueError) else 'input or output unavailable')+'\n')
    print('Verified inputs for', args.profile)


if __name__ == '__main__':
    main()
