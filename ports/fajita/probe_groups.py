"""Fixed, offline 7.3.9 runs. Keep the individual diagnostics available."""

PAIRS = {
    'navigation': ('maps', 'drive'),
    'communications': ('phone', 'mail'),
    'subscriptions': ('feeds', 'accounts'),
    'library': ('office', 'video'),
}

CHAINS = {
    **PAIRS,
    'navigation_comms': PAIRS['navigation'] + PAIRS['communications'],
}

GROUPS = {
    'services': ('sync', 'share', 'transfer'),
    'interaction': ('lock', 'launch', 'clock', 'keyboard'),
    **CHAINS,
}


def members(name):
    return GROUPS.get(name, (name,))


def home(name):
    # Office already returns to office_home between the two document views.
    return 'documents_home' if name == 'office' else name + '_home'


# No radio, no station interface. All three use exactly the Lock timeline.
OFFLINE_ICD = ('connectivity', 'wlancond', 'cellular')


def interactions(name):
    # The ICD2 diagnostic observes the original Lock schedule unchanged.
    return ('lock',) if name in OFFLINE_ICD else members(name)


def checks_phone_window(name):
    # History has its own schedule but closes and reopens the same dialer.
    return name == 'history' or 'phone' in interactions(name)


def defines(name):
    # A group has one identity and one timeline. Enable the same inspection
    # code and resources as its members, without accepting arbitrary mixes.
    flags = [f'-DPROBE_NAME="{name}"',
             *(f'-DPROBE_{key.upper()}=1' for key in (name, *GROUPS.get(name, ())))]
    if name in ('wlancond', 'cellular'):
        flags.append('-DPROBE_CONNECTIVITY=1')
    if name in OFFLINE_ICD:
        flags.append('-DPROBE_LOCK=1')
    if name in CHAINS:
        flags.append(f'-DPROBE_FOLLOW="{CHAINS[name][1]}"')
    return flags
