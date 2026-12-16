from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from .config import CONFIG_PATH, load_config

if TYPE_CHECKING:
    from .config import Config
    from .engine import Engine


def _engine(args: argparse.Namespace) -> Any:
    if args.demo:
        try:
            from mhfu_meter.demo import DemoEngine
        except ImportError as e:
            sys.exit(f"demo mode unavailable (mhfu_meter/demo.py missing?): {e}")
        return DemoEngine()
    from .link import make_engine

    return make_engine(load_config())


def _fmt_time(s: float | None) -> str:
    s = int(s or 0)
    return f"{s // 60}:{s % 60:02d}"


def cmd_history(args: argparse.Namespace) -> int:
    rows = _store_engine().history(args.n)
    if not rows:
        print("no saved quests")
        return 0
    print(f"{'id':<18}{'target':<22}{'time':>7}  {'outcome':<8}{'carts':>5}  players")
    for r in rows:
        pl = ", ".join(f"{p['label']} {p['damage']} ({p['pct']:.0f}%)" for p in r.get("players", []))
        pl += ("  [pinned]" if r.get("pinned") else "") + (f'  "{r["note"]}"' if r.get("note") else "")
        print(
            f"{r['id']:<18}{', '.join(r.get('targets', []))[:21]:<22}{_fmt_time(r.get('duration_s')):>7}  "
            f"{('partial' if r.get('partial') else str(r.get('outcome'))):<8}{r.get('carts', 0):>5}  {pl}"
        )
    return 0


def _store_engine() -> Engine:
    from .engine import Engine

    return Engine(load_config())


def cmd_delete(args: argparse.Namespace) -> int:
    eng = _store_engine()
    if not eng.delete_quest(args.id):
        print(f"quest {args.id!r} not found", file=sys.stderr)
        return 1
    print(f"moved {args.id} to {eng.store.trash}")
    return 0


def cmd_pin(args: argparse.Namespace) -> int:
    pinned = args.cmd == "pin"
    if not _store_engine().pin_quest(args.id, pinned):
        print(f"quest {args.id!r} not found", file=sys.stderr)
        return 1
    print(("pinned " if pinned else "unpinned ") + args.id)
    return 0


def cmd_note(args: argparse.Namespace) -> int:
    if not _store_engine().note_quest(args.id, args.text):
        print(f"quest {args.id!r} not found", file=sys.stderr)
        return 1
    return 0


def cmd_prune(args: argparse.Namespace) -> int:
    eng = _store_engine()
    mx = eng.cfg.max_quests
    n = eng.prune_quests()
    print(f"moved {n} old quest(s) to trash (max_quests = {mx or 'unlimited'})")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    rec = _store_engine().load_quest(args.id)
    if not rec:
        print(f"quest {args.id!r} not found", file=sys.stderr)
        return 1
    print(
        f"{rec['id']}  {rec.get('started')}  {', '.join(rec.get('targets', []))}  "
        f"{_fmt_time(rec.get('duration_s'))}  {rec.get('outcome')}  carts {rec.get('carts')}"
    )
    print(f"{'Source':<12}{'Damage':>8}{'%':>7}{'DPS':>8}{'Hits':>6}{'Max':>6}{'Avg':>7}{'Crits':>6}")
    for s in rec.get("sources", []):
        print(
            f"{s['label']:<12}{s['damage']:>8}{s['pct']:>7.1f}{s['dps']:>8.1f}{s['hits']:>6}"
            f"{s['max_hit']:>6}{s['avg_hit']:>7.1f}{s.get('crits', 0):>6}"
        )
    hits = [h for h in rec.get("hits", []) if not h.get("pre")]
    print(f"{len(hits)} hits; last 10:")
    for h in hits[-10:]:
        print(f"  {_fmt_time(h['t'])} {h['label']:<10}{h['dmg']:>5} raw {h['raw']} {h['monster']}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    eng = _store_engine()
    want = args.species.lower()
    runs = [r for r in eng.history(0) if any(want in t.lower() for t in r.get("targets", []))]
    if not runs:
        print(f"no saved quests against {args.species!r}")
        return 1
    labels = sorted({p["label"] for r in runs for p in r.get("players", [])})
    print(f"{'id':<18}{'time':>7} {'outcome':<8}{'carts':>5}" + "".join(f"{label:>14}" for label in labels))
    for r in runs:
        by = {p["label"]: p for p in r.get("players", [])}
        cells = "".join(
            f"{(str(by[label]['damage']) + ' ' + format(by[label]['dps'], '.1f') + '/s') if label in by else '-':>14}"
            for label in labels
        )
        print(
            f"{r['id']:<18}{_fmt_time(r.get('duration_s')):>7} {('partial' if r.get('partial') else str(r.get('outcome'))):<8}{r.get('carts', 0):>5}{cells}"
        )
    clears = [r["duration_s"] for r in runs if r.get("outcome") == "clear" and not r.get("partial")]
    if clears:
        print(f"best clear {_fmt_time(min(clears))} over {len(clears)} clear(s)")
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    from .engine import Poller

    poller = Poller()
    prev = None
    n = 0
    off = None
    t_end = time.monotonic() + args.seconds if args.seconds else None
    try:
        with contextlib.suppress(KeyboardInterrupt), open(args.file, "w") as f:
            while t_end is None or time.monotonic() < t_end:
                s = poller.poll()
                if s is None:
                    if poller.status != off:
                        off = poller.status
                        f.write(json.dumps({"offline": off, "t": time.monotonic()}) + "\n")
                        prev = None
                else:
                    off = None
                    k = s.key()
                    if k != prev:
                        f.write(json.dumps(s.to_dict()) + "\n")
                        f.flush()
                        n += 1
                        prev = k
                time.sleep(0.004)
    finally:
        poller.close()
    print(f"{n} samples written to {args.file}", file=sys.stderr)
    return 0


def cmd_extract_icons(args: argparse.Namespace) -> int:
    from . import isoicons

    ok, msg = isoicons.extract(args.iso, force=True)
    print(msg, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def replay_file(path: str, config: Config | None = None) -> dict[str, Any]:
    from .model import Sample
    from .tracker import Tracker

    tr = Tracker(config or load_config())
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            if "offline" in d:
                tr.set_offline(d["offline"], d.get("t"))
            else:
                tr.feed(Sample.from_dict(d))
    return tr.snapshot()


def cmd_replay(args: argparse.Namespace) -> int:
    print(json.dumps(replay_file(args.file), indent=2))
    return 0


def _run_live(args: argparse.Namespace, view: str) -> int:
    cfg = load_config()
    vis = None
    eng = _engine(args)
    if view == "auto":
        from .visibility import Visibility

        if cfg.auto_show:
            store = getattr(eng, "store", None)
            checked_at = -1e9
            cached = False

            def has_history() -> bool:
                nonlocal checked_at, cached
                now = time.monotonic()
                if now - checked_at > 2.0:
                    checked_at = now
                    cached = bool(store.count()) if store is not None else False
                return cached

            vis = Visibility(cfg.linger_s, cfg.idle_history, has_history)
        view = "overlay"
    eng.start()
    try:
        if view == "text":
            from .textui import run_text

            return run_text(eng)
        host = pick_host(getattr(args, "host", None))
        if host == "gtk":
            try:
                from mhfu_meter.ui.app import run_overlay
            except (ImportError, ValueError) as e:
                print(f"GTK overlay unavailable ({e}); trying the Qt overlay", file=sys.stderr)
                host = "qt"
            else:
                return run_overlay(eng, vis=vis)
        try:
            from mhfu_meter.ui.qt_app import run_overlay as run_qt
        except ImportError as e:
            print(f"Qt overlay unavailable (PySide6 missing?): {e}", file=sys.stderr)
            return 1
        return run_qt(eng, vis=vis, single=not args.demo, update_cfg=None if args.demo else cfg.update)
    finally:
        eng.stop()


def _kbps(n: float, dt: float) -> str:
    return f"{n / 1024.0 / dt:.1f} KB/s" if dt > 0 else "-"


def cmd_link_test(args: argparse.Namespace) -> int:
    import shutil
    import tempfile

    from .engine import Engine
    from .link import PROTO, Link, wrap_poller
    from .mem import make_memory

    cfg = load_config()
    lc = cfg.link
    if args.listen:
        lc.listen = True
    if args.port:
        lc.port = args.port
    if args.peer is not None:
        lc.peer = args.peer
    if args.key is not None:
        lc.key = args.key
    if args.name is not None:
        lc.name = args.name
    if args.bind is not None:
        lc.bind = args.bind
    if not (lc.listen or lc.peer):
        print(
            'link-test: nothing to do; set [link] listen = true or [link] peer = "host:port" '
            f"in {CONFIG_PATH}, or pass --listen / --peer",
            file=sys.stderr,
        )
        return 2
    if lc.problem():
        print("link-test: " + lc.problem(), file=sys.stderr)
        return 2
    lc.enabled = True
    tmp = tempfile.mkdtemp(prefix="mhfu-linktest-")
    cfg.data_dir = tmp
    link = Link(lc)
    rm = None
    if args.replay:
        from .mem_replay import ReplayMemory

        rm = ReplayMemory(args.replay)
        poller = wrap_poller(link, rm, time_fn=rm.clock, wall_fn=rm.wall_clock)
        eng = Engine(cfg, poller=poller, link=link, clock=rm.now)
    else:
        eng = Engine(cfg, poller=wrap_poller(link, make_memory()), link=link)
    link.name_fn = eng.local_name
    listening = f"listening on TCP {lc.port}" if lc.listen else ""
    joiner = " and " if lc.listen and lc.peer else ""
    dialing = f"dialing {lc.peer}" if lc.peer else ""
    print(f"link-test: protocol {PROTO}, {listening}{joiner}{dialing}; Ctrl+C to stop", flush=True)
    link.start()
    ever = False
    t_end = time.monotonic() + args.seconds if args.seconds else None
    last_print = 0.0
    prev_rx = prev_tx = 0
    base = None
    try:
        while t_end is None or time.monotonic() < t_end:
            if rm is not None:
                if rm.exhausted:
                    break
                eng.step()
                t = rm.now()
                if base is None:
                    base = (time.monotonic(), t)
                d = base[0] + (t - base[1]) / max(args.speed, 0.01) - time.monotonic()
                if d > 0:
                    time.sleep(d)
            else:
                time.sleep(eng.step())
            now = time.monotonic()
            if now - last_print >= 1.0:
                st = link.status()
                up = st["state"] == "on"
                ever = ever or up
                li = eng.link_info()
                line = li["label"]
                if up:
                    line += (
                        f"  {st.get('addr')}  rtt {st.get('rtt_ms')} ms"
                        f"  in {_kbps(st['rx'] - prev_rx, now - last_print)}"
                        f"  out {_kbps(st['tx'] - prev_tx, now - last_print)}"
                        f"  frames in {st.get('frames_in', 0):d}"
                    )
                    prev_rx, prev_tx = st["rx"], st["tx"]
                else:
                    prev_rx = prev_tx = 0
                    if st.get("error"):
                        line += "  (" + st["error"] + ")"
                snap = eng.snapshot()
                if snap.get("status") == "quest":
                    srcs = "  ".join(
                        f"{'~' if s.get('est') else ''}{s['label']} {s['damage']:d}" for s in snap.get("sources", [])
                    )
                    line += f"  |  {'merged  ' if li.get('merged') else 'local  '}{srcs}"
                print(line, flush=True)
                last_print = now
    except KeyboardInterrupt:
        pass
    finally:
        eng.finish()
        link.stop()
    recs = eng.session()
    for r in recs:
        lk = r.get("link") or {}
        if lk.get("merged"):
            outcome = f"merged with {lk.get('peer')} ({'exact' if lk.get('exact') else 'not exact'})"
        else:
            outcome = "local only" + (f" ({lk['reason']})" if lk.get("reason") else "")
        players = "".join(f"\n  {p['label']:<10} {p['damage']:6d}" for p in r.get("players", []))
        print(f"quest {r['id']} {', '.join(r.get('targets', []))}: {outcome}{players}")
    if args.keep:
        print("records kept in " + tmp)
    else:
        shutil.rmtree(tmp, True)
    if not ever:
        print("link-test: never connected" + (" (" + link.error + ")" if link.error else ""), file=sys.stderr)
        return 1
    return 0


def pick_host(want: str | None = None, platform: str | None = None) -> str:
    want = (want or os.environ.get("MHFU_HOST") or "").strip().lower()
    if want in ("gtk", "qt"):
        return want
    return "qt" if (platform or sys.platform).startswith("win") else "gtk"


def default_cmd(platform: str | None = None) -> str:
    return "auto" if (platform or sys.platform).startswith("win") else "overlay"


_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "history": cmd_history,
    "show": cmd_show,
    "delete": cmd_delete,
    "pin": cmd_pin,
    "unpin": cmd_pin,
    "note": cmd_note,
    "prune": cmd_prune,
    "compare": cmd_compare,
    "record": cmd_record,
    "extract-icons": cmd_extract_icons,
    "replay": cmd_replay,
    "link-test": cmd_link_test,
}


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mhfu_meter")
    p.add_argument("--demo", action="store_true", help="use synthetic data (overlay/text)")
    p.add_argument(
        "--host", choices=("gtk", "qt"), default=None, help="overlay toolkit (default: gtk on Linux, qt on Windows)"
    )
    sub = p.add_subparsers(dest="cmd")
    for name in ("overlay", "text", "auto"):
        sp = sub.add_parser(name)
        sp.add_argument("--demo", action="store_true", default=argparse.SUPPRESS)
        sp.add_argument("--host", choices=("gtk", "qt"), default=argparse.SUPPRESS)
    h = sub.add_parser("history")
    h.add_argument("n", nargs="?", type=int, default=20)
    s = sub.add_parser("show")
    s.add_argument("id")
    sub.add_parser("delete").add_argument("id")
    sub.add_parser("pin").add_argument("id")
    sub.add_parser("unpin").add_argument("id")
    nt = sub.add_parser("note")
    nt.add_argument("id")
    nt.add_argument("text")
    sub.add_parser("prune")
    c = sub.add_parser("compare")
    c.add_argument("species")
    r = sub.add_parser("record")
    r.add_argument("file")
    r.add_argument("--seconds", type=float, default=0)
    y = sub.add_parser("replay")
    y.add_argument("file")
    e = sub.add_parser("extract-icons")
    e.add_argument("--iso", default=None)
    k = sub.add_parser("selfcheck", help="compare the live meter with the oracle while you play")
    k.add_argument("--interval", type=float, default=2.0)
    k.add_argument("--log", default=None)
    k.add_argument("--record", action="store_true")
    lt = sub.add_parser("link-test", help="test the LIVE LINK to the partner's meter (docs/link.md)")
    lt.add_argument("--listen", action="store_true", help="accept the partner's connection")
    lt.add_argument("--port", type=int, default=0)
    lt.add_argument("--bind", default=None)
    lt.add_argument("--peer", default=None, help="host:port to dial")
    lt.add_argument("--key", default=None, help="shared passphrase (default: [link] key)")
    lt.add_argument("--name", default=None, help="name announced to the partner")
    lt.add_argument("--replay", default=None, help="play this recording dir as the game")
    lt.add_argument("--speed", type=float, default=1.0, help="replay speed")
    lt.add_argument("--seconds", type=float, default=0, help="stop after this long (0 = until Ctrl+C / replay end)")
    lt.add_argument("--keep", action="store_true", help="keep the temporary quest records")
    p.add_argument("--link-test", action="store_true", help="same as the link-test command with [link] from config")
    args = p.parse_args(argv)
    if args.link_test and not args.cmd:
        return main(["link-test"])
    cmd = args.cmd or default_cmd()
    if cmd in ("overlay", "text", "auto"):
        return _run_live(args, cmd)
    if cmd == "selfcheck":
        from . import selfcheck

        return selfcheck.main(args.interval, args.log or selfcheck.DEFAULT_LOG, args.record)
    return _COMMANDS[cmd](args)


if __name__ == "__main__":
    sys.exit(main())
