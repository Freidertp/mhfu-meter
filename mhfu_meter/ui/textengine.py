from __future__ import annotations

import contextlib
import math
import os
import sys
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Protocol

from . import fonts

if TYPE_CHECKING:
    import cairo

RGBA = tuple[float, float, float, float]


class TextLayout(Protocol):
    def size(self) -> tuple[int, int]: ...

    def is_ellipsized(self) -> bool: ...

    def show(self, cr: cairo.Context) -> None: ...

    def halo(self, cr: cairo.Context, rgba: RGBA, line_w: float) -> None: ...


class TextEngine(Protocol):
    name: str

    def has_family(self, name: str) -> bool: ...

    def layout(
        self,
        cr: cairo.Context,
        s: object,
        fam: str,
        weight: float,
        px: float,
        tnum: bool,
        spacing: float,
        width: float | None = None,
        align: str | None = None,
    ) -> TextLayout: ...


_ENGINE: list[TextEngine] = []


def get() -> TextEngine:
    if not _ENGINE:
        _ENGINE.append(_choose(os.environ.get("MHFU_TEXT", "").strip().lower()))
    return _ENGINE[0]


def use(name: str) -> TextEngine:
    eng: TextEngine = PangoText() if name == "pango" else QtText()
    _ENGINE[:] = [eng]
    return eng


def _choose(want: str) -> TextEngine:
    if want == "qt":
        return QtText()
    try:
        return PangoText()
    except (ImportError, ValueError):
        if want == "pango":
            raise
        return QtText()


def has_family(name: str) -> bool:
    try:
        return get().has_family(name)
    except Exception:
        return False


def split_families(fam: object) -> list[str]:
    return [f.strip() for f in str(fam or "").split(",") if f.strip()]


class PangoText:
    name = "pango"

    def __init__(self) -> None:
        import gi

        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo

        self.pango, self.pango_cairo = Pango, PangoCairo
        self._weights = (100, 200, 300, 350, 380, 400, 500, 600, 700, 800, 900, 1000)

    def has_family(self, name: str) -> bool:
        return any(f.get_name() == name for f in self.pango_cairo.FontMap.get_default().list_families())

    def layout(
        self,
        cr: cairo.Context,
        s: object,
        fam: str,
        weight: float,
        px: float,
        tnum: bool,
        spacing: float,
        width: float | None = None,
        align: str | None = None,
    ) -> TextLayout:
        Pango = self.pango
        lay = self.pango_cairo.create_layout(cr)
        fd = Pango.FontDescription()
        fd.set_family(fam)
        fd.set_weight(Pango.Weight(min(self._weights, key=lambda v: abs(v - int(weight)))))
        fd.set_absolute_size(px * Pango.SCALE)
        lay.set_font_description(fd)
        attrs = Pango.AttrList()
        if tnum:
            attrs.insert(Pango.attr_font_features_new("tnum=1"))
        if spacing:
            attrs.insert(Pango.attr_letter_spacing_new(int(spacing * Pango.SCALE)))
        lay.set_attributes(attrs)
        lay.set_text(str(s), -1)
        if width is not None:
            lay.set_width(int(max(0, width) * Pango.SCALE))
            lay.set_ellipsize(Pango.EllipsizeMode.END)
            if align == "r":
                lay.set_alignment(Pango.Alignment.RIGHT)
            elif align == "c":
                lay.set_alignment(Pango.Alignment.CENTER)
        return _PangoLayout(self.pango_cairo, lay)


class _PangoLayout:
    __slots__ = ("lay", "pc")

    def __init__(self, pc: Any, lay: Any) -> None:
        self.pc, self.lay = pc, lay

    def size(self) -> tuple[int, int]:
        width, height = self.lay.get_pixel_size()
        return width, height

    def is_ellipsized(self) -> bool:
        return bool(self.lay.is_ellipsized())

    def show(self, cr: cairo.Context) -> None:
        self.pc.show_layout(cr, self.lay)

    def halo(self, cr: cairo.Context, rgba: RGBA, line_w: float) -> None:
        self.pc.layout_path(cr, self.lay)
        cr.set_source_rgba(*rgba)
        cr.set_line_width(line_w)
        import cairo

        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.stroke()


REF_DPM = 3780


def ensure_qt_app() -> Any:
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance()
    if app is None:
        argv = [sys.argv[0] if sys.argv else "mhfu-meter"]
        try:
            from PySide6.QtWidgets import QApplication

            app = QApplication(argv)
        except ImportError:
            app = QGuiApplication(argv)
    return app


class QtText:
    name = "qt"

    def __init__(self) -> None:
        from PySide6 import QtCore, QtGui

        self.gui: Any = QtGui
        self.core: Any = QtCore
        self._ready = False
        self._fonts: dict[tuple[str, int, float, bool, float], tuple[Any, Any, float, float]] = {}
        self._families: set[str] = set()
        self._ref: Any = None
        self._dpi = 96.0

    def _init(self) -> None:
        if self._ready:
            return
        ensure_qt_app()
        G = self.gui
        for p in fonts.font_files():
            fid = G.QFontDatabase.addApplicationFont(str(p))
            if fid >= 0:
                self._families.update(G.QFontDatabase.applicationFontFamilies(fid))
        self._ref = G.QImage(4, 4, G.QImage.Format_ARGB32_Premultiplied)
        self._ref.setDotsPerMeterX(REF_DPM)
        self._ref.setDotsPerMeterY(REF_DPM)
        self._dpi = self._ref.logicalDpiY()
        self._ready = True

    def has_family(self, name: str) -> bool:
        self._init()
        return name in self._families or name in self.gui.QFontDatabase.families()

    def font(self, fam: str, weight: float, px: float, tnum: bool, spacing: float) -> tuple[Any, Any, float, float]:
        key = (fam, int(weight), round(px, 3), bool(tnum), round(spacing or 0.0, 3))
        f = self._fonts.get(key)
        if f is None:
            self._init()
            G = self.gui
            q = G.QFont()
            fams = split_families(fam)
            fams = [x for x in fams if x.lower() not in ("sans", "sans-serif")] or fams
            q.setFamilies(fams)
            q.setStyleHint(G.QFont.SansSerif)
            q.setWeight(G.QFont.Weight(max(1, min(1000, int(weight)))))
            q.setPointSizeF(px * 72.0 / self._dpi)
            q.setHintingPreference(G.QFont.PreferNoHinting)
            q.setKerning(True)
            if tnum:
                with contextlib.suppress(AttributeError, TypeError):
                    q.setFeature(G.QFont.Tag("tnum"), 1)
            if spacing:
                q.setLetterSpacing(G.QFont.AbsoluteSpacing, float(spacing))
            fm = G.QFontMetricsF(q, self._ref)
            f = self._fonts[key] = (q, fm, fm.ascent() + fm.descent(), fm.ascent())
        return f

    def layout(
        self,
        cr: cairo.Context,
        s: object,
        fam: str,
        weight: float,
        px: float,
        tnum: bool,
        spacing: float,
        width: float | None = None,
        align: str | None = None,
    ) -> TextLayout:
        q, fm, lh, asc = self.font(fam, weight, px, tnum, spacing)
        s = str(s)
        full = fm.horizontalAdvance(s)
        shown, ell = s, False
        if width is not None and full > max(0.0, width) + 0.01:
            shown = fm.elidedText(s, self.core.Qt.ElideRight, max(0.0, width))
            ell = shown != s
            full = fm.horizontalAdvance(shown)
        dx = 0.0
        if width is not None and align in ("r", "c"):
            dx = max(0.0, width - full) * (1.0 if align == "r" else 0.5)
        return _QtLayout(self, q, shown, full, lh, asc, ell, dx)


class _QtLayout:
    __slots__ = ("asc", "dx", "ell", "eng", "font", "h", "s", "w")

    def __init__(self, eng: QtText, font: Any, s: str, w: float, h: float, asc: float, ell: bool, dx: float) -> None:
        self.eng, self.font, self.s, self.w, self.h, self.asc, self.ell, self.dx = eng, font, s, w, h, asc, ell, dx

    def size(self) -> tuple[int, int]:
        return math.ceil(self.w), math.ceil(self.h)

    def is_ellipsized(self) -> bool:
        return self.ell

    def _painter(self, cr: cairo.Context) -> tuple[Any, Any, Any]:
        G = self.eng.gui
        surf = cr.get_target()
        try:
            data = surf.get_data()
        except Exception:
            return None, None, None
        if data is None:
            return None, None, None
        import cairo

        fmt = {
            cairo.FORMAT_ARGB32: G.QImage.Format_ARGB32_Premultiplied,
            cairo.FORMAT_RGB24: G.QImage.Format_RGB32,
        }.get(surf.get_format())
        if fmt is None:
            return None, None, None
        surf.flush()
        img = G.QImage(data, surf.get_width(), surf.get_height(), surf.get_stride(), fmt)
        img.setDotsPerMeterX(REF_DPM)
        img.setDotsPerMeterY(REF_DPM)
        qp = G.QPainter(img)
        qp.setRenderHints(G.QPainter.Antialiasing | G.QPainter.TextAntialiasing)
        m = cr.get_matrix()
        sx, sy = surf.get_device_scale()
        ox, oy = surf.get_device_offset()
        t = G.QTransform(m.xx * sx, m.yx * sy, m.xy * sx, m.yy * sy, m.x0 * sx + ox, m.y0 * sy + oy)
        qp.setTransform(t)
        rects: Sequence[Any]
        try:
            rects = cr.copy_clip_rectangle_list()
        except Exception:
            x0, y0, x1, y1 = cr.clip_extents()
            rects = [(x0, y0, x1 - x0, y1 - y0)]
        if rects is not None:
            path = G.QPainterPath()
            for r in rects:
                path.addRect(self.eng.core.QRectF(r[0], r[1], r[2], r[3]))
            qp.setClipPath(path)
        return qp, surf, img

    def _origin(self, cr: cairo.Context) -> tuple[float, float]:
        x, y = cr.get_current_point()
        return x + self.dx, y + self.asc

    def show(self, cr: cairo.Context) -> None:
        G = self.eng.gui
        x, y = self._origin(cr)
        src: Any = cr.get_source()
        try:
            r, g, b, a = src.get_rgba()
        except Exception:
            r = g = b = a = 1.0
        qp, surf, _ = self._painter(cr)
        if qp is None:
            return
        try:
            qp.setFont(self.font)
            qp.setPen(G.QColor.fromRgbF(r, g, b, a))
            qp.drawText(self.eng.core.QPointF(x, y), self.s)
        finally:
            qp.end()
            surf.mark_dirty()

    def halo(self, cr: cairo.Context, rgba: RGBA, line_w: float) -> None:
        G = self.eng.gui
        x, y = self._origin(cr)
        qp, surf, _ = self._painter(cr)
        if qp is None:
            return
        try:
            path = G.QPainterPath()
            path.addText(self.eng.core.QPointF(x, y), self.font, self.s)
            pen = G.QPen(G.QColor.fromRgbF(*rgba))
            pen.setWidthF(line_w)
            pen.setJoinStyle(self.eng.core.Qt.RoundJoin)
            qp.strokePath(path, pen)
        finally:
            qp.end()
            surf.mark_dirty()
        cr.new_path()
