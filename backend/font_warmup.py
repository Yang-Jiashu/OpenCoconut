"""Populate the engine's own font cache without reading a user's project."""
import os
import subprocess
import tempfile
import threading
from pathlib import Path

from .paths import engine_path

_SAMPLE = br"""\documentclass{article}
\begin{document}
\font\coconutText=cmr10 \font\coconutHeading=cmr12 \font\coconutTitle=cmr17
{\coconutText X} {\coconutHeading X} {\coconutTitle X}
$x^2+\sum_{i=1}^{n} x_i$
\end{document}
"""


def warm():
    """Let Tectonic resolve its own bundle, formats and font versions."""
    try:
        engine = engine_path().resolve()
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / 'fonts.tex'
            source.write_bytes(_SAMPLE)
            subprocess.run([str(engine), '--untrusted', '-r', '0', '--', source.name],
                           cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60, check=True)
            return True
    except (OSError, subprocess.SubprocessError):
        # Offline, incomplete install or a slow mirror. The actual build can retry.
        return False


def start(*, setup=False):
    if os.getenv('OPENCOCONUT_PREWARM') == '0':
        return
    if setup:
        warm()
    else:
        threading.Thread(target=warm, name='font-warmup', daemon=True).start()
