"""Select the additional pinned SDM845 kernel only for paired offline RAM boots."""
import re

from image import require

RELEASE = '7.3.9-sdm845'
DEFAULT = '6.16.7-sdm845'


def select(lock):
    """Overlay just the kernel inputs on a freshly loaded PR1.3 lock."""
    pins = lock['linux739']
    modules = pins['modules']
    lock['vmlinuz'] = pins['vmlinuz']
    lock['dtb'] = pins['dtb']
    power = {k: modules[k+'.ko']['sha256'] for k in ('qcom-spmi-rradc', 'qcom_smbx')}
    lock['packages']['kernel.apk'] = dict(release=RELEASE, sha256=pins['archive'], power=power)
    lock['ams641rw'].update(dtb_sha256=pins['panel_dtb'],
                           sha256=modules['fajita_ams641rw.ko']['sha256'],
                           state_sha256=modules['fajita_panel_state.ko']['sha256'])
    for name in lock['modules']:
        lock['modules'][name] = modules[name]['sha256']
    lock['uinput.ko'] = modules['uinput.ko']['sha256']
    hw = lock['hardware']
    for key in ('accel', 'apds', 'vibra'):
        hw[key].update(modules['fajita_'+key+'.ko'])
    hw['sensors']['modules/fastrpc.ko'] = modules['fastrpc.ko']
    for name in (hw['modules'].keys() & modules.keys()) | {'snd-soc-wcd-common.ko'}:
        hw['modules'][name] = modules[name]['sha256']
        if name != 'algif_hash.ko':
            hw['lengths']['modules/'+name] = modules[name]['size']
    return lock


def configure(args, lock):
    path = getattr(args, 'linux_739', None)
    if path is None:
        return
    require(args.panel_usb and args.mcompositor and args.hardware and
        (not getattr(args, 'resident', False) or getattr(args, 'rehearse_rom', False)) and not any(
        getattr(args, key, None) for key in (
            'standalone_a', 'standalone_b', 'self_contained', 'install_plan', 'storage_survey',
            'boot_audit', 'userdata_check', 'mydocs_from', 'rescue_copy', 'companion_pair',
            'wifi', 'wifi_scan_check', 'wlan_driver_check', 'wifi_connection_check', 'usb_network',
            'modem_check', 'live_session', 'hot_kernel', 'hot_display', 'panel_driver',
            'ams641rw', 'panel_state', 'crash_review', 'acoustic_check')),
        '7.3.9 requires the paired offline RAM desktop and its own drivers')
    args.ams641rw = path/'fajita_ams641rw.ko'
    args.panel_state = path/'fajita_panel_state.ko'
    select(lock)


def check_mode(meta, pins):
    """Apply the same release and RAM restrictions on both sides of the image."""
    if 'kernel_release' not in meta:
        require(meta['kernel_sha256'] != pins['vmlinuz'], 'missing 7.3.9 release')
        return
    info = meta.get('hardware') or {}
    require(meta['kernel_release'] == RELEASE and meta['kernel_sha256'] == pins['vmlinuz']
            and meta['dtb_sha256'] == pins['panel_dtb'] and meta.get('panel_state')
            and meta['mode'] in ('panel', 'ui-check') and meta['usb_id'] and meta.get('ams641rw')
            and info.get('desktop') and info.get('mcompositor') and info.get('wifi') is False
            and not {'storage_survey', 'boot_audit', 'userdata_check', 'modem_check', 'usb_network',
                     'embedded', 'acoustic_check'}.intersection(info)
            and not {'maintenance', 'mydocs', 'rescue_copy', 'module_trials', 'live_session', 'panel_driver',
                     'crash_review_utc'}.intersection(meta)
            and bool(info.get('resident')) == ('rom' in info)
            and ('rom' not in info or info['rom'].get('source') == 'usb'),
            '7.3.9 requires the paired offline RAM desktop')


def verify(meta, lock):
    check_mode(meta, lock['linux739'])
    if 'kernel_release' in meta:
        select(lock)


def check_read_queue(events):
    """The two-slot writer must finish page n before the read of n+2 completes."""
    pages = [event for event in events if event['kind'] == 'page']
    require(len(pages) >= 3 and all(current['read_us'] >= previous['us']
            for previous, current in zip(pages, pages[2:])), 'full scanout queue during X11 read')


def check_ram_transfer(text, *, desktop=False):
    """Only transfer may overlap panel sampling, never driver startup."""
    ready = text.find('\nPACK ready\nUI_CHECK isolated=1\n')
    result = text.find('\nPACK result=0\n')
    sampled = text.find('\nDEVICES_SAMPLED\n')
    require(0 <= text.find('\nSESSION_BUS=PASS\n') < text.find('\nPOWER ') < ready < result and
            0 <= text.find('\nDCS phase=online ') < sampled < result < text.find('\nDRIVER group=') and
            text.count('\nDEVICES_SAMPLED\n') == 1 and (not desktop or sampled < ready),
            'unexpected 7.3.9 RAM transfer or driver startup order')


def check_sensor_order(text):
    """Keep the original InputDevAdaptor's poll and event indices paired."""
    groups = re.findall(r'^DRIVER group=(common|sensors|audio) (.*)$', text, re.M)
    require(groups == [('common', 'count=7 errno=0'), ('sensors', 'count=3 errno=0'),
                       ('audio', 'count=32 errno=0')], 'unexpected 7.3.9 sensor load order')
    records = re.findall(r'^DSP accelerometer=(.*)$', text, re.M)
    require(len(records) == 1 and re.fullmatch(r'input([0-9]|1[0-5])/event\1', records[0]),
            'unpaired 7.3.9 accelerometer input and event')


def check_photo_dates(text):
    """Confirm the replay kept the seven original equal dates in the real Tracker store."""
    sections = re.findall(r'^\[OK\] Observed creation dates rc=0\nResults:\n((?:  [^\n]+\n)+)\n', text, re.M)
    require(len(sections) == text.count('Observed creation dates') == 1, 'missing Gallery creation dates')
    rows = sections[0].splitlines()
    photos = [re.fullmatch(r'  (.+\.jpg), ([1-9]\d*), 2011-11-09T14:15:53Z', row) for row in rows]
    # desktop.check_index independently pins the complete 30-name list.
    names = text.partition('[OK] PR1.3 photo metadata rc=0\nResults:\n')[2].splitlines()[:7]
    require(len(rows) == 7 and all(photos) and len({p[2] for p in photos}) == 7 and
            {'  '+p[1] for p in photos} == set(names), 'wrong Gallery creation dates or factory files')


def check_keyboard_clock(text):
    """Check the actual X11 observation times as well as the loop's original time budget."""
    import desktop_replay as desktop
    clocks = re.findall(r'^WM key_clock=(.*)$', text, re.M)
    frames = re.findall(r'^WM key_frame=(\d+) ms=(\d+) keys=', text, re.M)
    require(len(clocks) == len(frames) > 0, 'missing keyboard observation clock')
    reads = re.findall(r'^WM key_reads=(\d+) longest_us=(\d+) scenes=(\d+) waits=(\d+)$', text, re.M)
    require(len(reads) == text.count('WM key_reads=') == 1, 'missing keyboard observation count')
    count, gap, scenes, waits = map(int, reads[0])
    last = 0
    for index, (row, (frame, sample)) in enumerate(zip(clocks, frames)):
        fields = re.fullmatch(r'(\d+) loop=(\d+) begin_us=(\d+) end_us=(\d+)', row)
        require(fields, 'invalid keyboard observation clock')
        seq, loop, begin, end = map(int, fields.groups())
        require(index == seq == int(frame) and loop*1000 <= begin <= end and
                last <= begin and begin//1000 == int(sample), 'wrong keyboard observation time')
        if index == 0:
            origin = loop
            start = begin
        last = end
    require(count >= len(frames) and scenes > 0 and scenes + waits < count and
            0 < gap <= begin-start <= gap*(count-1),
            'inconsistent keyboard observation intervals')
    for event, limit in (('paint', desktop.KEY_PAINT_MAX_LATENCY), ('settled', desktop.KEY_SETTLE_MAX_LATENCY)):
        stamps = re.findall(rf'^WM key_{event} ms=(\d+) keys=', text, re.M)
        require(len(stamps) == 1 and 0 <= int(stamps[0])-origin <= limit,
                'keyboard observation outside original latency budget')


def check_ime_damage(text, *, desktop):
    """One delay at most per real client update, bounded independently of the observer."""
    records = re.findall(r'^WM ime_damage=(\d+) waits=(\d+) budget_us=(\d+) elapsed_us=(\d+)$',
                         text, re.M)
    require(len(records) == text.count('WM ime_damage=') == 1, 'missing input damage counters')
    changes, waits, budget, elapsed = map(int, records[0])
    require((not desktop or changes) and waits <= changes and waits <= budget <= waits*12000
            and bool(waits) == bool(elapsed), 'invalid input damage or wait budget')


def check_movie_sink(text):
    """Check the property read back from MPI's own PR1.3 XImage sink."""
    require(re.findall(r'^MPI expose=(.*)$', text, re.M) == ['0'], 'wrong startup movie redraw mode')


def check_playback(text):
    """Bind the original mix to whole 20 ms Q6ASM playback periods."""
    rings = re.findall(r'^AUDIO q6asm (.*)$', text, re.M)
    flows = re.findall(r'^AUDIO flow written=(\d+) hw=(\d+) app=(\d+) state=3 peak=\d+$', text, re.M)
    require(set(rings) == {'prepared=7680 period=960'} and
            0 < len(flows) == text.count('\nAUDIO flow ') <= len(rings),
            'missing or inconsistent 7.3.9 Q6ASM playback buffer')
    for written, hw, app in flows:
        require(int(written) == int(app) and 0 < int(hw) <= int(app) <= int(hw)+7680 and
                int(app) % 960 == int(hw) % 960 == 0, 'unaligned 7.3.9 Q6ASM playback progress')


def banner(meta):
    release = meta.get('kernel_release', DEFAULT)
    require(release in (DEFAULT, RELEASE), 'unrecognized kernel release')
    return f'OnePlus 6T | Linux {release} aarch64 | page=4096'
