"""One pinned, read-only PR1.3 loop filesystem for isolated 6T RAM sessions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from image import require
import linux739
from tools.host import retail_layer

NAME = 'retail.z'
PLAN = 'etc/pr13.pages'
PIN = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['retail_rootfs']
SECONDS = 120
SPACE_GIB = retail_layer.WIRE_LIMIT / (1 << 30)


def stage(source, folder, tree):
    target = folder/NAME
    require(source.is_file() and 0 < source.stat().st_size <= retail_layer.WIRE_LIMIT, 'wrong retail input')
    import image_store
    # Private independent inode even if the source is replaced for the next trial.
    if not image_store.clone_private(source, target):
        with source.open('rb') as stream, target.open('xb') as output:
            shutil.copyfileobj(stream, output)
    with target.open('rb') as stream:
        plan, info = retail_layer.inspect(stream, PIN)
    tree.file(PLAN, plan, 0o400)
    return info


def bindings(tree, retail, probe):
    from core.pr13 import media_actions as actions

    class Descriptors(dict):
        def __missing__(self, key):
            self[key] = retail.read('cat /'+key)
            return self[key]

    paths = actions.projection(Descriptors(), lambda p: p in retail.origins or p in tree.rows, probe=probe)
    require(paths == actions.mounts(probe), 'media selection differs from compile-time binds')
    for path in paths:
        require(path not in tree.rows and retail.resolve('/'+path)[0] == '/'+path, 'unexpected media collision')
    require(retail.resolve('/'+actions.ALIAS)[0] == '/'+actions.MAGIC and
            actions.ALIAS not in tree.rows, 'unexpected magic database link')
    tree.directory('usr/share/file')
    tree.directory('usr/share/misc')
    return list(paths)


def check_mode(meta):
    layer = meta['pr13_layer']
    hw = meta.get('hardware') or {}
    from core.pr13.media_actions import mounts
    probe = meta.get('probe') == 'media'
    require(isinstance(layer, dict) and (not probe or 'media' in layer) and
            ('media' not in layer or layer['media'] == list(mounts(probe))) and
            meta.get('mode') == ('ui-check' if probe else 'panel') and
            (probe or 'probe' not in meta) and meta.get('kernel_release') == linux739.RELEASE and
            meta.get('retail_sha256') == PIN and hw.get('desktop') and hw.get('mcompositor') and
            hw.get('wifi') is False and set(hw) <= linux739.DESKTOP_INFO | {'startup_muted'} and
            not any(key in meta for key in ('companion', 'live_session', 'hot_time',
                                            'maintenance', 'rescue_copy', 'performance', 'camera')) and
            layer.get('retail_sha256') == PIN and
            layer.get('raw_bytes') == retail_layer.SIZE and layer.get('page_bytes') == retail_layer.PAGE and
            type(layer.get('nonempty_page_bytes')) is int and
            0 < layer['nonempty_page_bytes'] <= retail_layer.SIZE and
            layer['nonempty_page_bytes'] % retail_layer.PAGE == 0 and
            type(layer.get('bytes')) is int and 0 < layer['bytes'] <= retail_layer.WIRE_LIMIT and
            all(re.fullmatch('[0-9a-f]{64}', layer.get(k, '')) for k in ('sha256', 'plan_sha256')),
            'expected an isolated offline PR1.3 RAM desktop')
    return layer


def verify(folder, tree, meta):
    present = 'pr13_layer' in meta
    require((PLAN in tree.rows) == present and
            ('bin/load-pack' in tree.rows and b'/etc/pr13.pages' in tree.resolve('bin/load-pack')) == present,
            'inconsistent PR1.3 layer loader')
    require(present or meta.get('probe') != 'media', 'media replay needs the retail layer')
    if present:
        layer = check_mode(meta)
        with (folder/NAME).open('rb') as stream:
            plan, info = retail_layer.inspect(stream, PIN)
        if 'media' in layer:
            from core.pr13.media_actions import ALIAS
            loader = tree.resolve('bin/load-pack')
            require(ALIAS not in tree.rows and ('/'+ALIAS+'\0').encode() in loader and
                    b'../file/magic.mgc\0' in loader, 'wrong libmagic path')
            info['media'] = layer['media']
            for path in info['media']:
                require(path not in tree.rows and ('/'+path+'\0').encode() in tree.resolve('bin/load-pack'),
                        'missing or conflicting retail mount '+path)
        require((b'/usr/share/applications/galleryserviceaction.desktop' in tree.resolve('bin/load-pack'))
                == ('media' in layer), 'unexpected media mount table')
        require(info == layer and tree.resolve(PLAN) == plan and tree.rows[PLAN].mode == 0o100400,
                'PR1.3 layer plan or transport changed')


class Sender:
    """One sequential stream, released only after the paired pack was accepted."""
    def __init__(self, stream, meta):
        info = check_mode(meta)
        self.length = info['bytes']
        stream.seek(0)
        require(os.fstat(stream.fileno()).st_size == self.length and
                hashlib.file_digest(stream, 'sha256').hexdigest() == info['sha256'],
                'changed retail transport')
        self.stream = stream
        self.sent = 0

    def pending(self, report):
        return (self.sent < self.length and report.count(b'\nPACK ready\n') == 1 and
                report.count(b'\nPR13 request=1\n') == 1 and
                report.index(b'\nPACK ready\n') < report.index(b'\nPR13 request=1\n') and
                b'\nPACK result=' not in report and b'\nEarly return:' not in report)

    def write(self, fd):
        data = os.pread(self.stream.fileno(), min(65536, self.length-self.sent), self.sent)
        written = os.write(fd, data)
        require(written > 0, 'stalled retail transfer')
        self.sent += written


def receipt(text, meta):
    rows = re.findall(r'^PR13 (.*)$', text, re.M)
    if 'pr13_layer' not in meta:
        require(not rows and meta.get('probe') != 'media', 'unexpected retail layer')
        return
    info = check_mode(meta)
    require(len(rows) > 1 and re.fullmatch(r'loader_kib=[1-9]\d*', rows[1]), 'missing loader memory reading')
    rows.pop(1)
    expected = ['mounted='+str(len(info['media']))] if 'media' in info else []
    require(len(rows) >= 2 and rows[0] == 'request=1' and rows[2:] == expected, 'incomplete PR1.3 mount receipt')
    match = re.fullmatch(r'ext4=ro pages=1024 wire=(\d+) allocated=(\d+) ms=(\d+) first_us=(\d+)', rows[1])
    require(match and int(match[1]) == info['bytes'] and
            0 < int(match[2]) <= info['nonempty_page_bytes'] and 0 < int(match[3]) <= SECONDS*1000 and
            text.count('\nPACK result=0\n') == 1 and
            text.index('\nPACK ready\n') < text.index('\nPR13 request=1\n') < text.index('\nPR13 loader_kib=') <
            text.index('\nPR13 ext4=ro ') < text.index('\nMODE desktop=ready\n'),
            'unverified PR1.3 RAM filesystem')
    if expected:
        require(text.index('\nPR13 mounted=') < text.index('\nMODE desktop=ready\n'), 'late action mounts')
    return int(match[3])


def check_actions(text):
    """Tie every lca-tool result to the service owner, window and stock renderer."""
    require(re.findall(r'^MEDIA action=(.*)$', text, re.M) == ['0', '1', '2', '3', '4'],
            'incomplete media dispatch')
    groups = re.split(r'^MEDIA action=\d+\n', text, flags=re.M)[1:]
    expected = [('Gallery', 'galleryserviceaction', ['photo']),
                ('Gallery', 'galleryserviceaction', ['next_photo']),
                ('Music', 'musicsuiteinterface', ['audio']),
                ('Music', 'musicsuiteplaylistinterface', ['list_first', 'list_second']),
                ('Music', 'musicsuiteinterface', ['audio_again'])]
    owners = {}
    for role in ('Gallery', 'Music', 'MediaPlayer', 'Parser'):
        matches = re.findall(rf'^OWNER {role} pid=([1-9]\d+) uid=1000 gid=1000$', text, re.M)
        require(len(matches) == 1, 'missing media process '+role)
        owners[role] = matches[0]
    require(owners['Parser'] == owners['MediaPlayer'] and len(set(owners.values())) == 3,
            'wrong media service ownership')
    for group, (role, target, labels) in zip(groups, expected, strict=True):
        require(re.findall(r'^\[\w+\] Media (default|open|owner) rc=.*$', group, re.M) ==
                ['default', 'open', 'owner'] and
                f'[OK] Media default rc=0\n{target}\n' in group and '[OK] Media open rc=0\n' in group and
                f"[OK] Media owner rc=0\n{owners[role]}\n" in group, 'wrong retail dispatcher '+target)
        windows = re.findall(r'^WM media=(\w+) pid=(\d+)$', group, re.M)
        require(windows == [(label, owners[role]) for label in labels], 'wrong foreground owner '+target)
    evidence = re.findall(r'^(?:MEDIA track=|WM media=)(.*)$', text, re.M)
    events = []
    for _, _, labels in expected:
        for label in labels:
            track = {'audio': 1, 'list_first': 3, 'list_second': 4, 'audio_again': 1}.get(label)
            if track:
                events.append(f"{track} renderer={owners['MediaPlayer']}")
            events.append(f"{label} pid={owners['Music' if track else 'Gallery']}")
    require(evidence == events and 'MEDIA playlist=' not in text, 'wrong local playback order')
    listing = re.findall(r'^\[OK\] Media files rc=0\nResults:\n((?:  file:[^\n]+\n)+)', groups[3], re.M)
    require(len(listing) == 1 and sorted(listing[0].splitlines()) ==
            ['  file:///home/user/MyDocs/Music/'+line for line in
             ('MediaTest.m3u, audio/x-mpegurl', 'tone3.mp3, audio/mpeg', 'tone4.mp3, audio/mpeg')],
            'wrong Tracker audio or playlist identification')
    return dict(handlers=3, calls=len(groups), playlist=[3, 4], owners=owners)


def check_frame(key, rgb):
    """Compare full gallery content and the player metadata outside the moving scrubber."""
    from desktop_replay import crop
    from image import sha
    pictures = dict(photo='31b7bbc02ac8acf96931094bb920b3556651c94156b7a327bb4e35935f8b3ec8',
                    next_photo='9a26e4af4b39fc57b8229a2b83cc7db04a8a948180f8bbf0a618fad4c1971ad8')
    if key in pictures:
        require(sha(rgb) == pictures[key], 'wrong selected image '+key)
    else:
        # The player keeps a different control strip after leaving the playlist.
        # Verify the full, fixed region for each state, including pause and skip.
        expected = {
            'audio': '6074a7b621904d2b9a26d8d4930023cb5b4880d3ca0bfe4da14de51edaf76d10',
            'list_first': '5e6f9875f3988f5913b37cf42ed8d8bb3f41329e48a343ed8f9e840c21440db1',
            'list_second': 'dba5882e559da7f0da0acf701f9359b7e0aad90db349e211f4c940836bc5c349',
            'audio_again': 'baa31adb057ff3ebcc1bac9407432b562d1597848385a3ff9cbd971361c730be',
        }
        require(sha(crop(rgb, 0, 558, 480, 748)) == expected.get(key), 'wrong song details '+key)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    retail_layer.pack(args.rootfs, args.out, PIN)
    with args.out.open('rb') as stream:
        print(json.dumps(retail_layer.inspect(stream, PIN)[1], indent=2))
