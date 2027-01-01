"""The two original PR1.3 buses and their unprivileged service owners."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
import feedback
import image
import message_bus as bus


class MessageBus(unittest.TestCase):
    @unittest.skipIf(sys.platform == 'win32', 'requires Unix descriptors')
    def test_overlay_session_publication_checks_complete_root_owned_files(self):
        import toolchain
        src = Path(toolchain.SRC)
        startup = (src/'startup_session.h').read_text()
        start = startup.index('static int up_owned_log(')
        owned = startup[start:startup.index('#elif', start)]
        jobs = (src/'upstart.h').read_text()
        begin = jobs.index('static int up_publication_read(')
        reader = jobs[begin:jobs.index('#include "desktop_jobs.h"', begin)]
        code = r'''
#define _GNU_SOURCE
#define PR13_OVERLAY
#include <assert.h>
#include <fcntl.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
static int wrong_owner, up_bus_authenticated, reported;
static int metadata(int fd, struct stat *st) {
    if (fstat(fd, st)) return -1;
    st->st_uid = wrong_owner;
    return 0;
}
static void say(const char *format, int pid) {
    assert(!strcmp(format, "SESSION published=%d address=1\n") && pid == 34);
    ++reported;
}
#define fstat metadata
extern int up_session_info(int, const char *, const char *, const char *);
''' + owned + reader.replace('"/tmp/', '"') + r'''
static void put(const char *name, const char *data, size_t size) {
    int fd = open(name, O_WRONLY | O_TRUNC | O_CREAT, 0644);
    assert(fd >= 0 && write(fd, data, size) == (ssize_t)size && !close(fd));
}
#define LINE(name, data) put(name, data, sizeof(data)-1)
int main(void) {
    const char *addr = "dbus-info-address", *pid = "dbus-info-pid", *env = "session_bus_address.user";
    LINE(addr, "unix:path=/tmp/bus\n");
    LINE(env, "export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\n");
    assert(!up_published(34));
    LINE(pid, "+34\n");
    assert(!up_published(34));
    LINE(pid, "34\n");
    assert(!up_published(35));
    wrong_owner = 1000;
    assert(!up_published(34));
    wrong_owner = 0;
    for (int i = 0; i < 3; ++i) {
        const char *file = ((const char *[]){pid, addr, env})[i];
        assert(!chmod(file, 0620) && !up_published(34));
        assert(!chmod(file, 0644));
        assert(!link(file, "backup") && !up_published(34));
        assert(!unlink(file) && !symlink("backup", file) && !up_published(34));
        assert(!unlink(file) && !mkfifo(file, 0600) && !up_published(34));
        assert(!unlink(file) && !rename("backup", file));
    }
    LINE(pid, "34\nsecond\n");
    assert(!up_published(34));
    LINE(pid, "34\n");
    LINE(addr, "unix:path=/tmp/bus");
    assert(!up_published(34));
    LINE(addr, "unix:path=/tmp/bus\n");
    LINE(env, "export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\0trailer\n");
    assert(!up_published(34));
    assert(!reported && !up_bus_authenticated);
    LINE(env, "export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\n");
    assert(up_published(34) && reported == 1 && up_bus_authenticated == 34);
    assert(!strcmp(getenv("DBUS_SESSION_BUS_ADDRESS"), "unix:path=/tmp/bus"));
    assert(!strcmp(getenv("DBUS_SESSION_BUS_PID"), "34"));
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'publish'
            archive = toolchain.rust_library(Path(tmp), 'upstart', target=None, overlay=True, setup=True)
            gc = '-Wl,-dead_strip' if sys.platform == 'darwin' else '-Wl,--gc-sections'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-', '-x', 'none', gc,
                            archive, '-o', exe], input=code, text=True, check=True)
            subprocess.run([exe], cwd=tmp, check=True, timeout=5)

    def test_icd_reports_only_the_existing_owner_checks_on_overlay_failure(self):
        source = (Path(bus.__file__).parent/'bus-check.cpp').read_text()
        begin = source.index('    const char *names[]', source.index('static int connectivity('))
        end = source.index('    QDBusMessage query =', begin)
        code = r'''
#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>
#define PR13_UPSTART 1
typedef unsigned uint;
struct QString : std::string {
    using std::string::string;
    bool startsWith(char c) const { return !empty() && front() == c; }
};
typedef QString QLatin1String;
typedef char QLatin1Char;
template<class T> struct QDBusReply {
    T result;
    const char *fault;
    bool isValid() const { return !fault; }
    T value() const { return result; }
    const QDBusReply &error() const { return *this; }
    QString name() const { return fault; }
};
struct Bus {
    int owners = 0, uids = 0, pids = 0, registrations = 0;
    const char *states;
    explicit Bus(const char *cases) : states(cases) {}
    QDBusReply<QString> serviceOwner(const QString &name) {
        const char *expected[] = {"com.nokia.icd", "com.nokia.icd2", "com.nokia.icd2.context",
                                  "org.freedesktop.NetworkManager"};
        assert(owners < 4 && name == expected[owners]);
        switch (states[owners++]) {
        case 'a': return {"", "org.freedesktop.DBus.Error.NameHasNoOwner"};
        case 'e': return {"", "private error"};
        case 'f': return {"malformed", nullptr};
        default: return {":private", nullptr};
        }
    }
    QDBusReply<uint> serviceUid(const QString &) {
        ++uids;
        return {states[owners-1] == 'u' ? 0u : 1000u, nullptr};
    }
    QDBusReply<uint> servicePid(const QString &) {
        ++pids;
        char c = states[owners-1];
        return {c == 'p' ? 1u : c == 'm' ? 25u : 22u, nullptr};
    }
    QDBusReply<bool> isServiceRegistered(const QString &name) {
        assert((name == "com.nokia.wlancond") == (owners == 4));
        char c = states[registrations++];
        return {c == 's', c == '?' ? "private error" : nullptr};
    }
};
static int observe(Bus *bus, Bus *other) {
''' + source[begin:end] + r'''
#endif
    return 0;
}
static void check(const char *names, const char *other, int uids, int pids, int result = 7) {
    Bus system(names), session(other);
    assert(observe(&system, &session) == result);
    assert(system.owners == 4 && system.uids == uids && system.pids == pids);
    assert(system.registrations == 1 && session.registrations == 4 && !session.owners);
}
int main() {
    check("....", "....", 4, 4, 0);
    check("aeuf", "....", 1, 0);
    check(".pm.", ".s.?", 4, 4);
    check("...a", "....", 3, 3);
    check("s...", "....", 4, 4);
    check("?...", "....", 4, 4);
}
'''
        expected = ['ICD owner-check legacy='+row for row in (
            'unregistered api=owner-error context=uid manager=owner-format other=0000 wlancond=absent',
            'owned api=pid context=pid-mismatch manager=owned other=010? wlancond=absent',
            'owned api=owned context=owned manager=unregistered other=0000 wlancond=absent',
            'owned api=owned context=owned manager=owned other=0000 wlancond=present',
            'owned api=owned context=owned manager=owned other=0000 wlancond=error')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory)/'icd'
            for flags in ([], ['-DPR13_OVERLAY=1']):
                subprocess.run(['c++', '-std=c++11', '-Wall', '-Werror', *flags, '-x', 'c++', '-', '-o', binary],
                               input=code, text=True, check=True)
                self.assertEqual(subprocess.check_output([binary], text=True).splitlines(), expected if flags else [])

    def test_hal_owner_failure_stops_at_the_existing_query(self):
        source = (Path(bus.__file__).parent/'bus-check.cpp').read_text()
        begin = source.index('    const char *names[]', source.index('static int hal_services('))
        end = source.index('    QDBusReply<bool> net =', begin)
        # Exercise the actual Qt observer loop without a bus or subscriber data.
        code = r'''
#include <assert.h>
#include <stdio.h>
#include <string>
typedef unsigned uint;
typedef std::string QString;
typedef QString QLatin1String;
template<class T> struct QDBusReply {
    T result;
    bool valid;
    bool isValid() const { return valid; }
    T value() const { return result; }
};
struct Bus {
    int calls, fail;
    bool lost;
    bool step(char kind) {
        assert(calls < 16 && "oupo"[calls % 4] == kind);
        return calls++ == fail;
    }
    QDBusReply<QString> serviceOwner(const QString &name) {
        const char *names[] = {"com.nokia.csd.SIM", "com.nokia.SSC.Modem", "com.nokia.phone.SSC", "com.nokia.mce"};
        assert(calls < 16 && name == names[calls / 4]);
        bool recheck = calls % 4 == 3;
        bool failed = step('o');
        if (failed && (!recheck || lost)) return {"", false};
        return {failed ? ":other" : ":private", true};
    }
    QDBusReply<uint> serviceUid(const QString &owner) {
        assert(owner == ":private");
        return {step('u') ? 1001u : 1000u, true};
    }
    QDBusReply<uint> servicePid(const QString &owner) {
        assert(owner == ":private");
        return {step('p') ? 1u : 2u, true};
    }
};
static int observe(Bus *info) {
''' + source[begin:end] + r'''
    return 0;
}
int main() {
    for (int fail = -1; fail < 16; ++fail) {
        Bus bus = {0, fail, false};
        assert(observe(&bus) == (fail < 0 ? 0 : 35));
        assert(bus.calls == (fail < 0 ? 16 : fail + 1));
        if (fail % 4 == 3) {
            Bus lost = {0, fail, true};
            assert(observe(&lost) == 35 && lost.calls == fail + 1);
        }
    }
}
'''
        expected = [f'HAL owner-check={role} reason={reason}'
                    for role in ('csd-sim', 'ssc-modem', 'phone-ssc', 'mce')
                    for reason in ('owner-unavailable', 'uid', 'pid', 'owner-changed', 'owner-recheck')]
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory)/'hal'
            for flags in ([], ['-DPR13_OVERLAY=1']):
                subprocess.run(['c++', '-std=c++11', '-Wall', '-Werror', *flags, '-x', 'c++', '-', '-o', binary],
                               input=code, text=True, check=True)
                self.assertEqual(subprocess.check_output([binary], text=True).splitlines(), expected if flags else [])

    def test_only_local_show_message_is_added_offline(self):
        configured = dict(extended=True, cell=True, setup='configured')
        before = build.session_bus(True, True, **configured)
        after = build.session_bus(True, True, local_actions=True, **configured)
        old = ET.fromstring(before).find('policy')
        policy = ET.fromstring(after).find('policy')
        names = [rule.get('own') for rule in policy.findall('allow[@own]')]
        self.assertCountEqual(names, [rule.get('own') for rule in old.findall('allow[@own]')] +
                              ['com.nokia.Messaging'])
        self.assertFalse(set(names) & {'org.freedesktop.Telepathy.Client.Messaging', 'com.nokia.Messaging.Context'})
        # Last matching send rule wins. Both UI names can have the same owner.
        rules = [rule for rule in policy if any(k.startswith('send_') for k in rule.attrib)]
        for path, interface, member, kind, expected in (
                ('/', None, 'ping', 'method_call', 'allow'),
                ('/other', None, 'ping', 'method_call', 'deny'),
                ('/', None, 'Ping', 'method_call', 'deny'),
                ('/', None, 'showMessage', 'method_call', 'deny'),
                ('/', None, 'sendMessage', 'method_call', 'deny'),
                ('/', 'com.nokia.MessagingIf', 'showMessage', 'method_call', 'allow'),
                ('/other', 'com.nokia.MessagingIf', 'showMessage', 'method_call', 'deny'),
                ('/', 'com.nokia.MessagingIf', 'sendMessage', 'method_call', 'deny'),
                ('/', 'com.nokia.MessagingIf', 'sendVCardSMS', 'method_call', 'deny'),
                ('/', 'com.nokia.MessagingIf', 'changed', 'signal', 'allow'),
                ('/org/maemo/m', 'com.nokia.MApplicationIf', 'launch', 'method_call', 'allow'),
                ('/', 'org.freedesktop.DBus.Introspectable', 'Introspect', 'method_call', 'allow')):
            message = dict(send_destination='com.nokia.Messaging', send_interface=interface,
                           send_path=path, send_member=member, send_type=kind)
            # In the retail daemon a missing interface matches an interface
            # constraint on deny rules only. applifed omits it for ping.
            matches = [rule.tag for rule in rules if all(
                v in ('*', message.get(k)) or (k == 'send_interface' and interface is None and rule.tag == 'deny')
                for k, v in rule.items())]
            self.assertEqual(matches[-1], expected, message)
        self.assertEqual({r.get('send_destination') for r in rules}, {'*', 'com.nokia.Messaging'})
        daily = configured | dict(settings=True, phone=True)
        self.assertEqual(build.session_bus(True, True, **daily),
                         build.session_bus(True, True, local_actions=True, **daily))
        for change in (dict(setup='fresh'), dict(phone=True), dict(settings=True), dict(extended=False)):
            with self.assertRaises(ValueError):
                build.session_bus(True, True, local_actions=True, **(configured | change))

    def test_messaging_activation_uses_one_service_and_keeps_telepathy_daily(self):
        from core.pr13 import local_actions as local, media_actions as media
        for daily in (False, True):
            tree, sources = image.Tree(), {}
            meta = dict(sources=sources)
            pins = {}
            for path in bus.SMS:
                data = (f'Name={local.MESSAGING}\nInterface=com.nokia.MessagingIf\n'.encode()
                        if path == local.MESSAGING_SERVICE else f'Name={bus.SMS_NAMES[0]}\n'.encode())
                pins[path] = image.sha(data)
                if daily:
                    tree.file(path, data)
                    sources[path] = dict(source='/'+path, sha256=pins[path])
            with patch.dict(bus.SMS, pins):
                bus.verify_messaging(tree, meta, daily=daily)
                if not daily:
                    path = local.MESSAGING_SERVICE
                    tree.file(path, f'Name={local.MESSAGING}\nInterface=com.nokia.MessagingIf\n'.encode())
                    sources[path] = dict(source='/'+path, sha256=pins[path])
                    with self.assertRaises(ValueError):
                        bus.verify_messaging(tree, meta, daily=False)
                meta['pr13_local_actions'] = True
                service = local.SERVICES[local.CONTACTS][1]
                tree.file(service, f'Name={local.CONTACTS}\nInterface={local.CONTACTS}Interface\n'.encode())
                for name in local.APP_NAMES.values():
                    tree.file(media.BUS+name+'.service', f'Name={name}\n'.encode())
                bus.verify_messaging(tree, meta, daily=daily)
                with self.assertRaises(ValueError):
                    bus.verify_messaging(tree, meta, daily=not daily)
                other = media.BUS+'unexpected.service'
                for entry in ('Name = '+local.CONTACTS, 'Name='+local.MESSAGING, 'Name=com.nokia.messaging-ui',
                              'Interface = com.nokia.MessagingIf', 'Name='+bus.SMS_NAMES[0],
                              'Name=com.nokia.Messaging.Context'):
                    tree.file(other, entry.encode())
                    with self.assertRaisesRegex(ValueError, 'ambiguous session activation'):
                        bus.verify_messaging(tree, meta, daily=daily)
                    del tree.rows[other]
                del sources[local.MESSAGING_SERVICE]
                with self.assertRaises(ValueError):
                    bus.verify_messaging(tree, meta, daily=daily)

    def test_retail_system_transport_and_policy(self):
        original = b'''<busconfig>
          <type>system</type><user>messagebus</user><servicehelper>/example/helper</servicehelper>
          <pidfile>/var/run/dbus/pid</pidfile><standard_system_servicedirs/>
          <auth>EXTERNAL</auth><listen>unix:path=/var/run/dbus/system_bus_socket</listen>
          <policy context="default"><allow user="*"/><deny own="*"/><deny send_type="method_call"/>
          <allow send_destination="org.freedesktop.DBus"/></policy>
          <includedir>system.d</includedir><include>system-local.conf</include>
        </busconfig>'''
        with patch.dict(bus.PIN, {bus.ORIGINAL: ('/reference', image.sha(original))}):
            system = ET.fromstring(bus.system_bus(original))
            enabled = ET.fromstring(bus.system_bus(original, haptics=True)).find('policy')
            tones = 'com.Nokia.Telephony.Tones'
            with self.assertRaises(ValueError):
                bus.system_bus(original, sound=True)
            for haptics in (False, True):
                policy = ET.fromstring(bus.system_bus(original, cell=True, hal=True, sound=True,
                                                      haptics=haptics)).find('policy')
                self.assertEqual(len(policy.findall(f'allow[@own="{tones}"]')), 1)
                calls = [rule.attrib for rule in policy.findall(f'allow[@send_destination="{tones}"]')]
                self.assertEqual(calls, [dict(send_destination=tones, send_path='/com/Nokia/Telephony/Tones',
                                              send_type='method_call', send_member=member)
                                         for member in ('StartEventTone', 'StopTone')] if haptics else [])
            cellular = ET.fromstring(bus.system_bus(original, probe='cellular')).find('policy')
            mobile = ET.fromstring(bus.system_bus(original, mobile=True)).find('policy')
            phone = ET.fromstring(bus.system_bus(original, phone=True)).find('policy')
            daily = ET.fromstring(bus.system_bus(original, mobile=True, phone=True)).find('policy')
            unified = dict(mobile=True, phone=True, networks=True, bluetooth=True, setup='configured')
            for change in (dict(bluetooth=False), dict(setup='fresh'), dict(phone=False)):
                with self.assertRaises(ValueError):
                    bus.system_bus(original, cell=True, hal=True, **(unified | change))
            for hw in (dict(station=True, settings=True, wcn_driver=True), dict(mobile=True, phone=True), unified):
                policy = ET.fromstring(bus.system_bus(original, cell=True, hal=True, **hw)).find('policy')
                owners = [p.get('own') for p in policy.findall('allow')]
                for owner in ('com.nokia.csd.SIM', 'com.nokia.csd.CSNet', 'com.nokia.icd2', 'com.nokia.wlancond'):
                    self.assertEqual(owners.count(owner), 1)
                self.assertEqual('com.nokia.csd.GPRS' in owners, 'mobile' in hw)
                self.assertEqual(owners.count('org.bluez'), int(hw is unified))
                if hw is unified:
                    self.assertEqual(owners.count('com.nokia.icd_ui'), 1)
                self.assertFalse(policy.findall('allow[@send_member="DefaultAdapter"]'))
                self.assertFalse(policy.findall('allow[@send_member="RequestRadio"]'))
                # D-Bus uses the last applicable rule. Only the paired
                # MCE method may override the general radio restriction.
                routes = policy.findall('*[@send_member="req_radio_states_change"]')
                self.assertEqual([r.tag for r in routes], ['deny', 'allow'])
                self.assertEqual(routes[-1].get('send_destination'), 'com.nokia.mce')
                self.assertEqual(routes[-1].get('send_path'), '/com/nokia/mce/request')
                self.assertEqual(routes[-1].get('send_interface'), 'com.nokia.mce.request')
                with self.assertRaises(ValueError):
                    bus.system_bus(original, cell=True, hal=False, **hw)
            with self.assertRaisesRegex(ValueError, 'daily network group'):
                bus.system_bus(original, cell=True, hal=True, radio_settings=True, **unified)
            settings = ET.fromstring(bus.system_bus(original, cell=True, hal=True, managed=True,
                                                    radio_settings=True, **unified)).find('policy')
            lookup = settings.findall('allow[@send_member="DefaultAdapter"]')
            self.assertEqual([dict(r.attrib) for r in lookup], [
                dict(send_type='method_call', send_destination='org.bluez', send_path='/',
                     send_interface='org.bluez.Manager', send_member='DefaultAdapter')])
            self.assertFalse(settings.findall('allow[@send_interface="org.bluez.Adapter"][@send_member="SetProperty"]'))
            modem = settings.findall('allow[@send_destination="com.nokia.SSC.Modem"]')
            self.assertEqual([dict(r.attrib) for r in modem if r.get('send_member') != 'GetProperties'], [
                dict(send_type='method_call', send_destination='com.nokia.SSC.Modem',
                     send_path='/com/nokia/ssc/modem', send_interface='com.nokia.SSC.Modem',
                     send_member='RequestRadio')])
            for policy in (phone, mobile, cellular):
                self.assertNotIn(b'com.nokia.csd.SMS', ET.tostring(policy))
                self.assertNotIn(b'com.nokia.SMS.Ring', ET.tostring(policy))
            for service, path, iface, members in (
                    ('com.nokia.csd.SMS', '/com/nokia/csd/sms', 'com.nokia.csd.SMS',
                     {'RefreshIncoming', 'Send', 'Remove'}),
                    ('com.nokia.SMS.Ring', '/com/nokia/sms/ring', 'com.nokia.ShortMessageHandler',
                     {'OutgoingStatus', 'IncomingTpdu'})):
                self.assertIsNotNone(daily.find(f'allow[@own="{service}"]'))
                routes = daily.findall(f'allow[@send_destination="{service}"]')
                self.assertEqual({(item.get('send_path'), item.get('send_interface'), item.get('send_member'))
                                  for item in routes}, {(path, iface, member) for member in members})
            for name in bus.SMS_NAMES:
                for settings, handset in ((False, False), (False, True), (True, False), (True, True)):
                    config = build.session_bus(True, True, extended=True, phone=handset, settings=settings)
                    self.assertEqual(f'own="{name}"'.encode() in config, settings and handset)
            names = {rule.get('own') for rule in mobile.findall('allow')}
            self.assertTrue({'com.nokia.icd', 'com.nokia.icd2', 'com.nokia.csd.GPRS'} <= names)
            self.assertFalse({'com.nokia.wlancond', 'com.nokia.eap'} & names)
            radio = mobile.find('allow[@send_member="req_radio_states_change"]')
            self.assertEqual(radio.get('send_destination'), 'com.nokia.mce')
            self.assertEqual(radio.get('send_path'), '/com/nokia/mce/request')
            self.assertIsNone(cellular.find('allow[@send_member="GetIMSI"]'))
            self.assertRaises(ValueError, bus.system_bus, original, mobile=True, probe='cellular')
            self.assertRaises(ValueError, bus.system_bus, original, mobile=True, wcn_driver=True)
            for probe in (None, 'connectivity', 'wlancond', 'lock', 'phone'):
                ordinary = ET.fromstring(bus.system_bus(original, probe=probe)).find('policy')
                self.assertFalse([a for a in ordinary.findall('allow')
                                  if any('com.nokia.csd.' in value for value in a.attrib.values())])
                self.assertIsNotNone(ordinary.find('deny[@send_destination="com.nokia.csd.CSNet"]'))
            csnet = [rule for rule in cellular if rule.get('send_destination') == 'com.nokia.csd.CSNet']
            self.assertEqual([(rule.tag, rule.get('send_member')) for rule in csnet],
                             [('deny', None), ('allow', 'Get'), ('allow', 'GetAll')])
            self.assertIsNotNone(cellular.find('deny[@send_member="req_radio_states_change"]'))
            self.assertRaises(ValueError, bus.system_bus, original+b' ')
        self.assertEqual({a.get('own') for a in enabled.findall('allow[@own]')},
                         set(bus.SYSTEM_NAMES) | feedback.ROUTES.keys())
        callback = enabled.find(f'allow[@send_interface="{feedback.SERVICE}"]')
        self.assertEqual(callback.get('send_member'), 'Status')
        self.assertEqual(callback.get('send_path'), '/com/nokia/NonGraphicFeedback1')
        self.assertNotIn(feedback.SERVICE.encode(), ET.tostring(system))
        session = ET.fromstring(build.session_bus(True, True, extended=True))
        for root, kind, address, directory in (
                (system, 'system', '/var/run/dbus/system_bus_socket', 'system-services'),
                (session, 'session', '/tmp/bus', 'services')):
            self.assertEqual([n.text for n in root.findall('type')], [kind])
            self.assertEqual([n.text for n in root.findall('auth')], ['EXTERNAL'])
            self.assertEqual([n.text for n in root.findall('listen')], ['unix:path='+address])
            self.assertEqual([n.text for n in root.findall('servicedir')], ['/usr/share/dbus-1/'+directory])
            self.assertFalse({n.tag for n in root} & {'servicehelper', 'user', 'pidfile', 'include',
                                                     'includedir', 'standard_system_servicedirs'})
            policy = root.find('policy')
            self.assertEqual([n.get('user') for n in policy.findall('allow[@user]')],
                             ['user', 'pulse'] if kind == 'system' else ['user'])
            owned = [n.get('own') for n in policy.findall('allow[@own]')]
            self.assertNotIn('*', owned)
            self.assertEqual(len(owned), len(set(owned)))
            self.assertLessEqual(bus.ROUTES[kind].keys() - {bus.PULSE}, set(owned))
            self.assertNotIn(bus.PULSE, owned)
            if kind == 'system':
                self.assertEqual(set(owned), set(bus.SYSTEM_NAMES))
                pulse = system.find('policy[@user="pulse"]')
                self.assertIsNotNone(pulse.find('deny[@own="*"]'))
                self.assertEqual([n.get('own') for n in pulse.findall('allow[@own]')], ['org.pulseaudio.Server'])
                self.assertIsNotNone(pulse.find('deny[@send_type="method_call"]'))
                self.assertEqual([n.get('send_destination') for n in pulse.findall('allow[@send_destination]')],
                                 ['org.freedesktop.DBus'])
                self.assertIsNotNone(policy.find('deny[@own="*"]'))
                self.assertIsNotNone(policy.find('deny[@send_type="method_call"]'))
                self.assertIsNone(policy.find('allow[@send_destination="*"]'))
                self.assertIsNotNone(policy.find('deny[@send_member="req_shutdown"]'))
                self.assertIsNotNone(policy.find('deny[@send_destination="com.nokia.csd.CSNet"]'))
            else:
                self.assertFalse(set(bus.SYSTEM_NAMES) & set(owned))
                self.assertIn('com.nokia.calc', owned)
        self.assertIn(b'own="org.gnome.GConf"', build.session_bus(True))
        for name in bus.xsession.ROUTES:
            self.assertNotIn(name.encode(), build.session_bus(True))
            self.assertNotIn(name.encode(), build.session_bus(True, True))
            self.assertNotIn(name.encode(), ET.tostring(system))

    def owner_rows(self):
        roles = set(bus.PROCESSES).union(*(v.values() for v in bus.ROUTES.values()))
        pids = {role: pid for pid, role in enumerate(sorted(roles), 120)}
        lines = ['[OK] PR1.3 '+label+' rc=0' for label in
                 ('system bus', 'qdbus ListNames', 'services', 'service mapper', 'bus owners')]
        lines.append('BUSES distinct=1')
        for role, (path, module) in bus.PROCESSES.items():
            gui = role in ('FileMiner', 'ContactsDaemon', 'History', 'Clipboard', 'FeedEngine')
            lines.append(f'PROCESS {role} /{path} pid={pids[role]} QtGui={int(gui)} '
                         f'{module}=1 emulation=0')
        for label, (role, module) in bus.xsession.MODULES.items():
            path = (bus.PROCESSES | bus.sysuid.CLIENTS)[role][0]
            lines.append(f'PROCESS {label} /{path} pid={pids[role]} QtGui={int(role != "Policy")} '
                         f'{module}=1 emulation=0')
            lines.append(f'OWNER {label} pid={pids[role]} uid=1000 gid=1000')
        for role, pid in pids.items():
            uid = 1002 if role == 'SoundServer' else 1000
            lines.append(f'OWNER {role} pid={pid} uid={uid} gid={uid}')
        for side, routes in bus.ROUTES.items():
            for name, role in routes.items():
                lines.append(f'BUS {side} {name} pid={pids[role]} other=0')
        return lines, pids

    def test_owner_proof_uses_distinct_daemons_and_matches_loaded_modules(self):
        lines, pids = self.owner_rows()
        text = '\n'.join(lines)+'\n'
        self.assertEqual(bus.check_runtime(text), {'system': 11, 'session': 14})
        extra = (f'OWNER Notification pid=700 uid=1000 gid=1000\n'
                 f'BUS system {feedback.SERVICE} pid={pids["Policy"]} other=0\n'
                 f'BUS system {feedback.BACKEND} pid=700 other=0\n')
        self.assertEqual(bus.check_runtime(text+extra, haptics=True), {'system': 13, 'session': 14})
        self.assertRaises(ValueError, bus.check_runtime, text+extra)
        for wrong in ('', extra.replace('BUS system', 'BUS session'),
                      extra.replace(f'pid={pids["Policy"]}', 'pid=700'), extra.replace('other=0', 'other=1')):
            self.assertRaises(ValueError, bus.check_runtime, text+wrong, haptics=True)
        for bad in (text.replace('distinct=1', 'distinct=0'), text.replace('other=0', 'other=1', 1),
                    text.replace('BUS system com.nokia.mce', 'BUS session com.nokia.mce'),
                    text.replace('BUS system com.nokia.SensorService', 'BUS session com.nokia.SensorService'),
                    text.replace('BUS session org.freedesktop.ohm_session_agent', 'BUS system org.freedesktop.ohm_session_agent'),
                    text.replace(f'Playback.Manager pid={pids["Policy"]}', f'Playback.Manager pid={pids["SessionAgent"]}'),
                    text.replace('Telepathy.Client.CommHistory pid=', 'Telepathy.Client.CommHistory pid=9'),
                    text.replace('OWNER ContactsOwner pid=', 'OWNER ContactsOwner pid=9'),
                    text.replace('libohm_media.so=1', 'libohm_media.so=0'),
                    text.replace('libbirthdayplugin.so=1', 'libbirthdayplugin.so=0'),
                    text.replace('libtelepathy-qt4.so.1=1', 'libtelepathy-qt4.so.1=0'),
                    text.replace('BUS session com.nokia.FeedEngine', 'BUS system com.nokia.FeedEngine'),
                    text.replace('libFeedsCore.so.1=1', 'libFeedsCore.so.1=0'),
                    text.replace('/usr/bin/clipboard', '/usr/bin/other'),
                    text.replace('BatteryAddon pid=', 'BatteryAddon pid=9', 1),
                    text.replace('uid=1002', 'uid=1000'),
                    text.replace('org.pulseaudio.Server pid=', 'org.pulseaudio.Server pid=9'),
                    text+'EXIT hald-addon-bme=1\n', text+'EXIT battery-hal=0\n',
                    text.replace('SensorService pid=', 'SensorService pid=9', 1), text+'EXIT sensord=0\n',
                    text.replace('bin/dbus-daemon', 'bin/other', 1),
                    text.replace('uid=1000', 'uid=0', 1),
                    text.replace('libtracker-miner-0.10.so=1', 'libtracker-miner-0.10.so=0'),
                    text.replace('Miner.Files pid=', 'Miner.Files pid=9'),
                    text.replace(f"pid={pids['SystemBus']}", f"pid={pids['SessionBus']}"),
                    text+'EXIT SessionBus=0\n', text+'EXIT tracker-miner-fs=1\n',
                    text+lines[-1]+'\n', text+'[FAIL] PR1.3 bus owners rc=4\n',
                    text.replace(lines[-1], '')):
            with self.assertRaises(ValueError):
                bus.check_runtime(bad)

    def overlay_buses(self, original, pids):
        root = '/run/pr13/merged'
        system, session = pids['SystemBus'], pids['SessionBus']
        text = original.replace(' /bin/dbus-daemon ', f' {root}/usr/bin/dbus-daemon ')
        text = text.replace('GConf /usr/', 'GConf '+root+'/usr/').replace(
            f'OWNER SystemBus pid={system} uid=1000 gid=1000',
            f'OWNER SystemBus pid={system} uid=30007 gid=30015')
        sockets = (f'BUS_SOCKET SystemBus /var/run/dbus/system_bus_socket mode=140777 uid=0 gid=0 '
                   f'peer={system} peer_uid=0 peer_gid=0\n'
                   f'BUS_SOCKET SessionBus /tmp/bus mode=140777 uid=1000 gid=1000 '
                   f'peer={session} peer_uid=1000 peer_gid=1000\n')
        return text, sockets

    def test_overlay_requires_original_buses_and_their_own_listener(self):
        lines, pids = self.owner_rows()
        original = '\n'.join(lines)+'\n'
        root = '/run/pr13/merged'
        system, session = pids['SystemBus'], pids['SessionBus']
        text, sockets = self.overlay_buses(original, pids)
        self.assertEqual(bus.check_runtime(text+sockets, overlay=True), {'system': 11, 'session': 14})
        for bad in (original, original+sockets, text, text+sockets+sockets):
            self.assertRaises(ValueError, bus.check_runtime, bad, overlay=True)
        self.assertRaises(ValueError, bus.check_runtime, original+sockets)
        self.assertRaises(ValueError, bus.check_runtime, text+sockets)
        for before, after in (
                ('SystemBus '+root, 'SystemBus '), ('SessionBus '+root, 'SessionBus '),
                ('GConf '+root, 'GConf '), (root, '/run/pr13/merged2'),
                (root+'/usr/bin/dbus-daemon', root+'/bin/dbus-daemon'),
                ('uid=30007 gid=30015', 'uid=1000 gid=1000'), ('uid=30007', 'uid=0'),
                ('gid=30015', 'gid=30007'), (f'OWNER SessionBus pid={session} uid=1000', 'OWNER SessionBus uid=0'),
                ('mode=140777', 'mode=100777'), ('mode=140777', 'mode=140755'),
                ('mode=140777 uid=0', 'mode=140777 uid=1000'),
                ('mode=140777 uid=1000 gid=1000', 'mode=140777 uid=1000 gid=0'),
                ('peer_uid=0', 'peer_uid=30007'), ('peer_gid=1000', 'peer_gid=30015'),
                (f'peer={system}', f'peer={session}'), ('/tmp/bus ', '/tmp/bus-old '),
                ('BUS_SOCKET SessionBus ', 'BUS_SOCKET SystemBus ')):
            with self.subTest(before=before, after=after):
                self.assertIn(before, text+sockets)
                self.assertRaises(ValueError, bus.check_runtime, (text+sockets).replace(before, after, 1), overlay=True)

    def activated(self, *, desktop=False, mapper=False, fresh=False, overlay=False):
        original, pids = self.owner_rows()
        active = ['TrackerStore']
        if mapper or desktop:
            active.insert(0, 'Mapper')
        excluded = ('[OK] PR1.3 service mapper', 'BUS session com.nokia.MServiceFw ',
                    'BUS session org.freedesktop.Tracker1 ')
        if fresh:
            excluded += ('OWNER FeedEngine ', 'PROCESS FeedEngine ', 'BUS session com.nokia.FeedEngine ')
        if 'Mapper' not in active:
            excluded += ('OWNER Mapper ', 'PROCESS Mapper ')
        lines = [line for line in original if not line.startswith(excluded)]

        def activation(phase):
            rows = []
            for name in bus.session_services.SERVICES:
                role = bus.ROUTES['session'][name]
                live = phase != 'cold' and (role == 'TrackerStore' or mapper or (desktop and phase == 'final'))
                rows.append(f'SESSION_ACTIVATION {phase} {name} pid={pids[role] if live else 0} available=1 other=0')
            return rows

        index = lines.index('[OK] PR1.3 bus owners rc=0')
        lines[index:index] = ['[OK] Activation cold rc=0', *activation('cold'), 'PANEL_INPUT setup=1',
                              'UP end=session']
        lines.extend(activation('ready'))
        if desktop:
            lines.extend(('[OK] PR1.3 pictures rc=0', '[OK] PR1.3 photo metadata rc=0'))
        lines.append('[OK] Activation final rc=0')
        if desktop:
            lines.extend(f'SESSION_RESOLVE com.nokia.maemo.meegotouch.{name} pid={pids["Mapper"]}'
                         for name in ('Contacts', 'ContentSearch'))
        lines.extend(activation('final'))
        lines.append('TRACKER_STOP waiting=1')
        for role in active:
            if overlay:
                for prefix in ('PROCESS ', 'OWNER '):
                    lines.append(lines.pop(next(i for i, line in enumerate(lines)
                                                if line.startswith(prefix+role+' '))))
            lines.append(f'SESSION_STARTER {role} pid={pids[role]} session=1 pinned=1')
        lines.extend(('UP init=final outer=20 inner=1 parent=1', 'UP end=stopped', 'SESSION cleared=1'))
        lines.extend(f'SESSION_EXIT {role} exited=1' for role in active)
        lines.extend(('TRACKER_STOP result=0' if overlay else 'TRACKER_STOP result=1', 'VIEWER_EXIT=finished'))
        text = '\n'.join(lines)+'\n'
        if overlay:
            text, sockets = self.overlay_buses(text, pids)
            return sockets+text
        return text

    def test_activation_distinguishes_idle_ready_and_desktop_lookups(self):
        for options in ({}, dict(fresh=True), dict(mapper=True), dict(desktop=True),
                        dict(mapper=True, desktop=True)):
            with self.subTest(options=options):
                text = self.activated(**options)
                desktop, fresh = options.get('desktop', False), options.get('fresh', False)
                result = bus.check_runtime(text, fresh=fresh, activation=True, desktop_replay=desktop)
                active = desktop or options.get('mapper', False)
                self.assertEqual(result['session'], 13 + active - fresh)
                self.assertEqual(result['activation']['resolved'], desktop)
                self.assertEqual(result['activation']['tracker_stop'], 'ok')
                self.assertEqual(result['activation']['Mapper']['state'], 'active' if active else 'idle')
                self.assertTrue(result['activation']['TrackerStore']['exited'])
                self.assertRaises(ValueError, bus.check_runtime, text, fresh=fresh)
                self.assertRaises(ValueError, bus.check_runtime, text, fresh=fresh, activation=True,
                                  desktop_replay=not desktop)

    def test_overlay_activation_needs_desktop_photo_queries_after_readiness(self):
        text = self.activated(mapper=True, desktop=True, overlay=True)
        kwargs = dict(overlay=True, activation=True, desktop_replay=True)
        self.assertTrue(bus.check_runtime(text, **kwargs)['activation']['resolved'])
        photos = '[OK] PR1.3 pictures rc=0\n[OK] PR1.3 photo metadata rc=0\n'
        for replacement in ('UI_TEST failed=foreground\n', photos*2, photos.replace('rc=0', 'rc=1')):
            with self.subTest(replacement=replacement), self.assertRaisesRegex(ValueError, 'Desktop photo queries'):
                bus.check_runtime(text.replace(photos, replacement), **kwargs)
        for checkpoint in ('PANEL_INPUT setup=1', 'TRACKER_STOP waiting=1'):
            bad = text.replace(photos, '').replace(checkpoint, photos+checkpoint)
            with self.subTest(checkpoint=checkpoint), self.assertRaisesRegex(ValueError, 'activation order'):
                bus.check_runtime(bad, **kwargs)

    def test_overlay_activation_proves_exit_without_tracker_control_status(self):
        text = self.activated(mapper=True, overlay=True)
        kwargs = dict(overlay=True, activation=True)
        result = bus.check_runtime(text, **kwargs)
        info = result['activation']
        self.assertEqual(info['tracker_stop'], 'unverified')
        self.assertEqual(result['session'], 14)
        for role in ('Mapper', 'TrackerStore'):
            self.assertTrue(info[role]['ready'] and info[role]['exited'])
        tracker = info['TrackerStore']['pid']
        pin = f'SESSION_STARTER TrackerStore pid={tracker} session=1 pinned=1'
        end = 'SESSION_EXIT TrackerStore exited=1'
        for old, new in (
                ('cold org.freedesktop.Tracker1 pid=0', 'cold org.freedesktop.Tracker1 pid=3'),
                ('ready org.freedesktop.Tracker1 pid=', 'ready org.freedesktop.Tracker1 pid=9'),
                ('final com.nokia.MServiceFw pid=', 'final com.nokia.MServiceFw pid=8'),
                ('available=1 other=0', 'available=1 other=1'), ('available=1', 'available=0'),
                ('OWNER TrackerStore pid=', 'OWNER TrackerStore pid=8'),
                ('libtracker-data.so=1', 'libtracker-data.so=0'),
                (pin, ''), (pin, pin+'\n'+pin), (pin, pin.replace('pinned=1', 'pinned=0')),
                (pin, pin.replace('session=1', 'session=0')), (pin, pin.replace('pid=', 'pid=8')),
                ('TRACKER_STOP waiting=1', 'TRACKER_STOP waiting=0'),
                ('TRACKER_STOP result=0', 'TRACKER_STOP result=1'),
                ('TRACKER_STOP result=0', 'TRACKER_STOP result=0\nTRACKER_STOP result=0'),
                ('TRACKER_STOP result=0', ''), ('UP end=stopped', 'UP shutdown=failed'),
                ('SESSION cleared=1', 'SESSION cleared=0'),
                ('SESSION cleared=1', 'SESSION cleared=1\nSESSION cleared=0'),
                ('SESSION cleared=1', 'UP shutdown=failed\nSESSION cleared=1'),
                ('SESSION_EXIT Mapper exited=1', 'SESSION_EXIT Mapper exited=0'),
                (end, ''), (end, end+'\n'+end), (end, 'SESSION_EXIT TrackerStore exited=0')):
            with self.subTest(old=old, new=new):
                self.assertIn(old, text)
                self.assertRaises(ValueError, bus.check_runtime, text.replace(old, new, 1), **kwargs)
        for line, before in ((pin, 'PROCESS TrackerStore '), (end, 'SESSION cleared=1'),
                             ('SESSION cleared=1', 'UP end=stopped'), ('TRACKER_STOP result=0', end)):
            with self.subTest(line=line, before=before):
                bad = text.replace(line+'\n', '').replace(before, line+'\n'+before)
                self.assertRaises(ValueError, bus.check_runtime, bad, **kwargs)

    def test_activation_rejects_early_launch_wrong_owner_and_incomplete_stop(self):
        text = self.activated(desktop=True)
        for old, new in (
                ('cold com.nokia.MServiceFw pid=0', 'cold com.nokia.MServiceFw pid=4'),
                ('ready org.freedesktop.Tracker1 pid=', 'ready org.freedesktop.Tracker1 pid=8'),
                ('final com.nokia.MServiceFw pid=', 'final com.nokia.MServiceFw pid=9'),
                ('available=1', 'available=0'), ('available=1 other=0', 'available=1 other=1'),
                ('OWNER TrackerStore pid=', 'OWNER TrackerStore pid=4'), ('libtracker-data.so=1', 'libtracker-data.so=0'),
                ('SESSION_STARTER Mapper pid=', 'SESSION_STARTER Mapper pid=9'),
                ('session=1 pinned=1', 'session=0 pinned=1'), ('pinned=1', 'pinned=0'),
                ('meegotouch.ContentSearch pid=', 'meegotouch.ContentSearch pid=4'),
                ('meegotouch.ContentSearch pid=', 'meegotouch.Contacts pid='),
                ('TRACKER_STOP waiting=1', 'TRACKER_STOP waiting=0'),
                ('TRACKER_STOP result=1', 'TRACKER_STOP result=0'),
                ('TRACKER_STOP result=1', 'TRACKER_STOP result=1\nTRACKER_STOP result=1'),
                ('SESSION_EXIT Mapper exited=1', 'SESSION_EXIT Mapper exited=0'),
                ('SESSION_EXIT TrackerStore exited=1', ''), ('SESSION cleared=1', 'SESSION cleared=0'),
                ('UP end=stopped', ''), ('VIEWER_EXIT=finished', '[OK] PR1.3 service mapper rc=0\nVIEWER_EXIT=finished')):
            with self.subTest(old=old, new=new):
                self.assertIn(old, text)
                self.assertRaises(ValueError, bus.check_runtime, text.replace(old, new, 1),
                                  activation=True, desktop_replay=True)
        self.assertRaises(ValueError, bus.check_runtime, self.activated()+'OWNER Mapper pid=10 uid=1000 gid=1000\n',
                          activation=True)

    def test_session_activation_declares_one_unmodified_exec_per_name(self):
        from dataclasses import replace
        from tools.host.newc import Tree
        original = bus.session_services
        tree = Tree()
        pins = {}
        programs = []
        for name, (service, program) in original.SERVICES.items():
            data = f'[D-BUS Service]\nName={name}\nExec=/{program}\n'.encode()
            self.assertEqual(image.sha(data), original.INPUTS[service])
            tree.file(service, data)
            tree.file(program, b'program', 0o755)
            programs.append('/'+program)
            pins[program] = image.sha(b'program')
        tree.file('init', ('\0'.join(programs)+'\0').encode(), 0o755)
        with patch.dict(original.INPUTS, pins):
            meta = dict(sources={n: dict(source='/'+n, sha256=pin) for n, pin in original.INPUTS.items()})
            bus.verify_session_services(tree, meta)
            init = tree.rows['init']
            for program in programs:
                tree.rows['init'] = replace(init, data=init.data.replace(program.encode(), b''))
                with self.assertRaisesRegex(ValueError, 'missing session process observer'):
                    bus.verify_session_services(tree, meta)
            tree.rows['init'] = replace(init, data=init.data+b'/tmp/store.log')
            with self.assertRaisesRegex(ValueError, 'manual session launcher'):
                bus.verify_session_services(tree, meta)
            tree.rows['init'] = init
            tree.file('usr/share/dbus-1/services/duplicate.service', b'Name = com.nokia.MServiceFw\nExec=/tmp/bad')
            with self.assertRaisesRegex(ValueError, 'ambiguous session activation'):
                bus.verify_session_services(tree, meta)
