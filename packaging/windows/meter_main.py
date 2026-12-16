import sys


def _log_streams():
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        from mhfu_meter import paths

        d = paths.state_dir()
        d.mkdir(parents=True, exist_ok=True)
        f = open(d / "meter.log", "a", encoding="utf-8", buffering=1)
    except OSError:
        import io

        f = io.StringIO()
    if sys.stdout is None:
        sys.stdout = f
    if sys.stderr is None:
        sys.stderr = f


def _run():
    argv = sys.argv[1:]
    if len(argv) == 2 and argv[0] == "--apply-update":
        from mhfu_meter.update.install import helper_main

        return helper_main(argv[1])
    if len(argv) == 2 and argv[0] == "--update-selftest":
        from mhfu_meter.update.controller import selftest

        return selftest(argv[1])
    from mhfu_meter.update import controller

    if controller.boot(args=argv):
        return 0
    from mhfu_meter.__main__ import main

    rc = main()
    controller.clean_exit()
    return rc


if __name__ == "__main__":
    _log_streams()
    sys.exit(_run())
