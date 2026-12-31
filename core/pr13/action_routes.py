"""Relate PR1.3 content actions to their declared providers without starting them."""
from dataclasses import dataclass
import shlex
from xml.etree import ElementTree

from .media_actions import APPS, BUS, PLUGINS, properties


@dataclass(frozen=True)
class Route:
    method: str
    command: str | None
    match: str
    service: str
    candidates: tuple[str, ...]
    xml: str
    plugin: str


def plugins(texts):
    """Index both names and interfaces so a second provider cannot hide behind another filename."""
    providers = {}
    for path, text in texts.items():
        if path.startswith(PLUGINS) and path.endswith('.xml'):
            try:
                root = ElementTree.fromstring(text)
            except ElementTree.ParseError:
                # A malformed document cannot satisfy an expected registration.
                continue
            providers[path] = (root.findtext('name', ''), root.findtext('filepath', '').lstrip('/'),
                               {item.text for item in root.findall('interface/name')})
    return providers


def declarations(texts, targets):
    """Only the locked filesystem supplies expected routes, including absent targets."""
    providers = plugins(texts)
    interfaces = {}
    for path, text in texts.items():
        if path.startswith(BUS) and path.endswith('.service'):
            fields = properties(text)
            if fields.get('Interface') and fields.get('Name'):
                interfaces.setdefault(fields['Interface'], set()).add(fields['Name'])

    for target in sorted(targets):
        fields = properties(texts.get(APPS+target, ''))
        method = fields.get('X-Maemo-Method', '')
        command = fields.get('Exec')
        service = fields.get('X-Maemo-Service', '')
        interface = method.rpartition('.')[0]
        # The method prefix names an interface, not necessarily a bus name.
        # E.g. ContactsInterface belongs to Contacts. Calendar also has a
        # Splashless activation, but only Calendar declares the XML provider.
        matches = [(name, path, plugin) for path, (name, plugin, names) in providers.items()
                   if (not service or name == service) and (interface in names if method else bool(service))]
        candidates = interfaces.get(interface, set()) | {name for name, _, _ in matches}
        xml = plugin = ''
        if len(matches) == 1:
            match = 'explicit' if service else 'mservice'
            service, xml, plugin = matches[0]
        elif len(matches) > 1:
            match = 'ambiguous'
        elif service:
            match = 'explicit'
        elif len(candidates) == 1:
            match = 'bus-interface'
            service, = candidates
        elif candidates:
            match = 'ambiguous'
        else:
            match = 'exec' if command and not method else 'unknown'
        yield target, Route(method, command, match, service, tuple(sorted(candidates)), xml, plugin)


def executables(command):
    """Recognise only direct commands and invoker lines in the original declarations."""
    words = shlex.split(command)
    prefixes = ('/usr/bin/', '/bin/', '/usr/sbin/', '/sbin/', '/opt/', '/usr/lib/tracker/')
    if not words:
        return ()
    if words[0] in ('invoker', '/usr/bin/invoker'):
        targets = [word[1:] for word in words[1:] if word.startswith(prefixes)]
        return ('usr/bin/invoker', *targets) if len(targets) == 1 else ()
    return (words[0][1:],) if words[0].startswith(prefixes) else ()
