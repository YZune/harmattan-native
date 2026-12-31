"""Use the same PR1.3 media actions in the boot archive and the read-only layer."""
from image import require, sha
from core.pr13 import media_actions as media


def paths(retail, available, *, probe):
    """Derive the selection from all defaults on the locked volume."""
    class Descriptors(dict):
        def __missing__(self, key):
            self[key] = retail.read('cat /'+key)
            return self[key]

    selected = media.projection(Descriptors(), available, probe=probe)
    require(selected == media.mounts(probe), 'media selection differs from reviewed paths')
    for name in selected:
        require(retail.resolve('/'+name)[0] == '/'+name, 'redirected media input '+name)
    require(retail.resolve('/'+media.ALIAS)[0] == '/'+media.MAGIC, 'unexpected magic database link')
    return selected


def select(retail, tree, *, probe):
    selected = paths(retail, lambda name: name in retail.index, probe=probe)
    for name in (*selected, media.ALIAS):
        require(name not in tree.rows and name not in retail.index, 'duplicate media input '+name)
    # The original dlopen plugins have mode 0644. check_elf checks their
    # symbols and the Tracker host regardless of the executable bit.
    for name in selected:
        retail.include('/'+name, executable=name == media.TOOL)
    tree.link(media.ALIAS, '/'+media.MAGIC, relative=True)


def verify(tree, meta):
    """Check the actual archive, including when inspecting a pre-migration image."""
    packed = 'pr13_media' in meta
    probe = meta.get('probe') in ('media', 'local_actions')
    sources = meta.get('sources', {})
    expected = set(media.mounts(probe)) if packed else set()
    known = set(media.mounts(True))
    require(known & tree.rows.keys() == expected == known & sources.keys() and
            (media.ALIAS in tree.rows) == packed and media.ALIAS not in sources,
            'unexpected packed media files or sources')
    if not packed:
        return
    # linux739.check_mode checks which sessions may request this file set.
    require(meta['pr13_media'] is True and 'pr13_layer' not in meta, 'invalid packed media desktop')
    alias = tree.rows[media.ALIAS]
    require(alias.mode == 0o120777 and alias.data == b'../file/magic.mgc' and
            tree.target(media.ALIAS) == media.MAGIC, 'wrong libmagic lookup path')
    records = []
    for name in sorted(expected):
        entry = tree.rows[name]
        digest = sha(entry.data)
        require(entry.mode == (0o100755 if name == media.TOOL else 0o100644) and
                sources[name] == dict(source='/'+name, sha256=digest), 'wrong media input '+name)
        if name == media.TOOL:
            require(digest == media.TOOL_SHA256, 'wrong media replay command')
        else:
            records.append(name+' '+digest+'\n')
    require(sha(''.join(records).encode()) == media.FILES_SHA256, 'changed PR1.3 media files')
