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
    "canvasText": "#E7EAF0",  # text drawn on the canvas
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
    "canvasText": "#E7EAF0",  # text drawn on the canvas
}  # end light tokens


def _theme(base: dict[str, str], **changes: str) -> dict[str, str]:  # a token set built from a base set
    out = dict(base)  # copy
    out.update(changes)  # override
    return out  # tokens


# Workspace themes: colours in the spirit of the tool each workspace follows (our own values; no copied artwork, logos or icons)
WORKSPACE_THEMES: dict[str, tuple[str, dict[str, str]]] = {  # workspace id -> (name, tokens)
    "pcb": ("EDA dark", _theme(DARK, bg="#25272B", panel="#2D3035", raised="#3A3E45", border="#474C55", accent="#E8A33D", onAccent="#1A1206", canvas="#0A0A0C")),  # board/schematic editors: dark grey with amber accent
    "si": ("EDA dark", _theme(DARK, bg="#25272B", panel="#2D3035", raised="#3A3E45", border="#474C55", accent="#E8A33D", onAccent="#1A1206", canvas="#0A0A0C")),  # same family as PCB
    "sim": ("Simulator classic", _theme(LIGHT, bg="#ECEEF1", panel="#F8F9FA", raised="#E1E4E8", accent="#2563EB", canvas="#FFFFFF", canvasText="#111827")),  # white plot paper on grey chrome
    "firmware": ("IDE dark", _theme(DARK, bg="#1E1F22", panel="#25262A", raised="#323438", border="#3C3F45", accent="#3B8EEA", onAccent="#FFFFFF", canvas="#1B1C1F")),  # code editor dark
    "hmi": ("Screen designer dark", _theme(DARK, bg="#202329", panel="#282C33", raised="#343943", border="#41474F", accent="#2FB5A8", onAccent="#04110F", canvas="#16181C")),  # dark with teal accent
    "cad": ("CAD light grey", _theme(LIGHT, bg="#E9EBEE", panel="#F4F5F7", raised="#DDE1E6", border="#C5CBD3", accent="#2F6FD6", canvas="#F3F4F6", canvasText="#1F2937")),  # light grey chrome, soft grey 3D background
    "analysis": ("CAD light grey", _theme(LIGHT, bg="#E9EBEE", panel="#F4F5F7", raised="#DDE1E6", border="#C5CBD3", accent="#2F6FD6", canvas="#F3F4F6", canvasText="#1F2937")),  # same family as CAD
    "docs": ("Drawing light", _theme(LIGHT, bg="#EEF0F2", panel="#FFFFFF", raised="#E3E6EA", accent="#2F6FD6", canvas="#FFFFFF", canvasText="#111827")),  # paper white
    "parts": ("Drawing light", _theme(LIGHT, bg="#EEF0F2", panel="#FFFFFF", raised="#E3E6EA", accent="#2F6FD6", canvas="#FFFFFF", canvasText="#111827")),  # paper white
    "plc": ("PLC engineering light", _theme(LIGHT, bg="#E6EBEF", panel="#F7F9FA", raised="#D9E1E7", border="#BCC7D0", accent="#00838F", canvas="#FFFFFF", canvasText="#0F172A")),  # light grey-blue with teal accent
    "wiring": ("Electrical drawing light", _theme(LIGHT, bg="#ECEFF2", panel="#FFFFFF", raised="#DFE4EA", accent="#B45309", canvas="#FFFFFF", canvasText="#111827")),  # white sheets
    "fluid": ("Fluid circuit light", _theme(LIGHT, bg="#ECEFF2", panel="#FFFFFF", raised="#DFE4EA", accent="#1D4ED8", canvas="#FFFFFF", canvasText="#111827")),  # white circuit sheets
    "factory": ("Factory scene dark", _theme(DARK, bg="#1A212B", panel="#212A36", raised="#2C3746", border="#38455A", accent="#F5A524", onAccent="#1A1206", canvas="#141A22")),  # blue-grey with amber
    "robotics": ("Robot view dark", _theme(DARK, bg="#26282B", panel="#2E3135", raised="#3A3E43", border="#4A4F56", accent="#38BDF8", canvas="#303338")),  # mid-grey 3D background
    "instruments": ("Bench dark", _theme(DARK, bg="#14171C", panel="#1B1F26", raised="#262B34", accent="#FB923C", onAccent="#1A0E04", canvas="#05070A")),  # black screens with orange accent
}  # end of workspace themes


def workspace_tokens(workspace_id: str, settings_theme: str, per_workspace: bool) -> dict[str, str]:  # tokens a workspace page should use
    if per_workspace and workspace_id in WORKSPACE_THEMES:  # familiar theme for this workspace
        return WORKSPACE_THEMES[workspace_id][1]  # its tokens
    return tokens(settings_theme)  # the one global theme


def tokens(theme: str) -> dict[str, str]:  # pick the token set for a theme name
    return LIGHT if theme == "light" else DARK  # dark is the default


def stylesheet(theme: str | dict) -> str:  # build the Qt style sheet (theme name for the app, or a token set for one workspace page)
    t = theme if isinstance(theme, dict) else tokens(theme)  # active tokens
    return f"""
    QWidget {{ background: {t['bg']}; color: {t['text']}; font-family: Inter, 'Segoe UI', sans-serif; font-size: 13px; }}
    QMenuBar, QMenu {{ background: {t['panel']}; color: {t['text']}; }}
    QMenu::item:selected, QMenuBar::item:selected {{ background: {t['raised']}; }}
    #Rail {{ background: {t['panel']}; border-right: 1px solid {t['border']}; }}
    #RailGroup {{ color: {t['muted']}; font-size: 9px; font-weight: 600; padding: 6px 0 1px 0; }}
    #RailButton {{ background: transparent; border: 0; border-left: 3px solid transparent; border-radius: 6px; color: {t['muted']}; font-size: 10px; padding: 2px; }}
    #RailButton:hover {{ background: {t['raised']}; color: {t['text']}; }}
    #TopBar {{ background: {t['panel']}; border-bottom: 1px solid {t['border']}; }}
    #Breadcrumb {{ background: transparent; border: 0; font-weight: 600; font-size: 14px; }}
    #Muted {{ color: {t['muted']}; }}
    #Panel {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 12px; }}
    #Canvas {{ background: {t['canvas']}; color: {t['canvasText']}; }}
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
