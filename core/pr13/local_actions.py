"""PR1.3 local contact card and message display actions."""
from tools.host.checks import require

from . import action_routes
from .media_actions import APPS, BUS, CACHE, DEFAULTS, PLUGINS, PREFIX, properties

CONTACT = 'opencontactcardforphonenumber.desktop'
MESSAGE = 'showmessage.desktop'
CONTACTS = PREFIX+'Contacts'
MESSAGING = 'com.nokia.Messaging'
APP_NAMES = {CONTACT: 'com.nokia.contacts', MESSAGE: 'com.nokia.messaging-ui'}
MESSAGING_SERVICE = BUS+'com.nokia.messaging.service'
SERVICES = {
    CONTACTS: ('usr/bin/contacts', BUS+CONTACTS+'.service'),
    MESSAGING: ('usr/bin/messaging-ui', MESSAGING_SERVICE),
}
XML = PLUGINS+CONTACTS+'.xml'
PLUGIN = PLUGINS+'lib'+CONTACTS+'.so'
TRACKER = 'usr/share/contentaction/tracker1.xml'
HIGHLIGHT = 'usr/share/contentaction/highlight1.xml'
INPUTS = {
    APPS+CONTACT: '1b7cfa9a070cbd187aeae9fb5c47bd415bf8d46b72ffe02984286b4fd05a322d',
    APPS+MESSAGE: '5a6965a043468ae13b7b4ba9a24082300a446c3fa52cd72a481e0a61e94a7144',
    HIGHLIGHT: 'c1221f27e3132ba320be377ad4c477fa49a47aeb41e7253f5fb0f1505ed9d01d',
    MESSAGING_SERVICE: '5be00009561571437510173fb3511cb38dba5ef01495f336717d436a00928a2c',
}

# The cache also includes non-default MIME types. Preserve both sets.
_PHONE = frozenset(('x-maemo-highlight/phone-number', 'x-maemo-urischeme/tel',
                    'x-maemo-urischeme/callto', 'x-maemo-urischeme/sms'))
_SMS = frozenset(('x-maemo-nepomuk/sms-message',))
ACTIONS = {
    CONTACT: (CONTACTS, CONTACTS+'Interface.openContactCardForPhoneNumber', _PHONE,
              _PHONE | {'x-maemo-highlight/phone-number-wtai', 'x-maemo-urischeme/wtai'}),
    MESSAGE: (MESSAGING, MESSAGING+'If.showMessage', _SMS,
              _SMS | {'x-maemo-nepomuk/im-message', 'x-maemo-nepomuk/mms-message'}),
}


def check(texts):
    """Match the two hidden entries to their actual session providers."""
    defaults, cache = properties(texts[DEFAULTS]), properties(texts[CACHE])
    for target, route in action_routes.declarations(texts, ACTIONS):
        name, method, keys, mimes = ACTIONS[target]
        fields = properties(texts[APPS+target])
        require(fields.get('Type') == 'Application' and fields.get('NotShowIn') == 'X-MeeGo;' and
                route.command is None and route.method == method and
                set(fields.get('MimeType', '').rstrip(';').split(';')) == mimes and
                {key for key, value in defaults.items() if value.rstrip(';') == target} == keys and
                {key for key, value in cache.items() if target in value.split(';')} == mimes,
                'changed local action '+target)
        expected = ('mservice', XML, PLUGIN) if target == CONTACT else ('bus-interface', '', '')
        require(route.service == name and route.candidates == (name,) and
                (route.match, route.xml, route.plugin) == expected, 'wrong local provider '+name)
        program, service = SERVICES[name]
        activation = properties(texts.get(service, ''))
        command = '/usr/bin/invoker --type=m /'+program+' -prestart'
        if target == CONTACT:
            command += ' -service'
        require(activation.get('Name') == name and activation.get('Exec') == command and
                activation.get('Interface') == method.rpartition('.')[0],
                'wrong local activation '+name)
