import ast
import unittest
from pathlib import Path

from tests.support.data import ROOT

PACKAGE = Path(ROOT, "mhfu_meter")
TOOLKITS = {"gi", "cairo", "PySide6"}
UI = "mhfu_meter.ui"

TOOLKIT_EXCEPTIONS = {"isoicons.py": {"cairo"}}
UI_EXCEPTIONS = {"__main__.py": {"mhfu_meter.ui.app", "mhfu_meter.ui.qt_app"}}

ORACLE_FORBIDDEN = {"mhfu_meter.tracker", "mhfu_meter.engine", "mhfu_meter.analysis"}


def module_name(path):
    parts = path.relative_to(ROOT).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def imported_modules(path):
    package = module_name(path).split(".")
    if path.name != "__init__.py":
        package = package[:-1]
    return parse_imports(path.read_text(encoding="utf-8"), package)


def parse_imports(source, package):
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            target = ".".join([*base, *(node.module.split(".") if node.module else [])])
            found.add(target)
            found.update(f"{target}.{alias.name}" for alias in node.names)
    return found


def is_under(name, root):
    return name == root or name.startswith(root + ".")


class ModuleBoundaries(unittest.TestCase):
    def test_core_modules_do_not_import_the_ui_or_a_toolkit(self):
        offenders = []
        for path in sorted(PACKAGE.rglob("*.py")):
            rel = path.relative_to(PACKAGE)
            if rel.parts[0] == "ui":
                continue
            allowed_toolkits = TOOLKIT_EXCEPTIONS.get(rel.as_posix(), set())
            allowed_ui = UI_EXCEPTIONS.get(rel.as_posix(), set())
            for name in sorted(imported_modules(path)):
                if is_under(name, UI) and name not in allowed_ui and not any(is_under(name, a) for a in allowed_ui):
                    offenders.append(f"{rel}: {name}")
                if name.split(".")[0] in TOOLKITS and name.split(".")[0] not in allowed_toolkits:
                    offenders.append(f"{rel}: {name}")
        self.assertEqual(offenders, [])

    def test_exceptions_are_still_needed(self):
        for rel, toolkits in TOOLKIT_EXCEPTIONS.items():
            used = {n.split(".")[0] for n in imported_modules(PACKAGE / rel)}
            self.assertTrue(toolkits <= used, rel)
        for rel, names in UI_EXCEPTIONS.items():
            used = imported_modules(PACKAGE / rel)
            self.assertTrue(names <= used, rel)

    def test_oracle_is_independent_of_the_pipeline(self):
        forbidden = sorted(
            name
            for name in imported_modules(PACKAGE / "oracle.py")
            if any(is_under(name, mod) for mod in ORACLE_FORBIDDEN)
        )
        self.assertEqual(forbidden, [])

    def test_scanner_resolves_relative_and_nested_imports(self):
        source = "import cairo\ndef f():\n    from ..ui import app\n    from . import x\n"
        self.assertEqual(
            parse_imports(source, ["mhfu_meter", "sub"]),
            {"cairo", "mhfu_meter.ui", "mhfu_meter.ui.app", "mhfu_meter.sub", "mhfu_meter.sub.x"},
        )


if __name__ == "__main__":
    unittest.main()
