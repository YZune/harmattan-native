"""The offline desktop and daily share the same two hidden PR1.3 actions."""
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image
import local_actions as pack
from core.pr13 import local_actions as local, media_actions as media


class LocalActions(unittest.TestCase):
    def setUp(self):
        self.texts = {
            media.DEFAULTS: '', media.CACHE: '',
            local.XML: (f'<service><name>{local.CONTACTS}</name><filepath>/{local.PLUGIN}</filepath>'
                        f'<interface><name>{local.CONTACTS}Interface</name></interface></service>'),
            local.TRACKER: 'tracker', local.HIGHLIGHT: 'highlight',
        }
        for target, (name, method, keys, mimes) in local.ACTIONS.items():
            self.texts[media.APPS+target] = ('Type=Application\nNotShowIn=X-MeeGo;\n'
                                             f'X-Maemo-Method={method}\nMimeType={";".join(sorted(mimes))};\n')
            for path, types in ((media.DEFAULTS, keys), (media.CACHE, mimes)):
                self.texts[path] += ''.join(f'{key}={target}\n' for key in sorted(types))
            program, service = local.SERVICES[name]
            suffix = ' -service' if target == local.CONTACT else ''
            self.texts[service] = (f'Name={name}\nInterface={method.rpartition(".")[0]}\n'
                                   f'Exec=/usr/bin/invoker --type=m /{program} -prestart{suffix}\n')

    def test_descriptors_preserve_the_hidden_targets_and_original_methods(self):
        local.check(self.texts)
        self.assertEqual([len(self.texts[path].splitlines()) for path in (media.DEFAULTS, media.CACHE)], [5, 9])
        contact_service = local.SERVICES[local.CONTACTS][1]
        for path, original, substitute in (
                (media.DEFAULTS, 'x-maemo-urischeme/tel', 'x-maemo-urischeme/wtai'),
                (media.CACHE, 'x-maemo-nepomuk/im-message', 'x-maemo-nepomuk/other'),
                (media.APPS+local.CONTACT, 'phone-number-wtai', 'other'),
                (media.APPS+local.MESSAGE, 'NotShowIn', 'OnlyShowIn'),
                (media.APPS+local.MESSAGE, 'showMessage', 'sendMessage'),
                (contact_service, ' -service', ''), (local.MESSAGING_SERVICE, ' -prestart', ''),
                (local.MESSAGING_SERVICE, 'MessagingIf', 'MApplicationIf'),
                (local.MESSAGING_SERVICE, 'Name=com.nokia.Messaging', 'Name=com.nokia.messaging-ui')):
            with self.subTest(path=path, original=original), self.assertRaises(ValueError):
                local.check(self.texts | {path: self.texts[path].replace(original, substitute)})
        with self.assertRaises(ValueError):
            local.check(self.texts | {media.PLUGINS+'other.xml': self.texts[local.XML]})
        with self.assertRaises(ValueError):
            local.check(self.texts | {media.BUS+'other.service': 'Name=other\nInterface=com.nokia.MessagingIf'})

    def retail(self, daily):
        index = dict.fromkeys(self.texts.keys()-local.INPUTS.keys())
        index[local.PLUGIN] = None
        for program, _ in local.SERVICES.values():
            index[program] = None
        if daily:
            index[local.MESSAGING_SERVICE] = ('/'+local.MESSAGING_SERVICE, 1, 1, False)
        calls = []
        return SimpleNamespace(index=index, include=calls.append, resolve=lambda path: (path,)), calls

    def test_daily_reuses_the_single_phone_activation(self):
        for daily in (False, True):
            retail, calls = self.retail(daily)
            pack.select(retail, image.Tree(), daily=daily)
            expected = {'/'+path for path in local.INPUTS}
            if daily:
                expected.remove('/'+local.MESSAGING_SERVICE)
            self.assertCountEqual(calls, expected)
            with self.assertRaises(ValueError):
                pack.select(retail, image.Tree(), daily=not daily)
            del retail.index[local.TRACKER]
            with self.assertRaises(ValueError):
                pack.select(retail, image.Tree(), daily=daily)
        retail, _ = self.retail(False)
        retail.resolve = lambda path: ('/elsewhere',)
        with self.assertRaises(ValueError):
            pack.select(retail, image.Tree(), daily=False)

    def test_archive_modes_markers_and_origins(self):
        tree = image.Tree()
        tree.file(local.PLUGIN, b'provider', 0o755)
        sources = {}
        for path, text in self.texts.items():
            tree.file(path, text.encode())
            sources[path] = dict(source='/'+path, sha256=image.sha(text.encode()))
        meta = dict(pr13_media=True, pr13_local_actions=True, sources=sources)
        pins = {path: sources[path]['sha256'] for path in local.INPUTS}
        self.enterContext(patch.dict(local.INPUTS, pins))
        pack.verify(tree, meta)
        for path in (*local.INPUTS, local.TRACKER, local.PLUGIN, local.XML, local.SERVICES[local.CONTACTS][1]):
            with self.subTest(path=path):
                old = tree.rows.pop(path)
                with self.assertRaises(ValueError):
                    pack.verify(tree, meta)
                tree.rows[path] = replace(old, mode=0o100600)
                with self.assertRaises(ValueError):
                    pack.verify(tree, meta)
                tree.rows[path] = old
        for path in local.INPUTS:
            old = tree.rows[path]
            tree.rows[path] = replace(old, data=old.data+b' ')
            forged = sources | {path: dict(source='/'+path, sha256=image.sha(tree.rows[path].data))}
            with self.assertRaises(ValueError):
                pack.verify(tree, meta | dict(sources=forged))
            tree.rows[path] = old
            with self.assertRaises(ValueError):
                pack.verify(tree, meta | dict(sources=sources | {path: sources[local.TRACKER]}))
        for change in (dict(pr13_local_actions=1), dict(pr13_media=False)):
            with self.assertRaises(ValueError):
                pack.verify(tree, meta | change)
        del meta['pr13_local_actions']
        with self.assertRaises(ValueError):
            pack.verify(tree, meta)
        for path in local.INPUTS.keys() - {local.MESSAGING_SERVICE}:
            del tree.rows[path]
        with self.assertRaises(ValueError):
            pack.verify(tree, meta)
        for path in local.INPUTS.keys() - {local.MESSAGING_SERVICE}:
            del sources[path]
        pack.verify(tree, meta)
