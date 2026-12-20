"""Fixed, offline 7.3.9 runs. Keep the individual diagnostics available."""

PAIRS = {
    'navigation': ('maps', 'drive'),
    'communications': ('phone', 'mail'),
    'subscriptions': ('feeds', 'accounts'),
    'library': ('office', 'video'),
}

GROUPS = {
    'services': ('sync', 'share', 'transfer'),
    'interaction': ('lock', 'launch', 'clock', 'keyboard'),
    **PAIRS,
}


def members(name):
    return GROUPS.get(name, (name,))


def home(name):
    # Office already returns to office_home between the two document views.
    return 'documents_home' if name == 'office' else name + '_home'


def defines(name):
    # A group has one identity and one timeline. Enable the same inspection
    # code and resources as its members, without accepting arbitrary mixes.
    flags = [f'-DPROBE_NAME="{name}"',
             *(f'-DPROBE_{key.upper()}=1' for key in (name, *GROUPS.get(name, ())))]
    if name in PAIRS:
        flags.append(f'-DPROBE_FOLLOW="{PAIRS[name][1]}"')
    return flags
