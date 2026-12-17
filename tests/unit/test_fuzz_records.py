import copy
import json
import math
import os
import tempfile
import unittest

from tests.support import fuzz

try:
    from hypothesis import given
    from hypothesis import strategies as st
except ImportError:
    raise unittest.SkipTest(fuzz.SKIP_REASON) from None

from mhfu_meter import link, questsync
from mhfu_meter.store import NOTE_MAX, Store
from tests.support.fuzz_strategies import json_values

wild = st.one_of(
    st.integers(-5, 10**6),
    st.integers(),
    st.floats(),
    st.sampled_from([float("inf"), float("-inf"), float("nan"), 1e300, 10**400, -(10**400), True, False, None, "5"]),
)
wild_values = st.recursive(
    st.one_of(wild, st.text(max_size=8)),
    lambda inner: st.one_of(st.lists(inner, max_size=2), st.dictionaries(st.text(max_size=6), inner, max_size=2)),
    max_leaves=3,
)


def maybe(strategy, base):
    return st.one_of(st.just(base), strategy)


@st.composite
def records(draw):
    span = draw(
        st.one_of(
            st.fixed_dictionaries(dict.fromkeys(("wall0", "wall1", "timer0", "timer1"), wild)),
            st.fixed_dictionaries({k: st.integers(0, 10**9) for k in ("wall0", "wall1", "timer0", "timer1")}),
            wild_values,
        )
    )
    monster = st.one_of(
        st.fixed_dictionaries({"large": wild, "species": wild, "max_hp": wild}),
        st.fixed_dictionaries(
            {"large": st.just(True), "species": st.integers(0, 200), "max_hp": st.integers(0, 10**5)}
        ),
        wild_values,
    )
    player = st.one_of(
        st.fixed_dictionaries({"name": st.one_of(st.text(max_size=40), wild_values), "local": st.booleans()}),
        st.fixed_dictionaries({"label": st.text(max_size=5)}),
        wild_values,
    )
    rec = {
        "id": draw(st.one_of(st.sampled_from(["20260101-120000", "20260101-120000-7", "x/../y", ""]), wild_values)),
        "started": draw(st.one_of(st.just("2026-01-01 12:00"), wild_values)),
        "span": span,
        "monsters": draw(st.one_of(st.lists(monster, max_size=10), wild_values)),
        "players": draw(st.one_of(st.lists(player, max_size=10), wild_values)),
        "sources": draw(st.one_of(st.lists(player, max_size=4), wild_values)),
        "log": draw(
            st.one_of(
                st.fixed_dictionaries(
                    {"hunters": st.one_of(st.dictionaries(st.text(max_size=3), player, max_size=3), wild_values)}
                ),
                wild_values,
            )
        ),
        "link": draw(wild_values),
        "meal": draw(wild_values),
        "partial": draw(st.one_of(st.booleans(), wild_values)),
    }
    for key in list(rec):
        if draw(st.integers(0, 12)) == 0:
            del rec[key]
    return rec


any_record = st.one_of(records(), wild_values)


def finite_nums(span):
    return all(isinstance(span[k], (int, float)) and math.isfinite(span[k]) for k in span)


class Keys(unittest.TestCase):
    @fuzz.budget(250)
    @given(any_record)
    def test_quest_key_and_validity_never_raise(self, rec):
        key = questsync.quest_key(rec)
        questsync.valid_record(rec)
        questsync.is_partial(rec)
        if key is not None:
            self.assertEqual(set(key), {"span", "mons", "names"})
            self.assertTrue(finite_nums(key["span"]))
            self.assertLessEqual(len(key["mons"]), 8)
            self.assertLessEqual(len(key["names"]), 8)
            for m in key["mons"]:
                self.assertTrue(all(type(x) is int for x in m))
            for n in key["names"]:
                self.assertTrue(isinstance(n, str) and 0 < len(n) <= 32)

    @fuzz.budget(150)
    @given(any_record)
    def test_clean_key_accepts_wire_keys(self, wire):
        out = questsync.clean_key(wire)
        if out is not None:
            self.assertEqual(questsync.clean_key(out), out)

    @fuzz.budget(80)
    @given(records(), records(), st.one_of(st.floats(), st.integers(), st.just(10**400)))
    def test_same_quest_returns_a_bool(self, a, b, off):
        ka, kb = questsync.quest_key(a), questsync.quest_key(b)
        if isinstance(off, int) and abs(off) > 10**300:
            off = float(off % 7)
        self.assertIsInstance(questsync.same_quest(ka, kb, off), bool)
        self.assertIsInstance(questsync.same_quest(kb, ka, 0.0), bool)


@st.composite
def valid_peer_records(draw):
    rec = draw(records())
    rec["id"] = draw(st.sampled_from(["20260101-120000", "20260102-130000-7", "bad", 5]))
    rec["players"] = draw(
        st.lists(st.dictionaries(st.sampled_from(["name", "local", "label"]), wild_values, max_size=3), max_size=4)
    )
    rec["started"] = "2026-01-01 12:00"
    return rec


partial_records = st.lists(
    st.builds(
        lambda i, rec, meal: dict(rec, id=f"2026010{i}-110000", partial=True, meal=meal),
        st.integers(1, 5),
        records(),
        st.one_of(st.none(), st.text(max_size=5), st.dictionaries(st.text(max_size=3), st.integers(), max_size=2)),
    ),
    min_size=1,
    max_size=3,
    unique_by=lambda r: r["id"],
)


class Adoption(unittest.TestCase):
    @fuzz.budget(60)
    @given(
        valid_peer_records(),
        partial_records,
        st.one_of(st.none(), st.text(max_size=8)),
        st.one_of(st.none(), st.text(max_size=8)),
        st.one_of(st.none(), st.lists(st.text(max_size=4), max_size=3)),
    )
    def test_adopt_validated_record(self, peer, partials, me, label, peers):
        if not questsync.valid_record(peer):
            return
        before = copy.deepcopy(peer)
        got = questsync.adopt(peer, partials, me, label, peers)
        self.assertEqual(repr(peer), repr(before))
        self.assertNotIn("partial", got)
        self.assertTrue(questsync._ID.match(got["id"]))
        self.assertEqual(got["supersedes"], sorted(p["id"] for p in partials))
        self.assertTrue(got["link"]["from_peer"])
        if peers:
            self.assertEqual(got["link"]["peers"], sorted(peers))
        json.dumps(got)


class StoreFiles(unittest.TestCase):
    def make(self, d, files, meta):
        store = Store(d)
        os.makedirs(store.dir)
        for name, data in files:
            with open(os.path.join(store.dir, name + ".json"), "wb") as f:
                f.write(data)
        if meta is not None:
            with open(store.meta_path, "wb") as f:
                f.write(meta)
        return store

    @fuzz.budget(120)
    @given(
        st.lists(
            st.tuples(
                st.sampled_from(["20260101-120000", "20260102-120000-2", "a.b", "..", "x_y-1"]),
                st.one_of(
                    st.binary(max_size=80),
                    json_values().map(lambda v: json.dumps(v).encode()),
                    st.just(b"[" * 100000),
                    st.builds(lambda i: json.dumps({"id": i, "started": "s"}).encode(), json_values()),
                ),
            ),
            max_size=5,
            unique_by=lambda t: t[0],
        ),
        st.one_of(
            st.none(),
            st.binary(max_size=60),
            json_values().map(lambda v: json.dumps(v).encode()),
            st.just(b"{" * 100000),
        ),
        st.text(max_size=100),
    )
    def test_corrupt_files_never_break_listing(self, files, meta, note):
        with tempfile.TemporaryDirectory() as d:
            store = self.make(d, files, meta)
            rows = store.list(0)
            for row in rows:
                self.assertIsInstance(row["id"], str)
                self.assertIsInstance(row["pinned"], bool)
            for name, _ in files:
                got = store.load(name)
                self.assertTrue(got is None or isinstance(got, dict))
            for row in rows[:2]:
                store.set_note(row["id"], note)
                store.pin(row["id"])
            self.assertLessEqual(max([len(r["note"]) for r in store.list(0)] or [0]), NOTE_MAX)
            store.prune(1)
            store.count()

    @fuzz.budget(150)
    @given(st.text(max_size=40))
    def test_load_rejects_unsafe_ids(self, quest_id):
        with tempfile.TemporaryDirectory() as d:
            store = Store(os.path.join(d, "data"))
            outside = os.path.join(d, "data", "secret.json")
            os.makedirs(store.root, exist_ok=True)
            with open(outside, "w") as f:
                json.dump({"id": "secret"}, f)
            got = store.load(quest_id)
            self.assertIsNone(got)
            self.assertFalse(store._exists(quest_id))

    @fuzz.budget(100)
    @given(
        st.dictionaries(st.text(max_size=8), json_values(), max_size=5), st.sampled_from(["20260101-120000", "a-b_c.d"])
    )
    def test_save_load_round_trip(self, extra, rid):
        with tempfile.TemporaryDirectory() as d:
            store = Store(d)
            rec = dict(extra, id=rid)
            saved = store.save(rec)
            self.assertEqual(store.load(saved), rec)
            second = store.save(dict(extra, id=rid))
            self.assertNotEqual(saved, second)
            self.assertEqual(store.count(), 2)


class Wire(unittest.TestCase):
    @fuzz.budget(100)
    @given(any_record)
    def test_records_survive_the_wire_codec(self, rec):
        try:
            body = link.pack_json_z(rec)
        except (ValueError, TypeError):
            return
        got = link.unpack_json_z(body)
        questsync.valid_record(got)
        questsync.quest_key(got)


if __name__ == "__main__":
    unittest.main()
