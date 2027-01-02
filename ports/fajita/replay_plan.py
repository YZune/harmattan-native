"""Ordered offline 7.3.9 RAM cases shared by the checklist and batch tools."""

import probe_groups

VERSION = 4
STAGES = ('quick', 'graphics', 'core', 'full', 'targeted')

# V2 moved three cases ahead of the Desktop block. V3 keeps the order
# and changes the core RAM root. V4 moves the targeted game to OverlayFS.
_FIRST = ('appgl', 'motion', 'raster', 'retina', 'interaction', 'navigation_comms',
          'services', 'subscriptions', 'library', 'settings')
_DESKTOP = ('desktop',) * 4
_LATE = ('apps', 'wallpaper', 'history')
_LAST = ('search', 'maps_clean', 'drive_clean', 'feedback', 'density')
ORDERS = {1: _FIRST + _DESKTOP + _LATE + _LAST,
          2: _FIRST + _LATE + _DESKTOP + _LAST}
ORDERS[4] = ORDERS[3] = ORDERS[2]

# Starting points for the affected original clients. These never certify
# coverage of first use, failure recovery, hardware or a new activation path.
IMPACTS = {
    'session': ('desktop', 'interaction', 'apps'),
    'mapper': ('desktop', 'apps'),
    'tracker': ('desktop', 'apps', 'search'),
    'contacts': ('desktop', 'history'),
    'phone': ('desktop', 'history', 'navigation_comms'),
    'player': ('apps',),
    'media': ('media', 'apps'),
    'local-actions': ('local_actions', 'desktop', 'history'),
    'keyboard': ('desktop', 'interaction', 'apps'),
    'settings': ('settings', 'wallpaper'),
    'window-handoff': ('apps', 'wallpaper', 'history'),
    'status-menu': ('motion', 'desktop'),
}

# Paired return seconds on 31 December 2026. Four Desktop samples totaled
# 925 seconds. Estimates are informational and never set a timeout.
SECONDS = dict(appgl=92, motion=230, raster=97, retina=97, interaction=146,
               navigation_comms=191, services=144, subscriptions=166, library=166,
               settings=249, desktop=925/4, apps=229, wallpaper=92, history=158,
               search=188, maps_clean=117, drive_clean=113, feedback=80, density=93, power=195)


def overlay_replays(version=VERSION):
    from retail_ui import CORE_REPLAYS, OVERLAY_REPLAYS
    if version < 3:
        return frozenset()
    return CORE_REPLAYS if version == 3 else OVERLAY_REPLAYS


def estimate(cases, *, version=VERSION):
    missing = [name for name in cases if name not in SECONDS]
    # The trimmed 345-page layer took about 38 seconds on the paired panel.
    # The separate OverlayFS Power run returned in 227 seconds, including
    # the USB envelope and retail layer. Keep older plans on their own times.
    overlay = overlay_replays(version)
    transfer = 38 * sum(k in overlay for k in cases)
    seconds = SECONDS | {'power': 227} if version >= 3 else SECONDS
    return dict(estimated_device_seconds=None if missing else round(sum(seconds[k] for k in cases) + transfer),
                unmeasured_cases=missing)


def add_selection(parser):
    parser.add_argument('--cases', nargs='+', metavar='CASE', action='extend',
                        help='ordered offline RAM cases for targeted checks')
    parser.add_argument('--impact', nargs='+', choices=IMPACTS, action='extend',
                        help='suggested consumer cases for a targeted check, before explicit additions')


def replay_cases(through='full', *, cases=None, impact=None, version=VERSION):
    from retail_ui import CORE_REPLAYS, REPLAY_739
    if type(version) is not int or version not in ORDERS:
        raise ValueError('unknown replay checklist version')
    if through == 'targeted':
        if version == 1 or not (cases or impact):
            raise ValueError('targeted requires --cases or --impact on a versioned plan')
        for values in (cases, impact):
            if values is not None and (not isinstance(values, (list, tuple)) or
                                       not all(isinstance(v, str) for v in values)):
                raise ValueError('invalid targeted selection')
        selected = []
        for area in impact or ():
            if area not in IMPACTS:
                raise ValueError('unknown impact area')
            selected.extend(IMPACTS[area])
        for case in cases or ():
            if case not in REPLAY_739 or case == 'camera':
                raise ValueError('expected an ordinary offline RAM case, use separate Power, camera or layer checks')
            selected.append(case)
        return tuple(dict.fromkeys(selected))
    if cases is not None or impact is not None:
        raise ValueError('--cases and --impact require the targeted stage')
    order = ORDERS[version]
    if through == 'core':
        return tuple(case for case in order if case in CORE_REPLAYS)
    if through in ('quick', 'graphics', 'full'):
        return order[:{'quick': 2, 'graphics': 4, 'full': len(order)}[through]]
    raise ValueError('unknown replay stage')


def topics(cases):
    return list(dict.fromkeys(topic for case in cases for topic in probe_groups.members(case)))
