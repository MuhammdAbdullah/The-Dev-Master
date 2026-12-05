"""Design tokens from the Axiom Studio design canvas, turned into a Qt style sheet."""  # module purpose

from __future__ import annotations  # allow modern type hints

DARK = {  # dark graphite chrome (default)
    "bg": "#0E1014",  # window ground
    "panel": "#151820",  # panels and docks
    "raised": "#1E2330",  # buttons and hovered rows
    "border": "#2A3040",  # dividers
    "text": "#E7EAF0",  # main text
    "muted": "#A9B1BF",  # secondary text
    "accent": "#4CC9F0",  # primary action
    "onAccent": "#061318",  # text on the accent colour
    "danger": "#E5484D",  # E-stop, errors (red is reserved for danger)
    "ok": "#7FE6A2",  # running (green)
    "warn": "#F8C46A",  # warnings
    "canvas": "#0B0D11",  # editor canvases stay dark in both themes
}  # end dark tokens

LIGHT = {  # full light theme
    "bg": "#F6F7F9",  # window ground
    "panel": "#FFFFFF",  # panels and docks
    "raised": "#EEF0F4",  # buttons and hovered rows
    "border": "#D9DDE5",  # dividers
    "text": "#12151B",  # main text
    "muted": "#535C6B",  # secondary text
    "accent": "#0891B2",  # primary action
    "onAccent": "#FFFFFF",  # text on the accent colour
    "danger": "#D92D33",  # E-stop, errors
    "ok": "#14672F",  # running
    "warn": "#7A4A06",  # warnings
    "canvas": "#0B0D11",  # canvases stay dark
}  # end light tokens


def tokens(theme: str) -> dict[str, str]:  # pick the token set for a theme name
    return LIGHT if theme == "light" else DARK  # dark is the default


def stylesheet(theme: str) -> str:  # build the Qt style sheet for the whole app
    t = tokens(theme)  # active tokens
    return f"""
    QWidget {{ background: {t['bg']}; color: {t['text']}; font-family: Inter, 'Segoe UI', sans-serif; font-size: 13px; }}
    QMenuBar, QMenu {{ background: {t['panel']}; color: {t['text']}; }}
    QMenu::item:selected, QMenuBar::item:selected {{ background: {t['raised']}; }}
    #Rail {{ background: {t['panel']}; border-right: 1px solid {t['border']}; }}
    #RailGroup {{ color: {t['muted']}; font-size: 10px; font-weight: 600; letter-spacing: 1px; padding: 6px 0 2px 0; }}
    #RailButton {{ background: transparent; border: 0; border-left: 3px solid transparent; border-radius: 0; color: {t['muted']}; text-align: left; padding: 0 10px; min-height: 32px; }}
    #RailButton:hover {{ background: {t['raised']}; color: {t['text']}; }}
    #TopBar {{ background: {t['panel']}; border-bottom: 1px solid {t['border']}; }}
    #Breadcrumb {{ background: transparent; border: 0; font-weight: 600; font-size: 14px; }}
    #Muted {{ color: {t['muted']}; }}
    #Panel {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 12px; }}
    #Canvas {{ background: {t['canvas']}; color: #E7EAF0; }}
    QPushButton {{ background: {t['raised']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 0 14px; min-height: 32px; }}
    QPushButton:hover {{ border-color: {t['accent']}; }}
    QPushButton:disabled {{ color: {t['muted']}; }}
    #Primary {{ background: {t['accent']}; color: {t['onAccent']}; border: 0; font-weight: 600; }}
    #Primary:disabled {{ background: {t['raised']}; color: {t['muted']}; }}
    QLabel, QCheckBox {{ background: transparent; }}
    #Danger {{ background: {t['danger']}; color: #FFFFFF; border: 0; font-weight: 600; }}
    QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {t['bg']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 4px 8px; }}
    QTabWidget::pane {{ border: 0; border-top: 1px solid {t['border']}; }}
    QTabBar::tab {{ background: transparent; color: {t['muted']}; padding: 6px 12px; border: 0; }}
    QTabBar::tab:selected {{ color: {t['text']}; border-bottom: 2px solid {t['accent']}; }}
    QTreeWidget, QListWidget, QTableWidget {{ background: {t['panel']}; border: 0; }}
    QHeaderView::section {{ background: {t['panel']}; color: {t['muted']}; border: 0; padding: 4px; }}
    QSplitter::handle {{ background: {t['border']}; }}
    #Mono {{ font-family: 'JetBrains Mono', Consolas, monospace; }}
    #AssistantButton {{ background: {t['accent']}; color: {t['onAccent']}; border-radius: 24px; padding: 0; font-weight: 700; }}
    #Status_ok {{ color: {t['ok']}; }}
    #Status_warn {{ color: {t['warn']}; }}
    #Status_danger {{ color: {t['danger']}; }}
    """  # end of style sheet (one rule per line, written as CSS)
