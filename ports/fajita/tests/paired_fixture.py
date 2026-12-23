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
