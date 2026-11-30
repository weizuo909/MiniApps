APP_QSS = """
QMainWindow, QWidget#central, QFrame, QLabel, QCheckBox, QRadioButton,
QTreeWidget, QTableWidget, QPlainTextEdit, QTabWidget, QStatusBar {
    background: transparent;
    color: #15231C;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}
QMainWindow, QWidget#central {
    background: #EEF3EF;
}
QFrame#headerBar, QFrame#card, QFrame#footerBar {
    background: #FFFFFF;
    border: 1px solid #C5D5CB;
    border-radius: 10px;
}
QLabel#appTitle {
    color: #15231C;
    font-size: 18px;
    font-weight: 600;
}
QLabel#appSubtitle, QLabel#hint, QLabel#muted {
    color: #4B5C54;
}
QLabel#cardTitle {
    color: #0F3F2A;
    font-size: 13px;
    font-weight: 600;
}
QPushButton {
    background: #FFFFFF;
    color: #15231C;
    border: 1px solid #C5D5CB;
    border-radius: 6px;
    padding: 6px 12px;
    min-height: 32px;
}
QPushButton:hover { background: #D7EDE3; }
QPushButton:pressed { background: #C5D5CB; }
QPushButton:disabled { color: #7E8F86; background: #F5F8F6; }
QPushButton#primaryButton {
    background: #1B6B45;
    color: #FFFFFF;
    border: 1px solid #1B6B45;
    font-weight: 600;
    min-width: 112px;
}
QPushButton#primaryButton:hover { background: #155637; }
QPushButton#primaryButton:pressed { background: #0F3F2A; }
QPushButton#primaryButton:disabled { background: #9BB9A8; border-color: #9BB9A8; }
QLineEdit, QSpinBox, QComboBox {
    background: #FFFFFF;
    color: #15231C;
    border: 1px solid #C5D5CB;
    border-radius: 6px;
    padding: 4px 8px;
    min-height: 30px;
    selection-background-color: #1B6B45;
    selection-color: #FFFFFF;
}
QComboBox QAbstractItemView {
    background: #FFFFFF;
    color: #15231C;
    selection-background-color: #1B6B45;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {
    border: 1px solid #1B6B45;
}
QTreeWidget, QTableWidget, QPlainTextEdit {
    background: #FFFFFF;
    border: 1px solid #C5D5CB;
    border-radius: 6px;
    gridline-color: #E3EDE7;
}
QHeaderView::section {
    background: #1B6B45;
    color: #FFFFFF;
    padding: 6px 8px;
    border: 0;
    font-weight: 600;
}
QTreeWidget::item:selected, QTableWidget::item:selected {
    background: #D7EDE3;
    color: #15231C;
}
QCheckBox, QRadioButton {
    color: #15231C;
    spacing: 8px;
}
QSplitter::handle {
    background: #C5D5CB;
}
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QTabWidget::pane { border: 0; }
QTabBar::tab {
    background: transparent;
    color: #4B5C54;
    padding: 8px 14px;
    margin-right: 4px;
}
QTabBar::tab:selected {
    color: #1B6B45;
    font-weight: 600;
    border-bottom: 2px solid #1B6B45;
}
QProgressBar {
    border: 1px solid #C5D5CB;
    border-radius: 6px;
    background: #FFFFFF;
    text-align: center;
    height: 10px;
}
QProgressBar::chunk { background: #1B6B45; border-radius: 6px; }
QScrollBar:vertical { width: 10px; background: transparent; }
QScrollBar::handle:vertical { background: #C5D5CB; border-radius: 5px; min-height: 24px; }
QStatusBar { background: #EEF3EF; color: #4B5C54; }
QMessageBox, QMessageBox QLabel {
    background: #FFFFFF;
    color: #15231C;
}
"""
