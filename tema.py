"""Tema escuro da interface Qt."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPalette


def icon():
    image = QPixmap(88, 88)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#5ce1c2"))
    painter.drawRoundedRect(0, 0, 88, 88, 23, 23)
    painter.setPen(QPen(QColor("#0b2526"), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for x, height in zip(range(20, 69, 12), [7, 16, 24, 12, 6]):
        painter.drawLine(x, 44-height, x, 44+height)
    painter.end()
    return QIcon(image)


def apply_theme(app):
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in {
        "Window": "#10151f", "Base": "#111925", "AlternateBase": "#151e2c",
        "Button": "#202c3d", "ButtonText": "#edf3fc", "WindowText": "#edf3fc",
        "Text": "#edf3fc", "Highlight": "#244b55", "HighlightedText": "#ffffff",
        "PlaceholderText": "#93a4bc", "ToolTipBase": "#202c3d", "ToolTipText": "#ffffff",
    }.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    app.setPalette(palette)
    app.setStyleSheet("""
    QWidget { font-family: "Noto Sans"; font-size: 13px; }
    QLabel { color: #bac8dc; }
    QLabel#title { font-size: 23px; font-weight: 700; color: #f5f8ff; }
    QLabel#section { font-size: 16px; font-weight: 600; color: #f5f8ff; }
    QLabel#clock { color: #67e6ca; font: bold 15px "DejaVu Sans Mono"; }
    QGroupBox, QDialog { background: #182130; border: 1px solid #29364a; border-radius: 14px; }
    QGroupBox { padding: 6px; }
    QDialog { padding: 12px; }
    QPushButton, QComboBox, QSpinBox, QLineEdit {
        border: 1px solid #33445a; border-radius: 8px; padding: 7px 11px;
        background: #111925; min-height: 18px;
    }
    QSpinBox::up-button, QSpinBox::down-button, QComboBox::drop-down {
        background: #2b3c52; width: 20px; border: none; border-radius: 4px;
    }
    QComboBox QLineEdit { border: none; padding: 0px; }
    QComboBox QAbstractItemView { padding: 5px; background: #192536; }
    QComboBox:focus, QSpinBox:focus, QLineEdit:focus { border-color: #5ce1c2; }
    QPushButton { background: #202c3d; font-weight: 600; padding: 7px 15px; }
    QPushButton:hover { background: #2b3c52; border-color: #55708e; }
    QPushButton#start { background: #5ce1c2; color: #092c27; border: none; padding: 9px 25px; }
    QPushButton#start:hover { background: #83efd6; }
    QPushButton#cancel:enabled { color: #ff9eab; border-color: #8e4958; }
    QPushButton:disabled, QPushButton#start:disabled { background: #192230; color: #8091aa; }
    QProgressBar { background: #273449; border: none; border-radius: 4px; max-height: 8px; min-height: 8px; }
    QProgressBar::chunk { background: #5ce1c2; border-radius: 4px; }
    QPlainTextEdit, QTableWidget { border: 1px solid #29364a; border-radius: 10px; padding: 4px; }
    QPlainTextEdit { background: #0c111b; padding: 9px; color: #b3c9e5; font: 12px "DejaVu Sans Mono"; }
    QHeaderView::section { background: #202c3d; color: #b9cbe1; padding: 8px; border: none; font-weight: 600; }
    QTableWidget::item { padding: 4px 8px; }
    QSplitter::handle { background: #29364a; height: 2px; }
    QToolTip { color: white; background: #202c3d; border: 1px solid #415573; padding: 6px; }
    """)
