"""Give synthetic phone records the same path policy as real evidence."""
from pathlib import Path
import tempfile


def evidence_directory():
    # The entire source export and TMPDIR may be in a managed scratch run.
    # Use a private sibling for these small, test-owned fixtures only.
    base = Path(tempfile.gettempdir()).resolve()
    for parent in (base, *base.parents):
        if parent.name.startswith('.harmattan-work-'):
            base = parent.parent
    return tempfile.TemporaryDirectory(dir=base, prefix='paired-fixture-')


def configured_overlay(wire, *, daily=False):
    """Bind synthetic layer data to the current RAM policy and original filesystem identity."""
    from image import sha
    import packages
    import pr13_layer
    from tools.host import retail_layer
    layer = dict(retail_sha256=pr13_layer.PIN, bytes=len(wire), sha256=sha(wire), plan_sha256='a'*64,
                 raw_bytes=retail_layer.SIZE, page_bytes=retail_layer.PAGE, nonempty_page_bytes=retail_layer.PAGE)
    policy = pr13_layer.overlay_counts(daily=daily, lifecycle=daily) | dict(
        boot_files=1, offline=not daily, excluded_games=[], overlay_module_sha256=packages.OVERLAY_SHA256)
    if daily:
        policy['lifecycle'] = 1
    return dict(kernel_release=pr13_layer.linux739.RELEASE, retail_sha256=pr13_layer.PIN,
                upstart='networks', pr13_setup='configured', feedback=True, pr13_layer=layer, pr13_overlay=policy)
