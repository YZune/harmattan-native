"""Fixed, offline 7.3.9 runs. Keep the individual diagnostics available."""

GROUPS = {
    'services': ('sync', 'share', 'transfer'),
    'interaction': ('lock', 'launch', 'clock', 'keyboard'),
}


def members(name):
    return GROUPS.get(name, (name,))


def defines(name):
    # A group has one identity and one timeline. Enable the same inspection
    # code and resources as its members, without accepting arbitrary mixes.
    return [f'-DPROBE_NAME="{name}"',
            *(f'-DPROBE_{key.upper()}=1' for key in (name, *GROUPS.get(name, ())))]
