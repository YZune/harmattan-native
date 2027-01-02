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


def check_contexts(transfer):
    require(transfer and transfer[0] == DATA[0], 'missing daily packet service')
    if len(transfer) == 1:
        return
    cursor = 3 if tuple(transfer[1:3]) == DATA[1:3] else 1
    while True:
        require(tuple(transfer[cursor:cursor+4]) == DATA[3:7] and cursor+6 <= len(transfer) and
                re.fullmatch(r'data=traffic tx=[01] rx=[01]', transfer[cursor+4]) and
                transfer[cursor+5] == DATA[-1], 'incomplete ICD2 IPv4 transfer')
        cursor += 6
        if cursor == len(transfer):
            return
        require(transfer[cursor] == 'data=resume', 'unexpected packet activity')
        cursor += 1


def primary_polls(rows):
    while sum(row.startswith('primary=') for row in rows) > 1:
        i = next(i for i, row in enumerate(rows) if row.startswith('primary='))
        require(re.fullmatch(r'primary=ok cards=initializing(?:,absent|,error-no-atr)? '
                             r'gw_primary=(?:none|first) gw_secondary=none', rows[i]) and
                rows[i+1].startswith('primary='), 'invalid primary USIM poll')
        del rows[i]


def observation(text, *, causes=False, gw=False, activation=False, rf=False, online=False, data=False, mobile=False, daily=False):
    """Only a stable and fully accounted-for snapshot may reach the report."""
    rows = re.findall(r'^BASEBAND ([^\n]+)$', text, re.M)
    require(not gw or causes, 'wrong baseband observation format')
    banner = 'listing=1 causes=1 gw=1' if gw else 'listing=1 causes=1' if causes else 'listing=1'
    errors = GW_REJECTION if gw else REJECTION
    result = {}
    require(not rf or activation, 'RF samples outside activation')
    expected = 25 if online else 23 if rf else 17 if activation else 15
    retries = 0
    managed = daily and '\nMOBILE wlan-ready\n' in text
    passive = next((r[9:] for r in rows if r.startswith('cellular=')), '') if daily else ''
    early_lock = False
    if passive:
        require(data and online and len(rows) == text.count('BASEBAND') and
                (passive == 'absent' or managed and passive in ('locked', 'unready', 'unavailable')),
                'wrong daily standby reason')
        # Keep both DMS/NAS pairs. A lock can precede selection.
        early_lock = passive == 'locked' and not any(r.startswith('primary=') for r in rows)
        primary_polls(rows)
        require(len(rows) == expected - 4 - int(early_lock), 'wrong daily standby records')
        result['cellular'] = passive
    elif daily:
        require(data and online and len(rows) == text.count('BASEBAND'), 'wrong daily stream')
        # IMS and CMNET share one negotiated data format. Older receipts
        # still require both probes. New desktops may stay idle.
        transfer = [s for s in rows if s.startswith('data=')]
        if managed:
            check_contexts(transfer)
        else:
            first = DATA if 'data=dpm' in transfer else (DATA[0], *DATA[3:])
            require(tuple(transfer[:len(first)]) == first, 'incomplete daily IPv4 transfer')
            resume = ('data=resume', *DATA[3:7], *DATA[-2:])
            extra = transfer[len(first):]
            require(tuple(extra) == resume * extra.count('data=resume'), 'incomplete CMNET reconnection')
        require('online=accepted' in rows and 'stable=1' in rows and
                rows.index('data=begin') > rows.index('online=accepted') and
                rows.index('stable=1') > max(i for i, row in enumerate(rows) if row.startswith('data=')),
                'data outside daily session')
        rows = [s for s in rows if not s.startswith('data=')]
        primary_polls(rows)
        while rows.count('snapshot=1') > 1:
            i = rows.index('snapshot=1')
            require([v.partition('=')[0] for v in rows[i+1:i+7]] ==
                    [k[0] for k in RF_READS[2:7]] + ['snapshot'], 'wrong registration poll')
            for row, (name, service, schema) in zip(rows[i+1:i+6], RF_READS[2:7], strict=True):
                value = row.partition('=')[2]
                if service == 'uim':
                    require(re.fullmatch(r'ok cards=ready(?:,absent|,error-no-atr)? gw_primary=first gw_secondary=none',
                                         value), 'primary USIM changed during registration')
                    continue
                if service == 'nas':
                    schema += r'(?: cmcc=(?:matched|possible))?'
                require(re.fullmatch(rf'ok {schema}|rejected cause=(?:{errors})', value),
                        'invalid registration poll')
            del rows[i:i+6]
            retries += 5
        require(len(rows) == expected + 1, 'wrong daily records')
    else:
        require(len(rows) == text.count('BASEBAND') == expected + (1 + len(DATA) if data else 0),
            'wrong baseband record count')
    names = (*ENDPOINTS, 'dms') if rf else ENDPOINTS
    if data:
        require(online and (daily or tuple(rows[22:22+len(DATA)]) == DATA), 'incomplete cellular connection or HTTPS failure')
        if not daily:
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
        require('error' not in cards and (early_lock or not LOCKED.intersection(cards)), 'unsafe pre-activation status')
        result['before'] = dict(cards=cards, gw_primary=before[2], gw_secondary=before[3])
        result['activation'] = rows[cursor+1].split('=')[1]
        if result['activation'] == 'accepted':
            require(cards[0] == 'initializing' and (len(cards) == 1 or cards[1] in ('absent', 'error-no-atr'))
                    and before[2] == before[3] == 'none', 'conflicting primary GW activation')
        cursor += 2
    if online:
        banner += ' online=1'
        if early_lock:
            require(rows[cursor] == 'online=skipped' and result['activation'] == 'skipped',
                    'unexpected locked card activation')
            result['online'] = 'skipped'
            cursor += 1
    if online and not early_lock:
        primary = re.fullmatch(rf'primary=ok {READS[0][2]} gw_primary=({GW}) gw_secondary=({GW})', rows[cursor])
        outcome = re.fullmatch(rf'online=(accepted|skipped|{GW_REJECTION})', rows[cursor+1])
        require(rf and primary and outcome and outcome[1] != 'pin-restricted', 'missing online decision')
        cards = primary[1].split(',')
        require('error' not in cards and (passive == 'locked' or not LOCKED.intersection(cards)), 'unsafe primary state')
        result['primary'] = dict(cards=cards, gw_primary=primary[2], gw_secondary=primary[3])
        result['online'] = outcome[1]
        cursor += 2
    if data:
        banner += ' data=1'
    require(rows[0] == banner
            and rows[cursor] == ('cellular='+passive if passive else 'snapshot=1') and rows[-1] == 'stable=1', 'incomplete baseband snapshot')
    suffix = ' wlfw=1' if daily else ' wlfw=1 wlan_down=1' if mobile else ''
    first = f'\nMODEM monitor running=1 rmtfs=1 ipa=1 link_down=1{suffix} ms=0\n'
    require(first in text and text.index(first) < text.index('\nBASEBAND '+banner+'\n')
            and text.index('\nBASEBAND stable=1\n') < text.rfind('\nMODEM monitor '),
            'baseband checks outside the live modem window')
    queries.extend(rows[cursor+1:-2])
    require(not activation or endpoints['uim'].count('1/0') == 1, 'activation needs a unique UIM endpoint')
    result['endpoints'] = endpoints
    count, locked = 0, False
    reads = RF_READS if rf else READS
    if passive == 'absent':
        require(result['activation'] == result['online'] == 'skipped' and all(
            set(result[key]['cards']) <= {'absent', 'error-no-atr'} and
            result[key]['gw_primary'] == result[key]['gw_secondary'] == 'none'
            for key in ('before', 'primary')), 'conflicting daily no-card decision')
    elif passive == 'locked':
        card = result.get('primary', result['before'])
        require(result['online'] == 'skipped' and LOCKED.intersection(card['cards']),
                'missing SIM lock evidence')
    elif passive == 'unready':
        require(result['online'] == 'skipped' and result['primary']['cards'][0] in ('initializing', 'unknown', 'present'),
                'unsupported primary poll result')
    elif passive == 'unavailable':
        require(result['primary']['cards'][0] == 'ready', 'missing primary USIM')
    if passive:
        reads = RF_READS[:2] + RF_READS[-2:]
    for row, (name, service, pattern) in zip(queries, reads, strict=True):
        if passive == 'locked' and name == 'dms_late':
            locked = True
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
    count += retries
    require(rows[-2] == f'complete=1 queries={count}', 'wrong number of read-only requests')
    result['queries'] = count
    if data and not daily:
        check_data(text, result)
    return result


def daily_startup_ms(report, times):
    """First verified USB prefix containing each milestone, in receiver time."""
    # The still is already on fbdev before the first X presentation.
    # Neither timestamp is a measurement of physical brightness.
    events = {'logo': rb'BOOT_LOGO readback=1 stride=[0-9]+ ms=[0-9]+',
              'present': rb'PRESENT updates=1 contacts=[0-9]+',
              'desktop': b'MODE desktop=ready', 'data': b'MOBILE libconic',
              'ims': b'IMSD registration=ok state=registered access=wwan',
              'incoming': b'PHONE stage=listen'}
    passive = re.search(rb'^BASEBAND cellular=(absent|locked|unready|unavailable)$', report, re.M)
    if passive:
        events = {k: events[k] for k in ('logo', 'present', 'desktop')}
        events['no_sim' if passive[1] == b'absent' else 'standby'] = passive[0]
    elif b'\nMOBILE wlan-ready\n' in report:
        del events['data']
        events['gprs'] = b'MOBILE profile'
        if b'\nMOBILE connected\n' in report:
            events['data'] = b'MOBILE connected'
    result = {}
    for name, marker in events.items():
        match = re.search(b'\n'+marker+b'\n', report)
        require(match, 'missing daily startup event '+name)
        result[name] = next((ms for ms, size in times if size >= match.end()), None)
        require(result[name] is not None, 'missing live daily event '+name)
    return result


def daily_timeline(received, samples, *, report=b'', absent=False):
    """Compare real milestones without imposing the old diagnostic sleeps."""
    def ordered(*keys):
        times = [received(key) for key in keys]
        require(samples[0][0] <= times[0] and times == sorted(times) and times[-1] <= samples[-1][0],
                'daily service events outside the live radio window')
    standby = re.search(rb'^BASEBAND cellular=(locked|unready|unavailable)$', report, re.M)
    if standby:
        ordered(b'BASEBAND listing=1 causes=1 gw=1 activation=1 rf=1 online=1 data=1',
                standby[0], b'BASEBAND stable=1')
        return
    if absent:
        ordered(b'BASEBAND listing=1 causes=1 gw=1 activation=1 rf=1 online=1 data=1',
                b'BASEBAND activation=skipped', b'BASEBAND online=skipped', b'BASEBAND cellular=absent',
                b'BASEBAND stable=1')
        return
    ordered(b'BASEBAND listing=1 causes=1 gw=1 activation=1 rf=1 online=1 data=1',
            b'BASEBAND online=accepted', b'IMSD pdn=up', b'IMSD registration=ok state=registered access=wwan',
            b'PHONE stage=listen', b'BASEBAND stable=1')
    if b'\nMOBILE wlan-ready\n' in report:
        ordered(b'BASEBAND online=accepted', b'BASEBAND data=begin', b'MOBILE profile', b'BASEBAND stable=1')
        return
    ordered(b'BASEBAND online=accepted', b'BASEBAND data=begin', b'MOBILE request',
            b'BASEBAND data=https1 status=0', b'BASEBAND data=https2 status=0', b'BASEBAND stable=1')


def check_sms(text):
    """Check the WMS session independently of the presence of traffic."""
    events = re.findall(r'^PHONE sms=(.*)$', text, re.M)
    require(events[:2] == ['ring', 'ready'] and events[-1:] == ['restored'] and
            text.count('PHONE sms=') == len(events), 'incomplete SMS service')
    boundaries = ('PHONE stage=listen', 'PHONE sms=ring', 'PHONE sms=ready',
                  'PHONE sms=restored', 'BASEBAND stable=1')
    positions = [text.find(event+'\n') for event in boundaries]
    require(min(positions) >= 0 and positions == sorted(positions), 'SMS outside the live radio session')
    sent = received = outgoing = incoming = confirmed = delivered = 0
    pending = False
    for event in events[2:-1]:
        if event == 'submitted' and not pending:
            pending = True
        elif event == 'accepted' and pending:
            pending = False
            sent += 1
        elif event == 'received':
            received += 1
        elif result := re.fullmatch(r'ring-(sent|received) parts=([1-9]|1[0-2])', event):
            count = int(result[2])
            if result[1] == 'sent':
                confirmed += count
                outgoing += 1
            else:
                delivered += count
                incoming += 1
            require(confirmed <= sent and delivered <= received, 'unexpected Ring callback')
        else:
            raise ValueError('unexpected SMS transition or service error')
    require(not pending and sent == confirmed and received == delivered, 'missing SMS result')
    return dict(ready=True, restored=True, accepted_segments=sent, received_segments=received,
                outgoing_callbacks=outgoing, incoming_callbacks=incoming)


DAILY_CALL_STATE = (r'state=(?:unknown|originating|incoming|active|starting|alerting|held|waiting|'
                    r'disconnecting|ended|setup|pre-alerting) '
                    r'mode=(?:unknown|cdma|gsm|umts|lte) type=(?:ip|voice)')


def check_daily_calls(text):
    """Validate any user-initiated outgoing or incoming calls on the daily desktop."""
    pattern = r'^(?:VOICE (?!notifications=|idle=before$).*|PHONE (?:stage=(?:create|answer|release)|audio=.*|volume=[0-5]))$'
    call_lines = re.findall(pattern, text, re.M)
    if not call_lines:
        return 0, 0
    listen = text.find('\nPHONE stage=listen\n')
    stable = text.find('\nBASEBAND stable=1\n')
    require(listen >= 0 and stable > listen, 'call event outside daily voice window')
    window = text[listen + len('\nPHONE stage=listen\n'):stable]
    require(re.findall(pattern, window, re.M) == call_lines, 'call event outside daily voice window')
    outgoing = incoming = 0
    i = 0
    n = len(call_lines)
    while i < n:
        if call_lines[i] == 'PHONE stage=create':
            kind = 'outgoing'
            i += 1
            require(i < n and call_lines[i] == 'VOICE dial=sent', 'missing dial request after create')
            i += 1
            outgoing += 1
            if i < n and re.fullmatch(rf'VOICE rejected=(?:{GW_REJECTION})', call_lines[i]):
                i += 1
                continue
            require(i < n and call_lines[i] == 'VOICE dial=accepted', 'missing dial outcome')
            i += 1
        elif re.fullmatch(r'VOICE state=incoming mode=(?:unknown|cdma|gsm|umts|lte) type=(?:ip|voice)', call_lines[i]):
            kind = 'incoming'
            incoming += 1
            i += 1
        else:
            raise ValueError('unexpected daily call event')
        audio_open = audio_closed = released = hung_up = False
        answer_requested = answer_accepted = active = False
        while i < n:
            line = call_lines[i]
            if state_match := re.fullmatch(rf'VOICE ({DAILY_CALL_STATE})', line):
                is_active = state_match[1].startswith('state=active ')
                if kind == 'incoming' and is_active:
                    require(answer_accepted, 'unanswered incoming call became active')
                if is_active:
                    active = True
                i += 1
            elif (kind == 'incoming' and line == 'PHONE stage=answer' and
                  not answer_requested and not active and not released and not hung_up):
                answer_requested = True
                i += 1
            elif (kind == 'incoming' and line == 'VOICE answer=sent' and
                  answer_requested and not answer_accepted and not active and not released and not hung_up):
                i += 1
                require(i < n and call_lines[i] == 'VOICE answer=accepted', 'daily answer was not accepted')
                answer_accepted = True
                i += 1
            elif line == 'PHONE audio=duplex' and not audio_open:
                require(kind == 'outgoing' or answer_accepted, 'unanswered incoming call audio')
                audio_open = True
                i += 1
            elif (audio_open and not audio_closed and
                  (line in ('PHONE audio=speaker', 'PHONE audio=earpiece', 'PHONE audio=speaker-busy') or
                   re.fullmatch(r'PHONE audio=speaker-failed step=\d+ cause=[a-z-]+', line) or
                   re.fullmatch(r'PHONE volume=[0-5]', line))):
                i += 1
            elif line == 'PHONE stage=release' and not released:
                released = True
                i += 1
            elif line == 'VOICE hangup=sent' and not hung_up:
                hung_up = True
                i += 1
                require(i < n and call_lines[i] == 'VOICE hangup=accepted',
                        'daily hangup was not accepted')
                i += 1
            elif line == 'PHONE audio=closed' and audio_open and not audio_closed:
                audio_closed = True
                i += 1
            elif re.fullmatch(r'VOICE end=(?:no-service|normal|local|busy|no-answer|rejected|capacity|timer|'
                              r'radio|ip-unavailable|ip-timeout|ip-forbidden|ip-other|other)', line):
                i += 1
                require(i < n and call_lines[i] == 'VOICE idle=after', 'missing idle after voice end')
                break
            elif line == 'VOICE idle=after':
                break
            else:
                raise ValueError('unexpected daily call transition')
        require(i < n and call_lines[i] == 'VOICE idle=after', 'unclosed daily call')
        require(audio_open == audio_closed, 'unclosed daily call audio')
        i += 1
    return outgoing, incoming


def check_daily(text):
    result = observation(text, causes=True, gw=True, activation=True, rf=True,
                         online=True, data=True, mobile=True, daily=True)
    managed = '\nMOBILE wlan-ready\n' in text
    wlan = ('MOBILE wlan-ready',) if managed else ('MOBILE wlan-started', 'MOBILE wlan-owner')
    passive = result.get('cellular')
    if passive:
        require(re.findall(r'^MOBILE .+$', text, re.M) == [wlan[0]] and
                not re.search(r'^(?:VOICE |PHONE |SMS |IMSD (?:pdn|registration|link)=|MODEM monitor .*link_down=0)',
                              text, re.M), 'unexpected standby mobile activity')
        if passive == 'absent':
            require(all(result[key].get('state') != 'registered' and result[key].get('ps') != 'attached'
                        for key in ('nas_before', 'nas_late')), 'unexpected no-card registration')
        return dict(baseband=result, mobile=dict(wlan_loaded=True, sim_present=passive != 'absent', libconic=False),
                    ims=dict(registered=False), voice=dict(listening=False))
    check_home(result)
    require(result['endpoints']['voice'].count('2/0') == 1 and
            all(result['endpoints'][k].count('1/0') == 1 for k in ('dpm', 'wda', 'wds')),
            'wrong daily data or voice services')
    require(not re.search(r'^(?:BASEBAND failed|MOBILE (?:fault|pid-file-error)|PHONE (?:error|meter|probe)|'
                          r'IMSD pdn=rejected)', text, re.M), 'daily service fault')
    if managed:
        require(not re.search(r'^MOBILE (?:request|restore-request|libconic|scan|iap|mce|browser|wlan-started|wlan-owner)',
                              text, re.M), 'unexpected daily connection client')
    for event in (*wlan, 'MOBILE profile', 'MOBILE icd2',
                  'IMSD link=up', 'IMSD pdn=up',
                  'IMSD registration=ok state=registered access=wwan',
                  'PHONE stage=listen', 'IMSD pdn=stopped', 'IMSD stopped=1'):
        require(text.count('\n'+event+'\n') == 1, 'missing or duplicated '+event)
    # Optional bounded CallUi exit/respawn events are allowed only after listen.
    ui_pattern = (r'^(?:PHONE ui-exit=(?:normal|error|theme|loader|other|illegal|abort|bus|killed|segv|term|signal)|'
                  r'PHONE diagnostic=18|PHONE stage=ui-(?:restart|ready))$')
    ui_lines = re.findall(ui_pattern, text, re.M)
    if ui_lines:
        listen = text.find('\nPHONE stage=listen\n')
        stable = text.find('\nBASEBAND stable=1\n')
        require(listen >= 0 and stable > listen and
                re.findall(ui_pattern, text[listen + len('\nPHONE stage=listen\n'):stable], re.M) == ui_lines and
                sum(line == 'PHONE stage=ui-restart' for line in ui_lines) <= 5,
                'unexpected CallUi restart outside daily voice window')
    cycle = ['MOBILE dial', 'BASEBAND data=up dns=1 route=1', 'MOBILE connected',
             'BASEBAND data=stopped link_down=1', 'MOBILE disconnected', 'MOBILE deleted']
    if managed:
        cycle[:0] = ['MOBILE create', 'MOBILE apn']
    events = [line for line in text.splitlines() if line in cycle]
    contexts = events.count('MOBILE dial')
    require((managed or contexts > 0) and events == cycle * contexts and
            contexts == text.count('\nBASEBAND data=mux\n') and
            max(0, contexts-1) == text.count('\nBASEBAND data=resume\n'), 'incomplete ICD2 context')
    first = text.partition('\nMOBILE connected\n')[2].partition('BASEBAND data=stopped link_down=1\n')[0]
    require(managed or 'MOBILE libconic' in first.splitlines(), 'first CMNET connection not visible to libconic')
    require(text.count('IMSD pdn=qmap4\n') + text.count('BASEBAND data=qmap4\n') == 1,
            'wrong owner of the shared data format')
    require('MODEM monitor running=1 rmtfs=1 ipa=1 link_down=0' in text and
            'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1' in text.partition('\nBASEBAND stable=1\n')[2],
            'missing daily shared IPA link transitions')
    result['data'] = dict(ipv4=bool(contexts), dns=bool(contexts), https=0 if managed else 2, released=True, contexts=contexts)
    wlan_dns = '\nMOBILE resolver=wlan\n' in text
    require(not wlan_dns or '\nMOBILE wlan-carrier=1\n' in text.partition('\nMOBILE resolver=wlan\n')[0],
            'WLAN resolver without carrier')
    voice = dict(listening=True)
    outgoing, incoming = check_daily_calls(text)
    if outgoing:
        voice['outgoing'] = outgoing
    if incoming:
        voice['incoming'] = incoming
    return dict(baseband=result, mobile=dict(wlan_loaded=True, wlancond_owner=True, libconic=not managed,
                                             wlan_dns=wlan_dns),
                ims=dict(registered=True, wwan=True), voice=voice)


def desktop_origin(data):
    """The early modem clock includes startup. Count from the last poll before the session snapshot."""
    before, marker, _ = data.partition(b'\nUP end=session\n')
    stamps = re.findall(rb'^MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 ms=(\d+)$', before, re.M)
    require(marker and stamps and stamps[0] == b'0', 'missing early modem clock')
    return int(stamps[-1])


def check_live(data, received, samples, *, early_cell=False, activation=False, rf=False, online=False,
               cellular=False, extra_ms=0):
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
    if early_cell:
        require(online and activation and rf and not cellular and 0 <= times[0] <= 3000 and
                times == sorted(times) and times[14] <= 15000 and
                115000 <= times[15] <= 125000 and times[20] <= 150000 and
                195000 <= times[21] <= times[23] <= 215000 and
                215000 <= times[24] <= 225000 and times[24] < samples[-1][0] - samples[0][0],
                'wrong early Cell UI modem coverage')
        return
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


def phone_dispatch(text, *, incoming):
    # Successful response to RequestCallToContact (20), NewCall from the
    # original handler (28) and NewChannels from Ring (29). Ordering between
    # the two buses is not guaranteed. Error categories are never successes.
    diagnostics = re.findall(r'^PHONE diagnostic=([^\n]*)$', text, re.M)
    expected = ['28', '29'] if incoming else ['20', '28', '29']
    if incoming and 'PHONE stage=no-offer\n' in text:
        expected = []
    require(sorted(diagnostics) == expected, 'missing original CallUi or Ring dispatch')
    return re.sub(r'^PHONE diagnostic=(?:20|28|29)\n', '', text, flags=re.M)


def check_incoming(text):
    direct = '\nPHONE stage=direct-answer\n' in text
    if direct:
        require(text.count('\nPHONE stage=deferred\n') == text.count('\nPHONE stage=pickup\n') == 1 and
                text.count('\nPHONE ui-exit=') == text.count('\nPHONE stage=direct-answer\n') == 1 and
                text.find('\nPHONE stage=pickup\n') < text.find('\nPHONE ui-exit=') <
                text.find('\nPHONE stage=direct-answer\n') and '\nPHONE stage=answer\n' not in text,
                'unconfirmed direct answer')
        text = re.sub(r'^PHONE (?:diagnostic=18|stage=detached|ui-exit=(?:normal|error|theme|loader|other|'
                      r'illegal|abort|bus|killed|segv|term|signal))\n', '', text, flags=re.M)
    text = phone_dispatch(text, incoming=True)
    events = re.findall(r'^(?:VOICE|PHONE) (.*)$', text, re.M)
    require(len(events) == text.count('VOICE ') + text.count('PHONE ') and
            events[:1] in (['notifications=enabled'], ['notifications=unavailable']) and
            events[1:8] == ['idle=before', 'stage=bus', 'stage=manager', 'stage=account',
                            'stage=ui', 'stage=interface', 'stage=listen'] and
            '\nCONTACT ' not in text.partition('\nPHONE stage=listen\n')[0], 'wrong incoming call startup')
    if events[8:] == ['stage=no-offer']:
        return dict(listening=True, offered=False, active=False)
    deferred = events[8:9] == ['stage=deferred']
    if deferred:
        del events[8]
    require(re.fullmatch(r'offer=[a-f0-9]{16}', events[8] if len(events) > 8 else '') and
            events[9:10] == ['state=incoming mode=lte type=ip'], 'missing incoming call')
    start = 10 + int(events[10:11] == ['stage=pickup'])
    if deferred:
        require(start == 11 and events[start:start+1] == ['stage=ui-answer'], 'missing operator pickup')
    if start == 11 and events[start:start+1] == ['stage=ui-answer']:
        start += 1
    answer = 'stage=direct-answer' if direct else 'stage=answer'
    require(events[start:start+5] == [answer, 'answer=sent', 'answer=accepted',
                                      'audio=duplex', 'state=active mode=lte type=ip'],
            'no confirmed incoming IP conversation')
    tail = events[start+5:]
    meter = repeat = None
    playback_only = tail[:1] == ['probe=playback']
    if playback_only:
        require(not direct and start == 12 and tail[1:3] == ['stage=cue'] * 2,
                'incomplete playback-only comparison')
        tail = tail[3:]
    elif tail[:1] == ['meter=repeat']:
        require(not direct and start >= 11 and tail[1:3] == ['stage=cue'] * 2 and len(tail) >= 4,
                'missing repeated acoustic cues')
        matched = re.fullmatch(r'repeat=done early=([01]) speech=([01]) late=([01])', tail[3])
        require(matched, 'incomplete repeated acoustic comparison')
        repeat = dict(zip(('early', 'speech', 'late'), (bit == '1' for bit in matched.groups()), strict=True))
        tail = tail[4:]
    elif tail[:1] == ['meter=started']:
        require(start >= 11 and tail[1:2] == ['stage=cue'] and tail[2:3] in
                (['meter=quiet'], ['meter=cue'], ['meter=speech'], ['meter=both']),
                'incomplete acoustic comparison')
        meter = tail[2].split('=')[1]
        tail = tail[3:]
    if tail[:1] == ['stage=release']:
        tail = tail[1:]
    if tail[:1] == ['hangup=sent']:
        require(tail[1:2] == ['hangup=accepted'], 'incoming release not accepted')
        tail = tail[2:]
    for state in ('disconnecting', 'ended'):
        if tail[:1] == ['state='+state+' mode=lte type=ip']:
            tail = tail[1:]
    require(tail in (['audio=closed', 'idle=after'], ['audio=closed', 'end=local', 'idle=after'],
                     ['audio=closed', 'end=normal', 'idle=after']), 'missing incoming release')
    return dict(listening=True, offered=True, active=True, released=True, handset_prepared=True,
                call_ui=not direct, ring=not direct, direct=direct, remote_pickup=start >= 11, meter=meter,
                repeat=repeat, playback_only=playback_only)


def check_phone(text):
    text = phone_dispatch(text, incoming=False)
    events = re.findall(r'^PHONE (.*)$', text, re.M)
    expected = ['stage='+stage for stage in ('bus', 'manager', 'account', 'ui', 'interface', 'request', 'create')]
    require(len(events) == text.count('PHONE ') and events == expected +
            ['audio=duplex', 'stage=release', 'audio=closed'], 'incomplete PR1.3 call or handset route')
    voice = check_voice(text)
    require(voice.get('type') == 'ip' and voice['radio'] == 'lte' and
            text.index('\nVOICE idle=before\n') < text.index('\nPHONE stage=bus\n') <
            text.index('\nPHONE stage=create\n') < text.index('\nVOICE dial=sent\n') <
            text.index('\nPHONE audio=duplex\n') < text.index('\nVOICE state=active mode=lte type=ip\n') <
            text.index('\nPHONE stage=release\n') < text.index('\nVOICE hangup=sent\n') <
            text.index('\nVOICE hangup=accepted\n') < text.index('\nPHONE audio=closed\n') <
            text.index('\nVOICE idle=after\n'), 'wrong PR1.3 call order')
    return dict(voice, ring=True, call_ui=True, handset_prepared=True)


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
        raise ValueError('call ended before conversation without a local hangup')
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
    require(active, 'call did not reach conversation state')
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
