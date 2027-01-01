"""Add the original contact and message actions to the configured desktop."""
from image import require, sha
from core.pr13 import local_actions as local, media_actions as media


def select(retail, tree, *, daily):
    # The ordinary desktop already carries these providers and lookup tables.
    for path in (media.DEFAULTS, media.CACHE, local.XML, local.PLUGIN, local.TRACKER,
                 local.SERVICES[local.CONTACTS][1], *(program for program, _ in local.SERVICES.values())):
        require(path in retail.index, 'missing local action dependency '+path)
    for path in local.INPUTS:
        # On daily images select_phone has already selected this activation.
        shared = daily and path == local.MESSAGING_SERVICE
        require(path not in tree.rows and (path in retail.index) == shared and
                retail.resolve('/'+path)[0] == '/'+path, 'unexpected local action input '+path)
        if shared:
            source, _, _, executable = retail.index[path]
            require(source == '/'+path and not executable, 'wrong daily Messaging activation')
        else:
            retail.include('/'+path)


def verify(tree, meta):
    sources = meta.get('sources', {})
    packed = 'pr13_local_actions' in meta
    # message_bus also checks the shared activation on historical daily images.
    exclusive = local.INPUTS.keys() - {local.MESSAGING_SERVICE}
    expected = exclusive if packed else set()
    require(exclusive & tree.rows.keys() == expected == exclusive & sources.keys(),
            'unexpected local action files or sources')
    if not packed:
        return
    require(meta['pr13_local_actions'] is True and meta.get('pr13_media') is True,
            'invalid local action desktop')
    for path, pin in local.INPUTS.items():
        require(path in tree.rows and tree.rows[path].mode == 0o100644 and
                sources.get(path) == dict(source='/'+path, sha256=pin) and sha(tree.rows[path].data) == pin,
                'wrong local action input '+path)
    # Existing launcher and desktop pins cover the shared files. Check access
    # and resolve every registration, including competing declarations.
    for path in (media.DEFAULTS, media.CACHE, local.XML, local.TRACKER, local.SERVICES[local.CONTACTS][1]):
        require(path in tree.rows and tree.rows[path].mode == 0o100644,
                'inaccessible local action declaration '+path)
    require(local.PLUGIN in tree.rows and tree.rows[local.PLUGIN].mode == 0o100755,
            'missing Contacts provider')
    texts = {path: tree.resolve(path).decode() for path in tree.rows
             if path in (media.DEFAULTS, media.CACHE, media.APPS+local.CONTACT, media.APPS+local.MESSAGE)
             or (path.startswith(media.BUS) and path.endswith('.service'))
             or (path.startswith(media.PLUGINS) and path.endswith('.xml'))}
    local.check(texts)
