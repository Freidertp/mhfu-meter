import importlib
import io
import json
import re
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace

from hypothesis import given
from hypothesis import strategies as st

from mhfu_meter import version as V
from mhfu_meter.update import controller as C
from mhfu_meter.update import github as G
from mhfu_meter.update import install as I
from tests.unit.test_update import make_build, make_release_folder, release_json
from tools import check_version as CV
from tools import release_notes as RN

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = "# Changelog\n\n## [1.0.1] - build 26\n\n### Fixed\n\n- A fix.\n\n## [1.0.0] - build 25\n\n- First.\n\n## [24]\n\n- Old.\n"

parts = st.integers(min_value=0, max_value=999_999_999)
builds = st.integers(min_value=1, max_value=999_999_999)


class TestSemver(unittest.TestCase):
    def test_parse_semver(self):
        self.assertEqual(V.parse_semver("1.0.0"), (1, 0, 0))
        self.assertEqual(V.parse_semver("10.20.30"), (10, 20, 30))
        for bad in ("1.0", "1.2.3.4", "01.0.0", "1.00.0", "v1.0.0", "1.0.0-rc.1", "1.0.0+5", " 1.0.0", "1.0.0\n", "24"):
            self.assertIsNone(V.parse_semver(bad), repr(bad))
        for bad in (None, 1, (1, 0, 0), b"1.0.0", "1.0.1234567890"):
            self.assertIsNone(V.parse_semver(bad), repr(bad))

    def test_ordering_is_numeric(self):
        self.assertLess(V.parse_semver("1.9.0"), V.parse_semver("1.10.0"))
        self.assertLess(V.parse_semver("1.0.9"), V.parse_semver("2.0.0"))

    def test_release_title(self):
        self.assertEqual(V.release_title("1.0.0", 25), "MHFU Meter 1.0.0 (build 25)")

    def test_parse_title(self):
        self.assertEqual(V.parse_title("MHFU Meter 1.0.0 (build 25)"), ("1.0.0", 25))
        self.assertEqual(V.parse_title("mhfu meter  2.3.4  ( build 99 )"), ("2.3.4", 99))
        self.assertEqual(V.parse_title("Notes\n\nMHFU Meter 1.2.3 (build 30). Commit abc."), ("1.2.3", 30))
        for bad in ("v24", "MHFU Meter 1.0 (build 25)", "MHFU Meter 1.0.0", "MHFU Meter 1.0.0 (build 0)", "", None, 25):
            self.assertIsNone(V.parse_title(bad), repr(bad))

    def test_parse_title_ignores_text_past_the_limit(self):
        self.assertIsNone(V.parse_title("x" * (1 << 16) + "MHFU Meter 1.0.0 (build 25)"))

    def test_release_semver_needs_the_same_build(self):
        self.assertEqual(V.release_semver(25, "MHFU Meter 1.0.0 (build 25)"), "1.0.0")
        self.assertIsNone(V.release_semver(26, "MHFU Meter 1.0.0 (build 25)"))
        self.assertEqual(V.release_semver(26, "v26", "Fix.\n\nMHFU Meter 1.0.1 (build 26). Commit x."), "1.0.1")
        self.assertIsNone(V.release_semver(26, None, {"x": 1}))

    def test_labels(self):
        self.assertEqual(V.label_of("1.0.1", 26), "1.0.1")
        self.assertEqual(V.label_of(None, 26), "build 26")
        self.assertEqual(V.label_of("junk", 26), "build 26")
        self.assertEqual(V.label_of(None, None), "dev")
        self.assertEqual(V.long_label("1.0.1", 26), "1.0.1 (build 26)")
        self.assertEqual(V.long_label("build 26", 26), "build 26")
        self.assertEqual(V.long_label(None, 26), "build 26")

    @given(parts, parts, parts, builds)
    def test_title_round_trip(self, major, minor, patch, build):
        semver = f"{major}.{minor}.{patch}"
        self.assertEqual(V.parse_semver(semver), (major, minor, patch))
        self.assertEqual(V.parse_title(V.release_title(semver, build)), (semver, build))
        self.assertEqual(V.release_semver(build, V.release_title(semver, build)), semver)

    @given(st.text(max_size=200))
    def test_parse_title_never_raises(self, text):
        found = V.parse_title(text)
        if found is not None:
            self.assertIsNotNone(V.parse_semver(found[0]))
            self.assertGreater(found[1], 0)


class TestBakedVersion(unittest.TestCase):
    def baked(self, **values):
        fake = types.ModuleType("mhfu_meter._version")
        for k, v in values.items():
            setattr(fake, k, v)
        saved = sys.modules.get("mhfu_meter._version")
        sys.modules["mhfu_meter._version"] = fake
        try:
            mod = importlib.reload(V)
            return mod.BUILD, mod.VERSION, mod.TAG, mod.LABEL
        finally:
            if saved is None:
                del sys.modules["mhfu_meter._version"]
            else:
                sys.modules["mhfu_meter._version"] = saved
            importlib.reload(V)

    def test_build_and_version(self):
        self.assertEqual(self.baked(BUILD=25, VERSION="1.0.0"), (25, "1.0.0", "v25", "1.0.0"))

    def test_build_only_keeps_the_tag(self):
        self.assertEqual(self.baked(BUILD=24), (24, None, "v24", "v24"))

    def test_bad_version_is_ignored(self):
        self.assertEqual(self.baked(BUILD=25, VERSION="1.0"), (25, None, "v25", "v25"))
        self.assertEqual(self.baked(BUILD=25, VERSION=100), (25, None, "v25", "v25"))

    def test_version_without_build_is_dev(self):
        self.assertEqual(self.baked(VERSION="1.0.0"), (None, None, "dev", "dev"))


class TestReleaseTags(unittest.TestCase):
    def test_only_v_integer_tags_are_releases(self):
        self.assertEqual(G.parse_release(release_json(tag="v25")).build, 25)
        for tag in ("1.0.0", "v1.0.0", "v1.0.0+25", "1.0.0+25", "v25-1.0.0", "MHFU Meter 1.0.0 (build 25)", "25"):
            with self.assertRaises(G.UpdateError, msg=tag):
                G.parse_release(release_json(tag=tag))

    def test_tag_pattern_is_unchanged(self):
        self.assertEqual(V._TAG_RE.pattern, r"v([1-9][0-9]{0,8})")

    @given(builds)
    def test_workflow_tags_parse(self, build):
        self.assertEqual(V.parse_tag(V.tag_of(build)), build)
        self.assertEqual(V.parse_tag(CV.Result("1.0.0", build).tag), build)

    def test_workflow_keeps_v_build_tags(self):
        text = (ROOT / ".github" / "workflows" / "windows-build.yml").read_text(encoding="utf-8")
        self.assertIn("TAG: v${{ needs.build.outputs.build_number }}", text)
        self.assertIn('gh release create "$TAG"', text)
        self.assertEqual(len(re.findall(r"gh release create", text)), 1)


class TestReleaseSemver(unittest.TestCase):
    def test_title_gives_the_semver(self):
        rel = G.parse_release(release_json(tag="v26", name="MHFU Meter 1.0.1 (build 26)"))
        self.assertEqual((rel.build, rel.semver, rel.label), (26, "1.0.1", "1.0.1"))

    def test_notes_give_the_semver_when_the_title_does_not(self):
        rel = G.parse_release(
            release_json(tag="v26", name="v26", body="Fix.\n\nMHFU Meter 1.0.1 (build 26). Commit a.")
        )
        self.assertEqual(rel.semver, "1.0.1")

    def test_old_release_falls_back_to_build(self):
        rel = G.parse_release(release_json(tag="v24", name="v24", body="Windows build v24."))
        self.assertEqual((rel.semver, rel.label), (None, "build 24"))

    def test_mismatched_build_is_ignored(self):
        rel = G.parse_release(release_json(tag="v27", name="MHFU Meter 1.0.1 (build 26)"))
        self.assertEqual((rel.build, rel.label), (27, "build 27"))

    def test_odd_title_types(self):
        for name in (None, 5, ["MHFU Meter 1.0.1 (build 26)"], {"a": 1}):
            rel = G.parse_release(release_json(tag="v26", name=name, body=name))
            self.assertEqual(rel.label, "build 26")


class TestOfferLabel(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)

    def updater(self, name):
        rel = make_release_folder(self.tmp / "rel", 26)
        doc = (rel / "release.json").read_text()
        if name is not None:
            d = json.loads(doc)
            d["name"] = name
            (rel / "release.json").write_text(json.dumps(d))
        return C.Updater(
            SimpleNamespace(token=""),
            current=24,
            install=make_build(self.tmp / "install", "v24"),
            dirs=I.Dirs(local=self.tmp / "local"),
            client=C.DirClient(rel),
            spawn_fn=lambda exe, args=(), cwd=None: 1,
        )

    def test_semver_label(self):
        up = self.updater("MHFU Meter 1.0.1 (build 26)")
        self.assertTrue(up.check_once())
        self.assertEqual(up.offer_label("village"), ("1.0.1", 26))
        self.assertEqual(up.offer_tag("village"), "v26")
        self.assertIsNone(up.offer_label("quest"))

    def test_fallback_label(self):
        up = self.updater(None)
        self.assertTrue(up.check_once())
        self.assertEqual(up.offer_label("village"), ("build 26", 26))

    def test_nothing_offered(self):
        up = self.updater("MHFU Meter 1.0.1 (build 26)")
        self.assertIsNone(up.offer_label("village"))
        up.check_once()
        up.later()
        self.assertIsNone(up.offer_label("village"))


class TestCheckVersion(unittest.TestCase):
    def test_first_semver_release_after_build_tags(self):
        r = CV.check("1.0.0", 25, CHANGELOG, ["v24\n\nOld notes."])
        self.assertTrue(r.ok, r.errors)
        self.assertEqual((r.tag, r.title), ("v25", "MHFU Meter 1.0.0 (build 25)"))
        self.assertEqual(r.warnings, [])

    def test_no_previous_release(self):
        self.assertTrue(CV.check("1.0.0", 25, CHANGELOG).ok)

    def test_invalid_semver(self):
        for bad in ("24", "1.0", "1.0.0-rc.1", "v1.0.0", "", "01.0.0"):
            r = CV.check(bad, 25, CHANGELOG)
            self.assertFalse(r.ok, bad)
            self.assertIn("MAJOR.MINOR.PATCH", r.errors[0])

    def test_part_too_big_for_windows(self):
        r = CV.check("1.65536.0", 25, "## [1.65536.0]\n")
        self.assertFalse(r.ok)
        self.assertTrue(CV.check("1.65535.0", 25, "## [1.65535.0]\n").ok)

    def test_must_increase(self):
        prev = ["MHFU Meter 1.0.0 (build 25)"]
        self.assertTrue(CV.check("1.0.1", 26, CHANGELOG, prev).ok)
        for same_or_lower in ("1.0.0", "0.9.9"):
            changelog = f"## [{same_or_lower}]\n"
            r = CV.check(same_or_lower, 26, changelog, prev)
            self.assertFalse(r.ok, same_or_lower)
            self.assertIn("greater than", r.errors[0])

    def test_rerun_of_the_same_build(self):
        prev = ["MHFU Meter 1.0.1 (build 26)"]
        self.assertTrue(CV.check("1.0.1", 26, CHANGELOG, prev).ok)
        r = CV.check("1.0.0", 26, CHANGELOG, prev)
        self.assertFalse(r.ok)
        self.assertIn("already released", r.errors[0])

    def test_latest_release_newer_than_this_build(self):
        r = CV.check("1.0.1", 26, CHANGELOG, ["MHFU Meter 1.0.0 (build 27)"])
        self.assertFalse(r.ok)

    def test_previous_from_notes(self):
        prev = ["v25", "Notes.\n\nMHFU Meter 1.0.0 (build 25). Commit abc. SHA-256: x"]
        self.assertFalse(CV.check("1.0.0", 26, CHANGELOG, prev).ok)

    def test_changelog_section_required(self):
        r = CV.check("1.1.0", 27, CHANGELOG)
        self.assertFalse(r.ok)
        self.assertIn("## [1.1.0]", r.errors[0])

    def test_changelog_heading_without_build(self):
        self.assertTrue(CV.check("1.1.0", 27, "## [1.1.0]\n\n- x\n").ok)

    def test_changelog_build_mismatch_warns(self):
        r = CV.check("1.0.1", 27, CHANGELOG)
        self.assertTrue(r.ok)
        self.assertIn("build 26", r.warnings[0])

    def test_heading_must_match_exactly(self):
        self.assertFalse(CV.check("1.0.0", 25, "## [1.0.0x]\n").ok)
        self.assertFalse(CV.check("1.0.0", 25, "### [1.0.0]\n").ok)

    def test_read_version(self):
        self.assertEqual(CV.read_version('[project]\nversion = "1.2.3"\n'), "1.2.3")
        self.assertEqual(CV.read_version("[project]\nversion = 3\n"), "")
        self.assertEqual(CV.read_version("[tool.x]\n"), "")

    def test_repository_version_is_released_semver(self):
        version = CV.read_version((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIsNotNone(V.parse_semver(version))
        self.assertTrue(CV.check(version, 10_000, (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")).ok)

    def run_main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = CV.main(args)
        return code, out.getvalue(), err.getvalue()

    def files(self, version="1.0.1", previous="MHFU Meter 1.0.0 (build 25)\n\nNotes"):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        d = Path(td.name)
        (d / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
        (d / "CHANGELOG.md").write_text(CHANGELOG)
        (d / "prev.txt").write_text(previous)
        return d

    def test_main_writes_outputs(self):
        d = self.files()
        args = ["--build", "26", "--pyproject", str(d / "pyproject.toml"), "--changelog", str(d / "CHANGELOG.md")]
        code, out, err = self.run_main([*args, "--previous-file", str(d / "prev.txt"), "--output", str(d / "out")])
        self.assertEqual(code, 0, err)
        expected = "version=1.0.1\ntag=v26\ntitle=MHFU Meter 1.0.1 (build 26)\n"
        self.assertEqual(out, expected)
        self.assertEqual((d / "out").read_text(), expected)

    def test_main_fails_without_increase(self):
        d = self.files(version="1.0.0")
        args = ["--build", "26", "--pyproject", str(d / "pyproject.toml"), "--changelog", str(d / "CHANGELOG.md")]
        code, out, err = self.run_main([*args, "--previous-file", str(d / "prev.txt"), "--output", str(d / "out")])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("greater than", err)
        self.assertFalse((d / "out").exists())

    def test_main_missing_previous_file_is_no_previous(self):
        d = self.files()
        args = ["--build", "26", "--pyproject", str(d / "pyproject.toml"), "--changelog", str(d / "CHANGELOG.md")]
        code, _out, err = self.run_main([*args, "--previous-file", str(d / "missing.txt")])
        self.assertEqual(code, 0, err)

    def test_main_bad_pyproject(self):
        d = self.files()
        (d / "pyproject.toml").write_text("[project\n")
        code, _out, err = self.run_main(["--build", "26", "--pyproject", str(d / "pyproject.toml")])
        self.assertEqual(code, 1)
        self.assertIn("error", err)


class TestReleaseNotes(unittest.TestCase):
    def test_semver_section(self):
        notes = RN.build_notes(CHANGELOG, "1.0.1", 26, "abc  mhfu-meter-windows.zip", "0123456789")
        self.assertTrue(notes.startswith("### Fixed\n\n- A fix."))
        self.assertNotIn("First.", notes)
        self.assertIn("MHFU Meter 1.0.1 (build 26). Commit 0123456. SHA-256: abc  mhfu-meter-windows.zip", notes)

    def test_notes_carry_a_parsable_title(self):
        notes = RN.build_notes(CHANGELOG, "1.0.1", 26, "x", "")
        self.assertEqual(V.release_semver(26, notes), "1.0.1")
        self.assertEqual(CV.previous_release([notes]), ("1.0.1", 26))

    def test_old_numeric_section_still_extracts(self):
        self.assertEqual(RN.extract_section(CHANGELOG, "24"), "- Old.")
        self.assertEqual(RN.extract_section(CHANGELOG, 24), "- Old.")

    def test_missing_section_falls_back(self):
        notes = RN.build_notes(CHANGELOG, "9.9.9", 40, "x", "")
        self.assertTrue(notes.startswith("MHFU Meter 9.9.9 (build 40).\n\n"))

    def test_repository_changelog_has_the_current_version(self):
        version = CV.read_version((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertTrue(RN.extract_section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version))

    def test_main(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "CHANGELOG.md"
            path.write_text(CHANGELOG)
            with redirect_stdout(out):
                RN.main(["1.0.0", "--build", "25", "--changelog", str(path), "--sha256", "s", "--commit", "c0ffee1"])
        self.assertEqual(out.getvalue(), "- First.\n\nMHFU Meter 1.0.0 (build 25). Commit c0ffee1. SHA-256: s\n")


if __name__ == "__main__":
    unittest.main()
