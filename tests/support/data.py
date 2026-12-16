import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CAPTURES = os.path.join(ROOT, "captures")
RECORDINGS = os.path.join(ROOT, "recordings")
HITLOG_CAPTURE = os.path.join(CAPTURES, "hitlog-2p-cephadrome-part1.jsonl")
HAVE_CAP = os.path.exists(HITLOG_CAPTURE)
SKIP_CAP = unittest.skipUnless(HAVE_CAP, "local capture data not present")
