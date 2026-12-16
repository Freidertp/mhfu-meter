import os
import unittest

ENABLED = os.environ.get("MHFU_SLOW") == "1"

slow = unittest.skipUnless(ENABLED, "slow test: set MHFU_SLOW=1")
