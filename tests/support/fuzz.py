import os
import tempfile
import unittest
from datetime import timedelta
from typing import Any

from tests.support.slow import ENABLED

try:
    import hypothesis
except ImportError:
    AVAILABLE = False
    hypothesis = None
else:
    AVAILABLE = True
    from hypothesis import configuration

    configuration.set_hypothesis_home_dir(os.path.join(tempfile.gettempdir(), "mhfu-hypothesis"))

SKIP_REASON = "hypothesis is not installed (pip install -e .[dev])"
SLOW_SCALE = 10
DEADLINE_MS = 3000


def scale() -> int:
    raw = os.environ.get("MHFU_FUZZ_SCALE", "")
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return SLOW_SCALE if ENABLED else 1


def require() -> None:
    if not AVAILABLE:
        raise unittest.SkipTest(SKIP_REASON)


def budget(examples: int, deadline_ms: int = DEADLINE_MS) -> Any:
    require()
    return hypothesis.settings(
        max_examples=examples * scale(),
        derandomize=True,
        database=None,
        deadline=timedelta(milliseconds=deadline_ms),
        suppress_health_check=list(hypothesis.HealthCheck),
        print_blob=True,
    )
