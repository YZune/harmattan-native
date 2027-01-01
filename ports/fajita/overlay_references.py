"""Read replay references from the same authenticated PR1.3 stream as the phone.

resize2fs can move any 4 KiB file block. Locate the original bytes once when
building, recording only their offsets. Verification reads only those slices
during the existing full-image digest check and pins every result independently.
"""
from collections import defaultdict

import compositor
import retail_pixels as pixels
from image import Tree, require, sha
from tools.host.retail_layer import PAGE

BLOCK = 4096
MAX_FILE = 1 << 20


def pins(*, motion, desktop, lifecycle=True):
    names = [pixels.KEYBOARD, pixels.KEY_SHADOW, pixels.EDIT_SHADOW, pixels.ELAPSED,
             pixels.MENU+'volume-background.png', *pixels.PLAYER]
    if motion:
        names += [pixels.CLOSE_ICON, pixels.DIMMER, pixels.SHADOW]
    result = {name: pixels.PINS[name] for name in names}
    if motion:
        result[compositor.SWIPE] = compositor.ORIGINALS[compositor.SWIPE]
        if lifecycle:
            import launcher
            for app in ('clock', 'calculator'):
                path = launcher.SPLASH+app+'-splash.jpg'
                result[path] = launcher.ENTRIES[path]
    if desktop:
        for name, (_, _, digest, _) in pixels.GUIDE.items():
            result['usr/share/userguide/contents/images/'+name+'-video-thumbnail.png'] = digest
    return result


class Locate:
    def __init__(self, retail, expected):
        from core.pr13.retail import read_originals
        paths = [retail.resolve('/'+name) for name in expected]
        files = read_originals(retail.fs, [(path, size) for path, _, size in paths])
        self.prefix = min(16, min((len(data)-1) % BLOCK+1 for data in files))
        self.pending = defaultdict(list)
        self.index = {}
        for (name, pin), data in zip(expected.items(), files, strict=True):
            require(0 < len(data) <= MAX_FILE and sha(data) == pin, 'wrong PR1.3 artwork '+name)
            offsets = []
            for i in range(0, len(data), BLOCK):
                block = data[i:i+BLOCK]
                self.pending[block[:self.prefix]].append((block, offsets, len(offsets)))
                offsets.append(None)
            self.index[name] = [len(data), offsets]

    def page(self, offset, data):
        if not self.pending:
            return
        for pos in range(0, len(data), BLOCK):
            key = data[pos:pos+self.prefix]
            if key not in self.pending:
                continue
            for block, offsets, slot in self.pending.pop(key):
                if data.startswith(block, pos):
                    offsets[slot] = offset+pos
                else:
                    self.pending[key].append((block, offsets, slot))

    def finish(self):
        require(not self.pending, 'missing PR1.3 reference in lower filesystem')
        return self.index


class Read:
    def __init__(self, index, expected, size):
        require(isinstance(index, dict) and index.keys() == expected.keys(), 'wrong reference inventory')
        self.pages = defaultdict(list)
        self.checks = {}
        for name, pin in expected.items():
            item = index[name]
            require(isinstance(item, list) and len(item) == 2, 'invalid reference record')
            length, offsets = item
            require(type(length) is int and 0 < length <= MAX_FILE and isinstance(offsets, list) and
                    len(offsets) == (length+BLOCK-1)//BLOCK, 'wrong reference size')
            target = bytearray(length)
            self.checks[name] = target, pin
            for n, offset in enumerate(offsets):
                require(type(offset) is int and offset % BLOCK == 0 and 0 <= offset < size, 'wrong reference offset')
                self.pages[offset//PAGE].append((offset % PAGE, memoryview(target)[n*BLOCK:(n+1)*BLOCK]))

    def page(self, offset, data):
        for start, target in self.pages.pop(offset//PAGE, ()):
            target[:] = data[start:start+len(target)]

    def finish(self):
        require(not self.pages, 'missing PR1.3 reference pages')
        result = Tree()
        for name, (data, pin) in self.checks.items():
            require(sha(data) == pin, 'wrong lower filesystem reference '+name)
            result.file(name, bytes(data))
        return result
