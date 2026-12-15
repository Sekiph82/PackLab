"""Light / Dark / Follow Windows appearance (PL-0538).

Qt draws every standard widget from the application palette, so the appearance is one switch:
``QStyleHints.setColorScheme``. On Windows 11 the native style follows it (dark title bars,
menus, scroll bars). Pages that paint their own colours must ask the palette
(``status_color``) instead of hard-coding a colour picked for a light background. The 3D
viewport, mask and dieline previews keep their own dark canvas in both modes.

The choice is saved under ``ui/appearance`` and applied at once (no restart).
"""

from __future__ import annotations

from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPalette, QPixmap

APPEARANCE_KEY: Final = "ui/appearance"
DEFAULT_APPEARANCE: Final = "system"
# key -> menu / settings label (English; translated through i18n.tr)
APPEARANCES: Final = {"system": "Follow Windows", "light": "Light", "dark": "Dark"}
_SCHEMES: Final = {
    "system": Qt.ColorScheme.Unknown,  # Qt follows the Windows app mode
    "light": Qt.ColorScheme.Light,
    "dark": Qt.ColorScheme.Dark,
}
# Status colours that read on both backgrounds (WCAG AA >= 4.5:1 for normal text).
_STATUS: Final = {
    "error": ("#b00020", "#ff8a80"),
    "warning": ("#8a5a00", "#ffd166"),
    "ok": ("#1b6e20", "#81c784"),
}


_requested: Qt.ColorScheme = Qt.ColorScheme.Unknown


def normalize_appearance(value: object) -> str:
    return value if isinstance(value, str) and value in APPEARANCES else DEFAULT_APPEARANCE


def apply_appearance(mode: object) -> str:
    """Apply ``mode`` to the running application and return the normalized key."""
    global _requested
    key = normalize_appearance(mode)
    _requested = _SCHEMES[key]
    app = QGuiApplication.instance()
    if isinstance(app, QGuiApplication):
        # Platforms without a theme (offscreen, minimal) ignore the hint.
        app.styleHints().setColorScheme(_requested)
    return key


def requested_scheme() -> Qt.ColorScheme:
    """The scheme last asked of Qt (what the platform does with it is its business)."""
    return _requested


def is_dark(palette: QPalette | None = None) -> bool:
    """True when the palette's window colour is dark (whatever chose it)."""
    if palette is None:
        app = QGuiApplication.instance()
        palette = app.palette() if isinstance(app, QGuiApplication) else QPalette()
    return palette.color(QPalette.ColorRole.Window).lightnessF() < 0.5


def status_color(kind: str, palette: QPalette | None = None) -> QColor:
    """A readable error / warning / ok text colour for the current palette."""
    light, dark = _STATUS[kind]
    return QColor(dark if is_dark(palette) else light)


def on_paper(pixmap: QPixmap) -> QPixmap:
    """Artwork on a white backing, so dark ink on a transparent background stays visible."""
    backed = QPixmap(pixmap.size())
    backed.setDevicePixelRatio(pixmap.devicePixelRatio())
    backed.fill(QColor("white"))
    painter = QPainter(backed)
    painter.drawPixmap(0, 0, pixmap)
    painter.end()
    return backed


def contrast_ratio(foreground: QColor, background: QColor) -> float:
    """WCAG 2 contrast ratio between two opaque colours."""

    def luminance(color: QColor) -> float:
        def channel(value: float) -> float:
            return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

        return (
            0.2126 * channel(color.redF())
            + 0.7152 * channel(color.greenF())
            + 0.0722 * channel(color.blueF())
        )

    high, low = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (high + 0.05) / (low + 0.05)


__all__ = [
    "APPEARANCES",
    "APPEARANCE_KEY",
    "DEFAULT_APPEARANCE",
    "apply_appearance",
    "contrast_ratio",
    "is_dark",
    "normalize_appearance",
    "on_paper",
    "requested_scheme",
    "status_color",
]
