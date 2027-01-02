#!/usr/bin/env python3
"""Check the exact source set in Git's index, or in an exported source tree."""
import argparse
import hashlib
import html
import os
from pathlib import Path
import re
import subprocess
import unicodedata
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
ROOT_DOCS = {'README', 'AGENTS', 'LEGAL', 'STATUS', 'CONTRIBUTING', 'ROADMAP', 'SECURITY',
             'CODE_OF_CONDUCT', 'CHANGELOG'}
ROOT_FILES = {'.gitignore', '.gitattributes', 'LICENSE', 'NOTICE', 'start'} | {
    title + suffix for title in ROOT_DOCS for suffix in ('.md', '.zh-CN.md')
}
PR_TEMPLATE = '.github/PULL_REQUEST_TEMPLATE.md'
FORMS = {PR_TEMPLATE, '.github/ISSUE_TEMPLATE/bug.yml', '.github/ISSUE_TEMPLATE/proposal.yml',
         '.github/ISSUE_TEMPLATE/config.yml'}
GITHUB_FILES = FORMS | {'.github/workflows/host.yml'}
PAGES = {'docs/.nojekyll', 'docs/index.html', 'docs/harmattan.css', 'docs/harmattan.js'}
# Only the reviewed camera frames documented in docs/photos/ are publishable.
PHOTOS = {
    'docs/photos/launcher.jpg': '37d8dbeb39accdf4d9e27a6c6b3d19a03259e17f4e86bd960d9b5097a9a2c075',
    'docs/photos/lock-screen.jpg': '853e6d78f45058cd88812815221464c3dc3dca0a4e5e288b69108e5156045cf4',
    'docs/photos/open-apps.jpg': '2249a4018008591bd9eddb03138f1ea3b6fc0693717bd0fe1f8a1fdc32928130',
}
LOCKS = {'docs/guest-media.json', 'ports/fajita/inputs.json'}
PRIVATE = {'.git', 'artifacts', 'downloads', 'extracted', 'local', '.venv', '__pycache__',
           '.harmattan-tmp', '.harmattan-images', '.harmattan-cache', '.harmattan-storage'}
MAX_BYTES = 1_000_000
# /home/user/ is the fixed Harmattan guest account.
SENSITIVE = re.compile(
    r'/(?:Users/|home/(?!user/))[\w.-]+/|-----BEGIN [\w ]*PRIVATE KEY-----|'
    r'\b(?:gh[pousr]_[a-zA-Z0-9]{30,}|github_pat_[a-zA-Z0-9_]{40,})\b|'
    r'"(?:serial_sha256|panel_usb_id|image_sha256)"\s*:\s*"[^"]+"'
)


def private(name):
    return name.casefold() in PRIVATE or name.casefold().startswith('.harmattan-work-')


def allowed(name):
    if any(private(p) for p in Path(name).parts):
        return False
    if name in ROOT_FILES or name in GITHUB_FILES or name in PAGES or name in LOCKS or name in PHOTOS or name in (
            'docs/mirrors.json',
            'core/pr13/audio.py', 'core/pr13/upstart.py', 'core/pr13/first_use.py', 'core/pr13/desktop_boot.py',
            'core/pr13/session_services.py', 'ports/fajita/upstart/lib.rs', 'ports/fajita/upstart/bluetooth.rs',
            'ports/fajita/gallery_order/lib.rs',
            'ports/fajita/qmkeys/lib.rs', 'ports/fajita/player_pcm/lib.rs', 'ports/fajita/local_actions/lib.rs',
            'core/pr13/media_actions.py', 'core/pr13/action_routes.py', 'core/pr13/local_actions.py',
            'core/pr13/exclusions.py', 'core/pr13/dbus_subtractive.py', 'core/pr13/identities.py',
            'core/pr13/overlay_jobs.py', 'ports/fajita/aegis_exec/lib.rs', 'ports/fajita/aegis_exec/activation.rs',
            'ports/fajita/aegis_exec/settings.rs', 'ports/fajita/upstart/session_address.rs',
            'ports/fajita/upstart/storage.rs',
            'tools/host/retail_layer.py', 'ports/fajita/retail_layer/lib.rs',
            'core/pr13/retail.py', 'tools/host/checks.py', 'tools/host/elf.py',
            'tools/host/host_resources.py', 'tools/host/host_work.py', 'tools/host/artifacts.py', 'tools/host/fdt.py',
            'tools/host/kgzip.py', 'tools/host/newc.py', 'tools/tests/test_layers.py',
            'tools/tests/test_graphics.py',
            'adapters/graphics/app-gles-stubs.c', 'adapters/graphics/canvas.h',
            'adapters/graphics/card_wire.h', 'adapters/graphics/compositor-compat.c',
            'adapters/graphics/egl-window.c', 'adapters/graphics/egl_client.h',
            'adapters/graphics/egl_objects.h', 'adapters/graphics/egl_pixmap.h',
            'adapters/graphics/fd_rights.h', 'adapters/graphics/gles-client.c',
            'adapters/graphics/gles_arrays.h', 'adapters/graphics/gles_connection.h',
            'adapters/graphics/gles_transfer.h', 'adapters/graphics/gles_transport.h',
            'adapters/graphics/motion_grid.h', 'adapters/graphics/motion_quad.h',
            'adapters/graphics/paint.cpp', 'adapters/graphics/raster.cpp',
            'adapters/graphics/screen_x11.h', 'adapters/graphics/startup_signal.h',
            'adapters/graphics/backend.h', 'adapters/graphics/backend.rs', 'adapters/graphics/bridge.py',
            'adapters/graphics/dmabuf.rs', 'adapters/graphics/frame_map.h', 'adapters/graphics/gbm_surface.h',
            'adapters/graphics/gles-worker.c', 'adapters/graphics/gles_api.py', 'adapters/graphics/gles_channel.h',
            'adapters/graphics/gles_io.h', 'adapters/graphics/gles_objects.h', 'adapters/graphics/gles_protocol.h',
            'adapters/graphics/gles_wire.h', 'adapters/graphics/mesa.py', 'adapters/graphics/pbuffer_surface.h',
            'adapters/graphics/readback.rs', 'adapters/graphics/screen_wire.h', 'tools/host/cross.py',
            'tools/host/apk.py',
            'adapters/display/geometry.rs', 'adapters/input/mod.rs', 'adapters/input/contacts.rs',
            'adapters/input/mtev.rs', 'adapters/input/touch.rs', 'adapters/input/tests.rs',
            'ports/astonc/adreno.rs', 'ports/astonc/aa551.rs', 'ports/astonc/gui.rs', 'ports/astonc/handoff.rs',
            'ports/astonc/init.rs', 'ports/astonc/input.rs', 'ports/astonc/pr13.rs',
            'ports/astonc/routing.rs', 'ports/astonc/xroot.rs', 'ports/astonc/flip.rs',
            'ports/astonc/live.rs', 'ports/astonc/tests/live.rs',
            'ports/astonc/direct.rs', 'ports/astonc/inflate.rs', 'ports/astonc/pages.rs',
            'ports/astonc/scene.rs', 'ports/astonc/session.rs',
            'ports/astonc/supplement.rs', 'ports/astonc/windows.rs', 'ports/astonc/tests/desktop.rs',
            'ports/astonc/tests/edge.rs', 'ports/astonc/tests/capture.rs',
            'ports/fajita/panel-state/Kbuild', 'ports/fajita/scale.comp', 'ports/fajita/card.comp',
            'ports/fajita/kernel739/fajita.config', 'ports/fajita/connectivity.rs', 'ports/fajita/mpi_exit.rs',
            'ports/fajita/camera/main.rs', 'ports/fajita/camera/camss.rs', 'ports/fajita/camera/pixels.rs',
            'ports/fajita/camera/lib.rs', 'ports/fajita/camera/probe.rs',
            'ports/fajita/camera/flash.rs', 'ports/fajita/camera/source.rs',
            'ports/fajita/position.rs', 'ports/fajita/gallery.rs', 'ports/fajita/memnotify.rs', 'ports/fajita/uim/lib.rs',
            'ports/fajita/uim/timing.rs', 'ports/fajita/baseband/net_attrs.rs',
            'ports/fajita/cellular/lib.rs', 'ports/fajita/cellular/bus.rs', 'ports/fajita/cellular/replay.rs',
            'ports/fajita/baseband/lib.rs', 'ports/fajita/baseband/qrtr.rs', 'ports/fajita/baseband/qmi.rs',
            'ports/fajita/baseband/data.rs', 'ports/fajita/baseband/rmnet.rs', 'ports/fajita/baseband/daily.rs',
            'ports/fajita/baseband/mobile.rs', 'ports/fajita/baseband/timing.rs',
            'ports/fajita/cellular/mobile.rs', 'ports/fajita/cellular/mobile_check.rs',
            'ports/fajita/baseband/handset.rs', 'ports/fajita/baseband/pickup.rs', 'ports/fajita/cellular/phone.rs', 'ports/fajita/cellular/permission.rs',
            'ports/fajita/baseband/sms.rs', 'ports/fajita/cellular/sms.rs', 'ports/fajita/cellular/text.rs',
            'ports/fajita/cellular/chirp.rs', 'ports/fajita/cellular/call_pixmap.rs', 'ports/fajita/cellular/identity.rs',
            'ports/fajita/baseband/signal.rs', 'ports/fajita/baseband/voice.rs', 'ports/fajita/baseband/ims.rs',
            'ports/fajita/baseband/linux.rs', 'ports/fajita/baseband/tests.rs', 'ports/fajita/baseband/serving.rs',
            'ports/fajita/wcn739/lib.rs', 'ports/fajita/wcn739/connect.rs', 'ports/fajita/wcn739/interface.rs',
            'ports/fajita/wcn739/lease.rs', 'ports/fajita/wcn739/web.rs', 'ports/fajita/wcn739/mce.rs',
            'ports/fajita/wcn739/radio.rs', 'ports/fajita/wcn739/requests.rs', 'ports/fajita/wcn739/permit.rs'):
        return True
    suffix = Path(name).suffix
    return ((name.startswith('docs/') and suffix == '.md') or
            (name.startswith('scripts/') and suffix == '.py') or
            (name.startswith('common/') and suffix in {'.c', '.h', '.S'}) or
            (name.startswith(('adapters/graphics/egl/', 'adapters/graphics/gles/', 'ports/fajita/scanout/')) and suffix == '.rs') or
            (name.startswith('ports/fajita/mac/') and suffix == '.swift') or
            (name.startswith('ports/') and suffix in {'.c', '.h', '.cpp', '.S', '.py', '.md'}) or
            name in {'ports/fajita/power.context', 'ports/fajita/session.conf', 'ports/fajita/xorg.conf'})


def indexed_blobs(result):
    # Request exactly the staged object IDs, even if the working tree changes.
    # A single long-lived process avoids spawning Git for every source file.
    with subprocess.Popen(['git', 'cat-file', '--batch'], cwd=ROOT,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as git:
        for item in result.decode().split('\0'):
            if not item:
                continue
            fields, name = item.split('\t', 1)
            mode, blob, stage = fields.split()
            if mode not in ('100644', '100755') or stage != '0' or not allowed(name):
                raise ValueError(f'unexpected path, mode or stage: {name}')
            oid = blob.encode('ascii')
            git.stdin.write(oid + b'\n')
            git.stdin.flush()
            header = git.stdout.readline().split()
            if len(header) != 3 or header[:2] != [oid, b'blob'] or not header[2].isdigit():
                raise ValueError(f'unexpected Git object: {name}')
            size = int(header[2])
            if size > MAX_BYTES:
                raise ValueError(f'unexpected source size: {name}')
            data = git.stdout.read(size)
            if len(data) != size or git.stdout.read(1) != b'\n':
                raise ValueError(f'incomplete Git object: {name}')
            yield name, data
        git.stdin.close()
        if git.wait():
            raise ValueError('failed to read Git objects')


def walk_error(error):
    raise error


def selected(index):
    if index:
        result = subprocess.check_output(['git', 'ls-files', '--stage', '-z'], cwd=ROOT)
        yield from indexed_blobs(result)
    else:
        for parent, dirs, files in os.walk(ROOT, onerror=walk_error):
            # A source archive must not contain even an ignored private directory.
            for name in dirs + files:
                path = Path(parent) / name
                if private(name) or path.is_symlink():
                    raise ValueError(f'unexpected private path or link: {path.relative_to(ROOT)}')
            for name in files:
                path = Path(parent) / name
                relative = path.relative_to(ROOT).as_posix()
                if not allowed(relative) or not path.is_file() or path.stat().st_size > MAX_BYTES:
                    raise ValueError(f'unexpected export entry: {relative}')
                yield relative, path.read_bytes()


def sections(markdown):
    """GitHub-style fragments for the ATX headings used in the project guides."""
    seen = set()
    for heading in re.findall(r'^#{1,6}[ \t]+(.+)$', markdown, re.M):
        title = html.unescape(re.sub(r'\[([^]]+)\]\([^)]+\)', r'\1', heading)).strip().lower()
        base = ''.join(c for c in title if c in ' -_' or unicodedata.category(c)[0] in 'LMN')
        base = base.replace(' ', '-')
        fragment = base
        i = 1
        while fragment in seen:
            fragment = f'{base}-{i}'
            i += 1
        seen.add(fragment)
    return seen


def shell_examples(markdown):
    """Compare runnable blocks, allowing translated full-line comments."""
    blocks = re.findall(r'^```(?:sh|bash)[ \t]*\n(.*?)^```[ \t]*$', markdown, re.M | re.S)
    return [[line.rstrip() for line in block.splitlines()
             if line.strip() and not line.lstrip().startswith('#')] for block in blocks]


def check(files):
    errors = []
    documents = {}
    examples = {}
    required_files = LOCKS | {'README.md', 'LICENSE', 'NOTICE', 'docs/mirrors.json'}
    if PAGES & files.keys():
        required_files.update(PAGES)
    if (PHOTOS.keys() | PAGES) & files.keys():
        required_files.update(PHOTOS)
        required_files.update({'docs/photos/README.md', 'docs/photos/README.zh-CN.md'})
    for required in sorted(required_files):
        if required not in files:
            errors.append(f'required source missing: {required}')
    for name, data in files.items():
        if name in PHOTOS:
            if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != PHOTOS[name]:
                errors.append(f'unreviewed photo: {name}')
            continue
        if not allowed(name) or len(data) > MAX_BYTES or b'\x00' in data:
            errors.append(f'unexpected source path, size or binary data: {name}')
            continue
        try:
            text = data.decode('utf-8')
        except UnicodeError:
            errors.append(f'non-UTF-8 file: {name}')
            continue
        if SENSITIVE.search(text):
            errors.append(f'possible personal path or credential: {name}')
        # GitHub displays a single form per task. Both languages share that form.
        if name in FORMS and not (re.search('[a-zA-Z]', text) and re.search('[\u4e00-\u9fff]', text)):
            errors.append(f'missing bilingual form text: {name}')
        if not name.endswith('.md'):
            continue
        examples[name] = shell_examples(text)
        documents[name] = re.sub(r'```.*?```', '', text, flags=re.S)
        other = (name.removesuffix('.zh-CN.md') + '.md' if name.endswith('.zh-CN.md')
                 else name.removesuffix('.md') + '.zh-CN.md')
        if name != PR_TEMPLATE and other not in files:
            errors.append(f'missing translation: {other}')
        if other in examples and examples[other] != examples[name]:
            first, second = sorted((name, other))
            errors.append(f'shell examples differ: {first} and {second}')
    anchors = {name: sections(text) for name, text in documents.items()}
    for name, text in documents.items():
        for url in re.findall(r'\]\(([^)]+)\)', text):
            dest = urlsplit(url)
            if dest.scheme in ('http', 'https'):
                continue
            path = name if url.startswith('#') else os.path.normpath(
                os.path.join(os.path.dirname(name), unquote(dest.path)))
            if dest.scheme or dest.netloc or path not in files:
                errors.append(f'broken or non-local link in {name}: {url}')
            elif dest.fragment and path in anchors and unquote(dest.fragment) not in anchors[path]:
                errors.append(f'broken section link in {name}: {url}')
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--index', action='store_true', help='require a Git checkout')
    args = parser.parse_args()
    index = (ROOT / '.git').exists()
    if args.index and not index:
        parser.error('Git index unavailable')
    try:
        if index:
            # Inspect local leases and artifact growth without changing the checkout.
            import scratch
            scratch.check()
        files = dict(selected(index))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc)) from exc
    errors = check(files)
    if errors:
        raise SystemExit('\n'.join(errors))
    print('Checked', len(files), 'source files and local links in', 'Git index' if index else 'source tree')


if __name__ == '__main__':
    main()
