"""Size dialogs for the display that contains their parent window."""

from PySide6.QtCore import QSize


def fit_dialog(dialog, width, height):
    screen = (dialog.parentWidget() or dialog).screen()
    available = screen.availableSize() - QSize(32, 56)
    dialog.resize(QSize(width, height).boundedTo(available))
