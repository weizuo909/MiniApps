APP_QSS = """
QMainWindow, QWidget#central, QFrame, QLabel, QCheckBox, QRadioButton,
QTableWidget, QPlainTextEdit, QListWidget, QStatusBar, QDialog {
    color: #1C2B33;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}
QMainWindow, QWidget#central {
    background: #F3F0EA;
}
QDialog {
    background: #F3F0EA;
}
QFrame#headerBar, QFrame#card, QFrame#footerBar {
    background: #FFFcf8;
    border: 1px solid #E3D9CC;
    border-radius: 12px;
}
QFrame#headerBar {
    border-left: 6px solid #C4513A;
}
QLabel#appTitle {
    color: #1C2B33;
    font-size: 20px;
    font-weight: 600;
    padding: 0;
    margin: 0;
}
QLabel#appSubtitle, QLabel#hint, QLabel#muted {
    color: #5E6A72;
    padding: 0;
    margin: 0;
}
QLabel#cardTitle {
    color: #1F3A4D;
    font-size: 14px;
    font-weight: 600;
    padding: 0 0 2px 0;
}
QLabel#sectionLabel {
    color: #5E6A72;
    font-size: 12px;
    font-weight: 600;
    padding: 4px 0 0 0;
}
QLabel#fieldLabel {
    color: #1C2B33;
    padding: 0 2px;
}
QLabel#emptyHint {
    color: #6E655C;
    font-size: 15px;
    background: #FFFcf8;
    border: 1px dashed #D9CBBA;
    border-radius: 10px;
    padding: 28px 24px;
}
QPushButton {
    background: #FFFFFF;
    color: #1C2B33;
    border: 1px solid #E3D9CC;
    border-radius: 8px;
    padding: 6px 14px;
}
QPushButton:hover { background: #F8EFE6; }
QPushButton:pressed { background: #E7D9CC; }
QPushButton:disabled { color: #A39890; background: #F7F4F0; }
QPushButton#btnConvert {
    background: #1F3A4D;
    color: #FFFFFF;
    border: 1px solid #1F3A4D;
    font-weight: 600;
    min-width: 128px;
    padding: 6px 16px;
}
QPushButton#btnConvert:hover { background: #173042; }
QPushButton#btnConvert:disabled { background: #9AABBA; border-color: #9AABBA; color: #FFFFFF; }
QPushButton#btnMerge {
    background: #C4513A;
    color: #FFFFFF;
    border: 1px solid #C4513A;
    font-weight: 600;
    min-width: 128px;
    padding: 6px 16px;
}
QPushButton#btnMerge:hover { background: #A8432F; }
QPushButton#btnMerge:disabled { background: #E2B2A6; border-color: #E2B2A6; color: #FFFFFF; }
QLineEdit, QComboBox {
    background: #FFFFFF;
    color: #1C2B33;
    border: 1px solid #E3D9CC;
    border-radius: 8px;
    padding: 6px 10px;
    selection-background-color: #1F3A4D;
    selection-color: #FFFFFF;
}
QComboBox {
    padding-right: 28px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 24px;
    border: none;
    background: transparent;
}
QComboBox QAbstractItemView {
    background: #FFFFFF;
    color: #1C2B33;
    selection-background-color: #1F3A4D;
    selection-color: #FFFFFF;
    outline: 0;
}
QComboBox QAbstractItemView::item {
    min-height: 28px;
    padding: 4px 8px;
}
QLineEdit:focus, QComboBox:focus { border: 1px solid #1F3A4D; }
QTableWidget, QPlainTextEdit, QListWidget {
    background: #FFFFFF;
    border: 1px solid #E3D9CC;
    border-radius: 8px;
    padding: 0;
    gridline-color: transparent;
    selection-background-color: #F3DDD6;
    selection-color: #1C2B33;
}
QHeaderView::section {
    background: #1F3A4D;
    color: #FFFFFF;
    padding: 8px 10px;
    border: none;
    border-right: 1px solid #2C4C62;
    font-weight: 600;
}
QHeaderView::section:last {
    border-right: none;
}
QTableWidget::item {
    padding: 4px 8px;
}
QProgressBar {
    background: #E7E1D8;
    border: none;
    border-radius: 4px;
    min-height: 8px;
    max-height: 8px;
}
QProgressBar::chunk {
    background: #C4513A;
    border-radius: 4px;
}
QStatusBar {
    background: transparent;
    color: #5E6A72;
    min-height: 26px;
    padding: 2px 8px;
}
QStatusBar::item {
    border: none;
}
QCheckBox, QRadioButton {
    spacing: 8px;
    padding: 4px 0;
}
QCheckBox::indicator, QRadioButton::indicator {
    width: 16px;
    height: 16px;
}
QScrollArea#optionsScroll {
    background: #FFFcf8;
    border: none;
}
QWidget#optionsViewport, QWidget#optionsBody {
    background: #FFFcf8;
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px 0 2px 0;
}
QScrollBar::handle:vertical {
    background: #E3D9CC;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
    border: none;
    background: transparent;
}
QSplitter::handle {
    background: transparent;
}
"""
