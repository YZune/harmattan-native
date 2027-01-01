"""Read Harmattan job declarations and script references without executing shell."""
import re

from tools.host.checks import require

PREFIX = 'etc/init/'
LAUNCHER = PREFIX+'xsession/load-launcher.sh'
FIFO = PREFIX+'xsession/fifo-to-initctl.sh'
RC = 'etc/init.d/rcS'
STARTUP_SIGNALS = {
    'session_started': 'xsession/dbus',
    'runlevel_switch_done': 'xsession',
    'desktop_visible': 'xsession/ui-startup/start-desktop',
    'base_boot_done': 'xsession/base-boot-done',
    'init_done': 'xsession/init-done',
}
TRACKER_STOP = 'xsession/tracker-stop'
TRACKER_CONTROL = 'usr/bin/tracker-control'
TRACKER_STOP_INPUTS = {
    PREFIX+TRACKER_STOP+'.conf': '8a18761f8330b81fe1516af483f9bf7cba13b79da904a9646518e3d28a529cb9',
    TRACKER_CONTROL: '49c4683efca526853b840b3e894592a2c5e6db3c4d7e8c17d3b05df2aea02e7e',
}


EXECUTABLES = {
    'sbin/init': ('sbin/init', 'ba1d79c403103d84c379b232e51ca9d0b9de3346b88e5e4b657919eead987d7c'),
    'sbin/initctl': ('sbin/initctl', '1fa047621dadce499670ec2d51a8bad5ba8f0911347b88201b4762ea15d2b597'),
    'lib/libnih.so.1': ('lib/libnih.so.1.0.0', '363cce477af5e068c7007cac5264ab561dfadbf9d9440bd353c3d1e65b2f7fed'),
    'lib/libnih-dbus.so.1': ('lib/libnih-dbus.so.1.0.0', '2aaf4456846a080637287b7456ffbfd8f7bef8c5fe2604d3c1aabd1fc70509c5'),
    LAUNCHER: (LAUNCHER, '71834005edc769dced59848e74498edcf821cccbbe8a03efc0b904a4fef844d9'),
}
INPUTS = {
    'etc/init/xsession.conf': '4fa1dbfb31f30b9c441105b08586c1e9e238d31b4b8536b6873ee0e1c4765027',
    'etc/init.conf': '1b74657ce77cee67c38cb9e4de0523fe480b3a20bc874e1bec4065341b11e9e3',
    'etc/init/gconfd.conf': '0b6f7386d3c56b19c6222554c759936d0e709322d21d8a81be40a8ba09e526ae',
    'etc/init/group-dbus.conf': '5cd0de1055dd11238a3020ff774bb5a7bed36055e4b332433658d0cd8dce4ca5',
}
SYSTEM_INPUTS = {
    'etc/init/dbus.conf': '1b0702e43dd50bf7e2f70e1d65fd91f4ac9f0850dce428a0e2d9f4e7329b1658',
    'etc/init/dsme.conf': '147980f5138b6730d36d9aad4fd4e75bd8f1ac4b285d4543f48b3bad108a6554',
    'etc/init/group-dsme.conf': 'e9e9950912f88d54a4c41e4274effb319c4fd142e6aa0c30b714c713745a078b',
    'etc/init/group-mce.conf': 'cb2160de3165c4e0fc7de6a175ccabd8cd09ae408d0a117e2529b1ddd19875eb',
    'etc/init/mce.conf': '38874b0b02ba5916da60fcc487335ddf5e253855f4c2a97cec10f2ca900e7170',
    'etc/init/sensord.conf': '40b6f29c496b1ee67b82b658b888c137c0f5f5d36f9699b3af730a9320b4cc95',
    'etc/init/xsession/dbus.conf': '0a0e860e312bea78477764f10308708ae322680ee13ff8b514b3eba49c28b373',
    'etc/init/xsession/group-desktop.conf': '092122c75268adcf9f3f7467800bedbfd0116c2d267edd8632cba617bae5da7f',
}
DESKTOP_INPUTS = {
    'etc/init/group-x.conf': '346615b54699e9d25c4942f7e58dd0eb5ef8a40a040f03c2297f6d40e238a79e',
    'etc/init/tracker-init.conf': '550cb855635daa1c5458f8d553c647b3302fa96e6fab31e5e25ceb0141a71ca3',
    'etc/init/xomap.conf': 'cfee0d1600ea45b69f73d3973d707fecd205d3597ec634360421f19e7e0ebec8',
    'etc/init/xsession/mcompositor.conf': '11251b5a22ece47c09f9e645ebee27e5cda6814290518aa5067cdc8bd3cb4be9',
    'etc/init/xsession/meego-im-uiserver.conf': 'adbe572b2b5447108f06374808603e244eb1c005a5257f813c3063d8b81439ac',
    'etc/init/xsession/mthome.conf': '6dba8ab224438f679e9d982fb91c1fc9f7a4e67ca2c558ff8b95abefda2f7246',
}

SHELL_INPUTS = {
    'usr/bin/applauncherd': '76c56b1ae343b8f80b8d51962c4beab29be8f7fd40cb9b8b9b2769557f51e4d5',
    'etc/init/xsession/mthemedaemon.conf': '82542e34511490171bbc729124fc5b39604b7df16a06b8226eebf42aacfb3eaf',
    'etc/init/xsession/applauncherd.conf': '0640b8eead8fb8a5cc72148cc5d51bd66056df034e13d2394e8c19b3f4baca10',
    'etc/init/xsession/sysuid.conf': '02570f2d833075608e785020be7496eb2391e19237c301fc259672229bc0f622',
    'etc/init/xsession/mprogressindicator.conf': 'ddd3d82d5bda3847c206b37561d5502a88d6e7afe8367188acb1eab6461ca3cd',
    'etc/init/xsession/mpi-animation.conf': '7bd0794bc267bbed8fbc6ab39550b6ad294a4a3689b26b7ba0b8519c01cd1d00',
    'etc/init/xsession/mwelcome.conf': '88c9bc82e9c6b45d182fbb77891fd788eb9303b63c5dff3e57606ac1b6952f67',
    'etc/init/xsession/signal-applauncherd.conf': '87d84fea259ee55b8232583db62fe60389594ff2403f541ed6ea5e308659ac55',
}
POLICY_INPUTS = {
    'etc/init/xsession/timed.conf': 'e637c41263899d1186f7e958665891ace09e8ad7c49426577d4d90be7063a9e0',
    'etc/init/xsession/policy-cfd.conf': '3a5bb767852730cacbb99d5a05ea9329f0c7910a793afc1d62f6f917f046d5a5',
    'etc/init/xsession/qmkeyd.conf': 'f9f3485499d9b5e70ae26867d4d9cb9b7b42792817ae1ffdcff6bb301130fdc4',
}
OHM_PLUGIN = 'usr/lib/ohm/libohm_upstart.so'
OHM_INPUTS = {
    OHM_PLUGIN: '903f691b415975546016301c8c8eaa7fa8a9943feefd043c07a37e583eb7e856',
    'etc/init/ohmd.conf': '5af1a1f56a0cae85d4ac0645bcaf9ebccc3dacb7c8c37a9afb648b4a56db2b80',
}
WLAN_JOB = PREFIX+'xsession/wlancond.conf'
EAP_SERVICE = 'usr/share/dbus-1/system-services/com.nokia.eap.service'
WLAN_INPUTS = {
    WLAN_JOB: '5faa5a534f10ec09899083a0c05e9cfc82ef30aba308e3b643d8297b772cb7c7',
    EAP_SERVICE: '99493a4c9fa1a1ac74d9608c6c75119fb5da9d5606980c02c4985132676eb6e1',
    'usr/bin/eapd': '71530921a4a320a55c103e87697fd0a6a6dd713c36384dc931feb5fc8ee1e7ab',
}
NETWORK_INPUTS = {
    PREFIX+'xsession/group-networks.conf': '7ba3314a7a9466ed4fe22d99ec2e36caf56d842029e3f148b8b529690ae04db1',
    PREFIX+'xsession/bluetoothd.conf': '6a3bd8c6b74c55c1f6a24cdbe28ed27dc526370bbaf38ac0dc52459f3ebc8a34',
    PREFIX+'xsession/icd2.conf': 'b4e91dabf306b3f41d6cde7b0c7c3c7baac164ceeb372968acf20b19eb07dd7b',
    'usr/sbin/bluetoothd': '5d9d0878c3bde6441392af7ebe4a3a44fb1bbd09ea7b7e8d38c057945e952872',
    'etc/bluetooth/main.conf': '9be620ac0ba67eea81db7ba9717fe07f3bb80ae78051361a5fb64a10f95604e0',
    'etc/bluetooth/audio.conf': 'ab3ed4de94c3eda0da3d7a28dfe8ba23c2131a5c81b679774e6f6975e4b83cf6',
}
BLUEZ = ('/usr/lib/libbluetooth.so.3.11.0', '388a9d78ccf371bdb02a8ea1129d90d53ff829ecc58ac54f18c01d2a3959ea49')
HAL_INPUTS = {
    'etc/dbus-1/system.d/aegis.csd-base.conf': 'e293abaac6728ee32b38fe25f328f0e89a7d01efdb15d33f0e9579ac5b5855d9',
    'etc/dbus-1/system.d/aegis.csd-csnet.conf': '5562e60baddcd55bec38313ae6c7881484355416b9c7e4e745b901289bf3e230',
    'etc/dbus-1/system.d/aegis.csd-sim.conf': '5f617a36868c40461f330941f6fb83a592f43c38b6ba00d03bfc1b78cac7159e',
    'etc/dbus-1/system.d/aegis.ssc-daemon.conf': '58f9eff787c2db2c57c6bdce21c52582f1bc96fe98e1333e79ebe4a4c0b71852',
    'etc/default/csd': 'fa66a319c5d423b2f7cafdf2348668f1f58dc2ccfa5f2e8a8d87618ca9ccf560',
    'etc/default/csd-csnet': '568d40f1e675dac66a04b1911d0f32d99f9a3cc6b357e249532b289cb516b4be',
    'etc/default/csd-sim1': '9abee3fea3e6d197bb42a76e0c183029e70467d72ae35cb835b3dbfc99c4ef82',
    'etc/default/ssc': 'bab8f8b82b638b187d73eec19492bbe9846639cb118cedd5c10b109ef5f26a06',
    'etc/init/csd.conf': 'b6ca824b8f98a0433fd90127eef5ccdb5fcb779f6b6d0221c6f078d1329852df',
    'etc/init/group-hal.conf': '02e0fcfd7e6cbf165dfac2b6740aa6b9d5b2830e9871c585c7e0a5b5e71db44f',
    'etc/init/sscd.conf': 'c51fe04ed42dfd58f4ad2186ec05544907ec63085bc51033496edb8a64540694',
    'usr/lib/csd/csd.sh': 'f1fe06e1441ccfb118cd43e093c07bb750ad03718496d5c456f67ef50ed934d9',
    'usr/lib/csd/plugins/libcsd-csnet.so': 'b9447202db6bf4ee8eee73f49f7983900de6ac9778b42b12d67f90c8d7f38591',
    'usr/lib/csd/plugins/libcsd-sim1.so': 'fbceb21dc9a0cdf54bdcd2877ee85b356916231ff285885396a28e46392277b6',
    'usr/lib/devicelock/liblockui.so': 'f7d703654cffdbad5475298da832e0ffa6e8fd6b4f8fea6618afad736e0c5838',
    'usr/sbin/csd': 'c26dca0888ff4bafbe9f0efd40d419c0f903a8f45d12d2e331075c1cfc9219c7',
    'usr/sbin/sscd': 'cddde1f04f60c3fb4ee0e1a2bcbe96aef3365508e8e891b6c7234a71ffa00441',
}
CELL_INPUTS = {
    'etc/dbus-1/system.d/aegis.devicelock.conf': 'cf7049f691fa444ef0659a736537ace4697685af052776decdd818039367381f',
    'etc/dbus-1/system.d/celluid.conf': '0dbfdac2ee5952961e3e56f3e8ecf67f472d4a1550745558969b2332b19787be',
    'etc/init/xsession/celluid.conf': '70fe06dbc868972c16376613b663fb40392d0d5a39dbed40a239f5015c7fb9c7',
    'etc/init/xsession/devicelockd.conf': 'f97e387e362f741604056450430a66272d88ea01da1bfa415955a3b7b55cbcf9',
    'etc/init/xsession/ui-startup/start-devlock.conf': '73cf0a18ee7999ba3c04a02cd4702001b4d141fda24e9a1d5a719be6adcb3e2f',
    'usr/bin/celluid': '10f36a909cf8ba6ba87392810aa3207baee4d4258e25917c5e8ffbce0a12df8a',
    'usr/bin/dbus-send': 'd91a2cff6c0561cbd6051172276bc11f6e554061b7d4b3bd2112add54cb5a8f1',
    'usr/bin/devicelockd': '08fd60209281293ccf55d329bd43be8a647ee9c31defc7526cacac2dfcc4eb14',
    'usr/share/l10n/meegotouch/cellular-adaptation_en.qm': '142b26b5c4e25fa599f2236874c16a746cfb1b7bcca74b2cec7c10ec4c58748c',
    'usr/share/l10n/meegotouch/cellular-adaptation_zh.qm': 'fa9f749ccf7b6a8cc3fc8b051cf6b8a15a2c346e0d16778bd8d15a451f8d6ada',
    'usr/share/themes/base/meegotouch/celluid/style/celluid.css': 'e4626f896451c2ce54e3a77adc545f2777b24913b21dc7acf6c9215008e264ce',
    'usr/share/themes/base/meegotouch/devicelockd/style/devicelockd.css': '95db2c833dfbd7fdd72b99bf727959910e5636d2ae4a3b86c09d4cf461b07bce',
    'usr/share/themes/base/meegotouch/libemergencycaller/style/libemergencycaller.css': '920b90108c59aed9571a2b5ef63eada9591540465d46c66ac35be287519def5e',
    'usr/share/themes/base/meegotouch/libemergencycaller/style/numpad.css': '2db1f4b1c84c8ebb2bfcf69b5095fa27bc97055de8b72fa8f9d170a00bbfefee',
    'usr/share/themes/blanco/meegotouch/celluid/style/celluid.css': 'eafc6d50c5c391e6ccb107c133d3ff46b872132bb4cb59d6749a5ce96ac80c20',
    'usr/share/themes/blanco/meegotouch/devicelockd/style/devicelockd.css': '4451f457cc3a6fd89dcafc0c48cf36a9fdf9ae0d229e3a7b44a12636816f1878',
}
FIFO_INPUTS = {
    PREFIX+'xsession/fifo-to-initctl.conf': '04c62d90afa27a54cc479540721db7e65347df47006c98713b8d46ae38165cdf',
    PREFIX+'xsession/ui-startup/start-celluid.conf': 'bd98c416529a9b2563944fd1331d60bef7c7960574dbae7f5becd4d229dcd22a',
}
FIFO_SHA256 = 'a75b7ab9f0d98be9a4444d338487a913a0a7b1840d4df1db0f12f0f9dd22d4c6'
FEEDBACK_INPUTS = {
    'etc/init/xsession/immvibed.conf': '765c1357df55690642390f50dd58e77fa35009c8d3f6ae7360840c9005f4480e',
    'etc/init/xsession/ngfd.conf': '25cec0d3bd054914ab5ed5b3f9c1910ddd74535d53aed413b2f21313d6fc9685',
    'etc/init/xsession/mfeedbackd.conf': 'a1422d67ba0521af558d0e9e55da61a723f7247a32fce7743ea83dadcdbefcfc',
}


def lines(text):
    for line in text.replace('\\\n', ' ').splitlines():
        line = re.split(r'(?:^|\s)#', line, maxsplit=1)[0].strip()
        if line:
            yield ' '.join(line.split())


def startup_publications(job):
    """Select the original USER post-start commands after their prerequisites."""
    send = 'dbus-send --system --type=signal /com/nokia/startup/signal com.nokia.startup.signal.'

    def post_start(member, suffix):
        source = list(lines(job(STARTUP_SIGNALS[member])))
        require(source.count('post-start script') == 1 and source.count(send+member+suffix) == 1,
                'changed startup publisher '+member)
        begin = source.index('post-start script')+1
        body = source[begin:source.index('end script', begin)]
        require(body and body[-1] == send+member+suffix, 'wrong post-start signal '+member)
        return body

    bus = post_start('session_started', ' || true')
    require(bus[-3:-1] == ['echo "export DBUS_SESSION_BUS_ADDRESS=$address" > /tmp/session_bus_address.user',
                           '/usr/bin/aegis-session --set-dbus'], 'missing session publication')
    session = post_start('runlevel_switch_done', ' "int32:$RUNLEVEL"')
    require(session[-7:-1] == ['else', 'RUNLEVEL=2', 'XEVENT="XSESSION_DEFAULT_STARTING"', 'fi',
                              'initctl emit "$XEVENT"', 'echo "runlevel switched to $RUNLEVEL"'],
            'changed USER runlevel switch')
    # Keep the actual producers and propagate failures on this board.
    runlevel, event, _, emit, _, signal = session[-6:]
    return bus[-1].removesuffix(' || true'), (runlevel, event, emit, signal)


def load_order(text):
    command, = [s for s in lines(text) if s.startswith('/'+LAUNCHER+' ')]
    path, high, count, prefix, *names = command.split()
    require((path, high, count, prefix) == ('/'+LAUNCHER, '0', '1', 'xsession') and
            names and len(names) == len(set(names)) and all(re.fullmatch('[a-z0-9-]+', n) for n in names),
            'unexpected retail load launcher')
    return tuple(prefix+'/'+name for name in names)


def edges(text):
    """Reference graph only. Keep condition expressions and unresolved variables visible."""
    variables = {}
    for line in lines(text):
        if m := re.fullmatch(r'([A-Z_]+)=["\']?([A-Z_0-9]+)["\']?', line):
            variables.setdefault(m[1], []).append(m[2])
        if m := re.fullmatch(r'(start on|stop on) (.+)', line):
            yield m.groups()
        elif line in ('/'+RC, 'exec /'+FIFO):
            yield 'script', line.removeprefix('exec ')
        elif line.startswith('/sbin/telinit '):
            yield 'runlevel', line.split()[1]
            for value in variables.get('RUNLEVEL', []):
                yield 'possible runlevel', value
        elif line.removeprefix('exec ').startswith('/'+LAUNCHER+' '):
            if line.startswith('/'+LAUNCHER+' 0 1 xsession '):
                for name in load_order(text):
                    yield 'load', name
            else:
                yield 'dynamic', line
        else:
            for match in re.finditer(r'(?:^|; |&& |\|\| |then |exec )(?:/sbin/)?(?:initctl (?:--quiet )?)?'
                                     r'(start|stop|emit) (?:--no-wait )?["\']?([A-Za-z0-9_$./-]+)', line):
                action, dest = match.groups()
                if dest.startswith('$'):
                    yield 'dynamic '+action, dest
                    for value in variables.get(dest[1:], []):
                        yield 'possible '+action, value
                else:
                    yield action, dest


def script_edges(path, text):
    if path == FIFO:
        # The original reader only relays this case arm. Emergency-call
        # commands pause/resume tasks separately and are not FIFO events.
        cases, = [s[:-1].split(' | ') for s in lines(text) if s.startswith('VIDEO_END | ') and s.endswith(')')]
        require('initctl emit --no-wait "$a"' in text and
                all(re.fullmatch('[A-Z_]+', s) for s in cases), 'unknown FIFO contract')
        for event in cases:
            yield 'fifo emit', event
    yield from edges(text)
