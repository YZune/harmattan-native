"""Acceptance for a single paired baseband observation. No raw QMI or identifiers."""
import re

from image import require

ENDPOINTS = ('uim', 'nas', 'wda', 'wds', 'wms', 'voice', 'imsa')
# A voltage mismatch terminates the device session and can never count as a complete snapshot.
CARD_ERROR = r'unknown|power-down|poll|no-atr|parity|possibly-removed|technical|other'
CARD = rf'absent|present|error(?:-(?:{CARD_ERROR}))?|unknown|initializing|ready|pin|puk|blocked|personalized|illegal'
REJECTION = (r'malformed|internal|no-network|not-provisioned|device-unsupported|pin-restricted|uim-uninitialized|'
             r'call-failed|general|device-not-ready|network-not-ready|invalid-command|information-unavailable|access-denied|'
             r'incompatible-state|not-supported|no-sim|other')
GW_REJECTION = (REJECTION + r'|invalid-client|missing-argument|device-in-use|network-unsupported|invalid-service|'
                r'authentication-failed|invalid-argument|no-entry|session-inactive|session-invalid|session-ownership|'
                r'disabled|invalid-operation|extended-internal|no-radio|no-subscription|invalid-session-type|'
                r'no-permission|too-soon|time-not-acquired|operation-in-progress')
GW = r'none|first|second|unresolved'
LOCKED = {'pin', 'puk', 'blocked', 'personalized', 'illegal'}
ATTACH = r'unknown|attached|detached'
ACCESS = r'unknown|wlan|wwan|iwlan'
AVAILABILITY = r'unknown|unavailable|limited|available'
READS = (
    ('uim', 'uim', rf'cards=(?P<cards>(?:{CARD})(?:,(?:{CARD}))?)'),
    ('nas', 'nas', r'state=(?P<state>unregistered|registered|searching|denied|unknown) '
     rf'cs=(?P<cs>{ATTACH}) ps=(?P<ps>{ATTACH}) '
     r'radio=(?P<radio>unknown|none|gsm|umts|lte|tdscdma|other|multiple) roaming=(?P<roaming>yes|no|unknown)'),
    ('registration', 'imsa', r'state=(?P<state>unknown|unregistered|registering|registered|limited) '
     rf'access=(?P<access>{ACCESS})'),
    ('services', 'imsa', rf'sms=(?P<sms>{AVAILABILITY}) voice=(?P<voice>{AVAILABILITY}) '
     rf'sms_access=(?P<sms_access>{ACCESS}) voice_access=(?P<voice_access>{ACCESS})'),
)


MODE = (r'mode=(?P<mode>online|low-power|factory-test|offline|reset|shutting-down|persistent-low-power|'
        r'mode-only-low-power|unknown) restricted=(?P<restricted>unknown|yes|no) '
        r'reason=(?P<reason>unknown|none|(?:host-image|pri-image|pri-version|memory-full|other)'
        r'(?:,(?:host-image|pri-image|pri-version|memory-full|other)){0,4})')
RF_READS = (('dms_before', 'dms', MODE), ('nas_before', 'nas', READS[1][2]), ('dms', 'dms', MODE),
            *READS, ('dms_late', 'dms', MODE), ('nas_late', 'nas', READS[1][2]))


def versions(line, name):
    prefix = f'endpoint={name} versions='
    require(line.startswith(prefix), 'wrong baseband endpoint order')
    value = line[len(prefix):]
    if value == 'missing':
        return []
    pairs = value.split(',')
    require(1 <= len(pairs) <= 16 and all(
        re.fullmatch(r'(?:0|[1-9][0-9]{0,2})/(?:0|[1-9][0-9]{0,7})', pair) and
        int(pair.split('/')[0]) <= 255 and int(pair.split('/')[1]) <= 0xffffff for pair in pairs),
        'invalid baseband version or instance')
    return pairs


DATA = ('data=begin', 'data=dpm', 'data=qmap4', 'data=mux', 'data=ipv4', 'data=started',
        'data=up dns=1 route=1', 'data=https1 status=0', 'data=https2 status=0',
        'data=traffic tx=1 rx=1', 'data=stopped link_down=1')


def check_home(result):
    require(result['online'] == 'accepted' and result['dms'].get('mode') == 'online'
            and result['dms'].get('restricted') in ('unknown', 'no') and result['dms_late'].get('mode') == 'online'
            and result['uim'].get('gw_secondary') == 'none'
            and result['uim'].get('gw_primary') == 'first' and result['uim']['cards'][0] == 'ready',
            'missing primary online USIM')
    for key in ('nas', 'nas_late'):
        network = result[key]
        require(network.get('state') == 'registered' and network.get('ps') == 'attached'
                and network['radio'] == 'lte' and network['roaming'] == 'no' and network.get('cmcc') == 'matched',
                'missing home CMCC LTE registration')


def check_data(text, result):
    check_home(result)
    require(all(result['endpoints'][k].count('1/0') == 1 for k in ('dpm', 'wda', 'wds')),
            'missing primary data client')
    before, _, rest = text.partition('\nBASEBAND data=up dns=1 route=1\n')
    during, _, after = rest.partition('\nBASEBAND data=stopped link_down=1\n')
    up = 'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=0'
    require(up not in before + after and up in during and 'MODEM monitor ' in after
            and 'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1' not in during,
            'wrong cellular interface window')
    result['data'] = dict(ipv4=True, dns=True, https=2, released=True)


def observation(text, *, causes=False, gw=False, activation=False, rf=False, online=False, data=False, mobile=False):
    """Only a stable and fully accounted-for snapshot may reach the report."""
    rows = re.findall(r'^BASEBAND ([^\n]+)$', text, re.M)
    require(not gw or causes, 'wrong baseband observation format')
    banner = 'listing=1 causes=1 gw=1' if gw else 'listing=1 causes=1' if causes else 'listing=1'
    errors = GW_REJECTION if gw else REJECTION
    result = {}
    require(not rf or activation, 'RF samples outside activation')
    expected = 25 if online else 23 if rf else 17 if activation else 15
    require(len(rows) == text.count('BASEBAND') == expected + (1 + len(DATA) if data else 0),
            'wrong baseband record count')
    names = (*ENDPOINTS, 'dms') if rf else ENDPOINTS
    if data:
        require(online and tuple(rows[22:22+len(DATA)]) == DATA, 'incomplete cellular connection or HTTPS failure')
        del rows[22:22+len(DATA)]
        names = (*names, 'dpm')
    endpoints = {name: versions(rows[i], name) for i, name in enumerate(names, 1)}
    cursor = 1 + len(names)
    queries = []
    if rf:
        queries.extend(rows[cursor:cursor+2])
        cursor += 2
    if activation:
        banner += ' activation=1 rf=1' if rf else ' activation=1'
        before = re.fullmatch(rf'before=ok {READS[0][2]} gw_primary=({GW}) gw_secondary=({GW})', rows[cursor])
        require(gw and before and rows[cursor+1] in ('activation=accepted', 'activation=skipped'),
                'missing primary GW decision')
        cards = before[1].split(',')
        require('error' not in cards and not LOCKED.intersection(cards), 'unsafe pre-activation status')
        result['before'] = dict(cards=cards, gw_primary=before[2], gw_secondary=before[3])
        result['activation'] = rows[cursor+1].split('=')[1]
        if result['activation'] == 'accepted':
            require(cards[0] == 'initializing' and (len(cards) == 1 or cards[1] in ('absent', 'error-no-atr'))
                    and before[2] == before[3] == 'none', 'conflicting primary GW activation')
        cursor += 2
    if online:
        banner += ' online=1'
        primary = re.fullmatch(rf'primary=ok {READS[0][2]} gw_primary=({GW}) gw_secondary=({GW})', rows[cursor])
        outcome = re.fullmatch(rf'online=(accepted|skipped|{GW_REJECTION})', rows[cursor+1])
        require(rf and primary and outcome and outcome[1] != 'pin-restricted', 'missing online decision')
        cards = primary[1].split(',')
        require('error' not in cards and not LOCKED.intersection(cards), 'unsafe primary state')
        result['primary'] = dict(cards=cards, gw_primary=primary[2], gw_secondary=primary[3])
        result['online'] = outcome[1]
        cursor += 2
    if data:
        banner += ' data=1'
    require(rows[0] == banner
            and rows[cursor] == 'snapshot=1' and rows[-1] == 'stable=1', 'incomplete baseband snapshot')
    suffix = ' wlfw=1 wlan_down=1' if mobile else ''
    first = f'\nMODEM monitor running=1 rmtfs=1 ipa=1 link_down=1{suffix} ms=0\n'
    require(first in text and text.index(first) < text.index('\nBASEBAND '+banner+'\n')
            and text.index('\nBASEBAND stable=1\n') < text.rfind('\nMODEM monitor '),
            'baseband checks outside the live modem window')
    queries.extend(rows[cursor+1:-2])
    require(not activation or endpoints['uim'].count('1/0') == 1, 'activation needs a unique UIM endpoint')
    result['endpoints'] = endpoints
    count, locked = 0, False
    for row, (name, service, pattern) in zip(queries, RF_READS if rf else READS, strict=True):
        key, _, value = row.partition('=')
        require(key == name, 'wrong baseband query order')
        instances = endpoints[service]
        skip = ('locked' if locked else 'missing' if not instances else
                'unselected' if instances.count('1/0') != 1 else None)
        if skip:
            require(value == skip, 'unexpected query or missing baseband evidence')
            result[key] = {'result': skip}
            continue
        count += 1
        rejected = re.fullmatch(rf'rejected cause=(?P<cause>{errors})' if causes else 'rejected', value)
        if rejected:
            result[key] = {'result': 'rejected', **rejected.groupdict()}
            locked = result[key].get('cause') == 'pin-restricted'
            continue
        if gw and name == 'uim':
            pattern += rf' gw_primary=(?P<gw_primary>{GW}) gw_secondary=(?P<gw_secondary>{GW})'
        if causes and service == 'nas':
            pattern += r'(?: cmcc=(?P<cmcc>matched|possible))?'
        reply = re.fullmatch('ok '+pattern, value)
        require(reply, 'invalid or unredacted baseband status')
        result[key] = {'result': 'ok', **{k: v for k, v in reply.groupdict().items() if v is not None}}
        if service == 'dms' and reply['reason'] != 'unknown':
            require(reply['mode'] == 'offline', 'unexpected offline reason')
            reasons = reply['reason'].split(',')
            order = ('none', 'host-image', 'pri-image', 'pri-version', 'memory-full', 'other')
            require(reasons == sorted(set(reasons), key=order.index), 'invalid offline reasons')
        if 'cmcc' in result[key]:
            require(result[key]['state'] == 'registered', 'serving network match without registration')
        if name == 'uim':
            result[key]['cards'] = reply['cards'].split(',')
            require(all((v != 'error' if causes else not v.startswith('error-')) for v in result[key]['cards']),
                    'wrong card error format')
            if gw:
                for role in ('gw_primary', 'gw_secondary'):
                    target = result[key][role]
                    if target in ('first', 'second'):
                        index = 0 if target == 'first' else 1
                        cards = result[key]['cards']
                        require(index < len(cards) and cards[index] not in ('absent', 'present')
                                and not cards[index].startswith('error-'), 'invalid logical GW reference')
            locked = bool(LOCKED.intersection(result[key]['cards']))
    if online and result['online'] != 'skipped':
        radio, primary = result['dms_before'], result['primary']
        require(radio.get('mode') in ('shutting-down', 'low-power', 'mode-only-low-power', 'offline')
                and radio['restricted'] in ('unknown', 'no') and radio['reason'] in ('unknown', 'none')
                and primary['cards'][0] == 'ready' and (len(primary['cards']) == 1 or
                primary['cards'][1] in ('absent', 'error-no-atr'))
                and primary['gw_primary'] == 'first' and primary['gw_secondary'] == 'none',
                'conflicting online request')
    require(rows[-2] == f'complete=1 queries={count}', 'wrong number of read-only requests')
    result['queries'] = count
    if data:
        check_data(text, result)
    return result


def check_live(data, received, samples, *, activation=False, rf=False, online=False, cellular=False, extra_ms=0):
    """Reuse the validated USB journal clock, independent of the device loop."""
    lines = re.findall(rb'^BASEBAND [^\n]+$', data, re.M)
    if cellular:
        require(online and samples and len(lines) == 26 + len(DATA)
                and lines[9].startswith(b'BASEBAND endpoint=dpm ')
                and lines[22:22+len(DATA)] == [('BASEBAND '+v).encode() for v in DATA], 'missing live data events')
        sequence = [received(line) for line in lines]
        require(sequence == sorted(sequence) and sequence[22] - samples[0][0] >= 115000
                and sequence[22+len(DATA)-1] - samples[0][0] <= 204000 + extra_ms,
                'wrong cellular session window')
        del lines[22:22+len(DATA)], lines[9]
    require(len(lines) == (25 if online else 23 if rf else 17 if activation else 15) and samples, 'missing baseband timeline')
    times = [received(line) - samples[0][0] for line in lines]
    if online:
        require(rf and max(times[12], 55000) <= times[13] <= times[14] <= times[15]
                and times[14] - times[13] <= 35000, 'wrong live online window')
        del times[13:15]
    if rf:
        # Nine filtered listings and three separate status windows.
        require(activation and 15000 <= times[0] <= 25000 and times[0] <= times[8] <= 70000
                and max(25000, times[8]) <= times[9] <= times[10] <= 80000
                and max(35000, times[10]) <= times[11] <= times[12] <= 90000
                and 115000 <= times[13] <= 125000 and times[13] <= times[18] <= 150000
                and 195000 + extra_ms <= times[19] <= times[21] <= 215000 + extra_ms
                and 215000 + extra_ms <= times[22] <= 225000 + extra_ms and times[22] < samples[-1][0] - samples[0][0],
                'missing live RF coverage')
        return
    if activation:
        require(times[7] <= times[8] <= times[9] <= 75000 and times[8] >= 35000,
                'wrong primary GW window')
        del times[8:10]
    # The same 5 s transport tolerance as the modem monitor. Eight listings
    # and four status requests each expire in 5 s without retry.
    require(15000 <= times[0] <= 25000 and times[0] <= times[7] <= 65000
            and 115000 <= times[8] <= 125000 and times[8] <= times[13] <= 145000
            and 215000 <= times[14] <= 225000 and times[14] < samples[-1][0] - samples[0][0],
            'missing live baseband coverage')


def check_ims(text):
    events = re.findall(r'^IMSD (.*)$', text, re.M)
    rejected = rf'rejected cause=(?:{GW_REJECTION})'
    flag = r'(?:yes|no|unknown)'
    delta = r'(?:unknown|zero|nonzero|same|grew|reset)'
    allowed = (
        r'link=up|link=down tx=[01] rx=[01]',
        rf'flow=(?:up|down|suspended|authenticating|unknown) status=(?:ok|timeout|{GW_REJECTION}) '
        rf'tx={delta} rx={delta} txb={delta} rxb={delta} txerr={delta} rxerr={delta} txdrop={delta} rxdrop={delta}',
        r'local=1|request=(?:ims-v4|ims-v6|other|stop|auxiliary)',
        rf'pco={flag} proxy4={flag} proxy6={flag} imcn={flag}',
        r'code=(?:absent|zero|[1-6]xx|other)',
        rf'domain=(?:none|ims|cdma|3gpp|unknown) lte={flag} ims={flag} gsm=(?:none|available|limited|power-save|unknown)',
        rf'pdn=(?:begin|dpm|qmap4|mux|ipv6|started|ineligible|up|stopped|no-address|{rejected})',
        rf'(?:bind|settings-bind)=(?:accepted|{rejected})',
        rf'binding=(?:default|primary|unknown|{rejected})',
        rf'settings=(?:unavailable|{rejected}|ok registration={flag} voice={flag} sms={flag})',
        *(rf'{key}=(?:ok {pattern}|{rejected})' for key, _, pattern in READS[2:]),
    )
    require(len(events) == text.count('IMSD ') and events[:1] == ['published=1']
            and events[-1:] == ['stopped=1'] and events.count('local=1') == 1
            and all(any(re.fullmatch(pattern, e) for pattern in allowed) for e in events[1:-1]),
            'invalid IMS data observation')
    require(text.index('\nIMSD published=1\n') < text.index('\nIMSD local=1\n') <
            text.index('\nBASEBAND snapshot=1\n') < text.index('\nIMSD stopped=1\n') <
            text.index('\nBASEBAND stable=1\n'), 'incomplete IMS data window')
    pdn = [e[4:] for e in events if e.startswith('pdn=')]
    if pdn:
        stages = ['begin', 'dpm', 'qmap4', 'mux', 'ipv6', 'started']
        require('request=ims-v6' in events and events.index('request=ims-v6') < events.index('pdn='+pdn[0])
                and (pdn == ['ineligible'] or
                     (pdn[:6] == stages and len(pdn) == 8 and pdn[6] in ('up', 'no-address') and pdn[7] == 'stopped') or
                     (pdn[-1].startswith('rejected ') and 2 <= len(pdn) <= 6 and pdn[:-1] == stages[:len(pdn)-1]) or
                     (pdn[:6] == stages and len(pdn) == 8 and pdn[6].startswith('rejected ') and pdn[7] == 'stopped')),
                'incomplete IMS PDN or release')
    result = dict(ipv4=events.count('request=ims-v4'), ipv6=events.count('request=ims-v6'))
    if pdn:
        result.update(connected='up' in pdn, released='stopped' in pdn)
    link = [e for e in events if e.startswith('link=')]
    live = 'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=0'
    if link:
        require(len(link) == 2 and link[0] == 'link=up' and link[1].startswith('link=down ')
                and 'up' in pdn and events.index(link[0]) < events.index('pdn=up') <
                events.index(link[1]) < events.index('pdn=stopped'), 'wrong IMS interface lifetime')
        before, _, rest = text.partition('\nIMSD link=up\n')
        during, _, after = rest.partition('\nIMSD link=down ')
        require(live not in before + after and live in during and 'MODEM monitor ' in after and
                'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1' not in during, 'wrong IMS link window')
        result['interface'] = link[1]
    else:
        require(live not in text, 'unexpected IMS link')
    flow = [i for i, e in enumerate(events) if e.startswith('flow=')]
    if flow:
        require(len(flow) <= 6 and 'pdn=up' in events and 'pdn=stopped' in events and
                events.index('pdn=up') < flow[0] <= flow[-1] < events.index('pdn=stopped'),
                'IMS counters outside bearer lifetime')
        result['flow'] = [events[i] for i in flow]
    queries = [e for e in events if e.split('=')[0] in
               ('bind', 'binding', 'registration', 'services', 'settings-bind', 'settings')]
    if queries:
        keys = [e.split('=')[0] for e in queries]
        blocks = [a+b for a in ([], ['bind', 'binding', 'registration', 'services'])
                  for b in (['settings-bind', 'settings'], ['settings'])]
        require(any(keys == block*n for block in blocks for n in range(1, 5)), 'incomplete IMS status')
        result.update(queries=queries)
    return result


def check_voice(text):
    events = re.findall(r'^VOICE (.*)$', text, re.M)
    require(len(events) == text.count('VOICE '), 'invalid voice events')
    details = {}
    if events[:1] in (['notifications=enabled'], ['notifications=unavailable']):
        details['notifications'] = events.pop(0).split('=')[1]
    if len(events) >= 2 and events[-2].startswith('end='):
        require(re.fullmatch(r'end=(?:no-service|normal|local|busy|no-answer|rejected|capacity|timer|radio|'
                             r'ip-unavailable|ip-timeout|ip-forbidden|ip-other|other)', events[-2]),
                'invalid voice end reason')
        details['end'] = events.pop(-2).split('=')[1]
    if (events[:3] == ['idle=before', 'dial=sent', 'dial=accepted'] and events[-1:] == ['idle=after']
            and 'hangup=sent' not in events and not any(e.startswith('state=active ') for e in events)):
        raise ValueError('10086 ended before conversation without a local hangup')
    require(events[:3] == ['idle=before', 'dial=sent', 'dial=accepted'] and
            events[-1:] == ['idle=after'] and events.count('hangup=sent') == 1,
            'missing voice call or release')
    end = events.index('hangup=sent')
    require(events[end+1:end+2] == ['hangup=accepted'], 'hangup was not accepted')
    active = None
    for index, event in enumerate(events[3:-1], 3):
        if index in (end, end+1):
            continue
        match = re.fullmatch(r'state=(unknown|originating|starting|alerting|setup|pre-alerting|active|held|'
                             r'disconnecting|ended) mode=(unknown|cdma|gsm|umts|lte)(?: type=(ip|voice))?', event)
        require(match, 'invalid voice event')
        if index < end and match[1] == 'active':
            active = match
    require(active, '10086 did not reach conversation state')
    require(text.index('\nBASEBAND snapshot=1\n') < text.index('\nVOICE idle=before\n') <
            text.index('\nVOICE idle=after\n') < text.index('\nBASEBAND complete=1 '),
            'voice events outside snapshot window')
    if active[3]:
        details['type'] = active[3]
    return dict(active=True, radio=active[2], released=True, **details)


def check_mobile(text, *, interactive=False):
    # Keep the bearer proof separate from the independent HTTPS client.
    # Status and registration reads can be repeated by PR1.3 on startup.
    events = re.findall(r'^MOBILE ([^\n]+)$', text, re.M)
    milestones = ('bus', 'profile', 'icd2', 'attached', 'dialogs', 'request', 'create', 'apn', 'dial',
                  'connected', 'libconic', 'settings', 'browser-open', 'browser-sample',
                  'stop-request', 'disconnect', 'disconnected', 'deleted')
    if interactive:
        # The original Internet applet can release the IAP before timeout.
        milestones = tuple(e for e in milestones if e not in
                           ('settings', 'browser-open', 'browser-sample') and
                           (e != 'stop-request' or e in events))
        before, ready, _ = text.partition('\nMOBILE libconic\n')
        require(ready and '\nCONTACT ' not in before, 'touch before mobile data became ready')
    # The radio, SIM and search replies come from different bus connections.
    # All must succeed before the request, but their relative order can vary.
    discovery = {'sim', 'mce', 'scan', 'iap'}
    optional = discovery | {'registration', 'sim-status', 'parameter', 'updated', 'icd-status',
                            'dialog-response', 'properties', 'libconic-down'}
    optional.update(f'bars={n}' for n in range(6))
    radio = [e for e in events if e.startswith(('domain=', 'preference='))]
    if radio:
        require(not interactive and len(radio) == 2 and re.fullmatch(
            r'domain=(none|ims|cdma|3gpp|unknown) lte=(yes|no|unknown) ims=(yes|no|unknown) '
            r'gsm=(none|limited|available|power-save|unknown)', radio[0]) and re.fullmatch(
            r'preference=(cs-only|ps-only|cs-preferred|ps-preferred|unknown)', radio[1]),
            'invalid NAS voice snapshot')
        optional.update(radio)
    require(len(events) == text.count('MOBILE ') and
            tuple(e for e in events if e not in optional) == milestones, 'incomplete original mobile service cycle')
    require(all(events.count(e) == 1 and events.index('icd2') < events.index(e) < events.index('request')
                for e in discovery), 'missing original IAP discovery or radio state')
    require((interactive or 'properties' in events) and all(
        events.index('connected') < i < events.index('disconnect')
        for i, event in enumerate(events) if event == 'properties'), 'missing live GPRS context properties')
    order = ('BASEBAND data=begin', 'MOBILE bus', 'MOBILE dial', 'BASEBAND data=dpm', 'BASEBAND data=up dns=1 route=1',
             'MOBILE connected', 'MOBILE libconic' if interactive else 'MOBILE browser-sample', 'MOBILE disconnect',
             'BASEBAND data=stopped link_down=1', 'MOBILE disconnected', 'MOBILE deleted')
    offsets = [text.find('\n'+line+'\n') for line in order]
    require(min(offsets) >= 0 and offsets == sorted(offsets), 'mobile events outside the data session')
    return dict(icd2=True, libconic=True, settings=not interactive, browser_requested=not interactive,
                disconnected=True, context_properties='properties' in events, interactive=interactive)


def check_frames(session, bilinear):
    # Only the DCP and browser windows. Check the data and receipts here.
    # Page content still needs review in the private session.
    import json
    from image import sha
    from verify import reverse_rgb
    hashes = json.loads((session/'frames.json').read_bytes())
    require(set(hashes) == {'0', '1'} and len(set(hashes.values())) == 2
            and set(session.glob('*.png')) == {session/f'frame-{i:02}.png' for i in range(2)},
            'missing settings or browser frame')
    for i in range(2):
        blob = (session/f'frame-{i:02}.png').read_bytes()
        require(sha(blob) == hashes[str(i)], 'wrong mobile frame')
        reverse_rgb(blob, bilinear=bilinear)
