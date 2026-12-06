"""Print, print preview and PDF export for every drawing workspace.

Each page is one drawing (schematic, board, electrical sheet, panel, fluid circuit, or a picture of the workspace when
it has no 2D drawing), fitted on A4/A3 landscape with a title strip. The PDF gets one bookmark per page and the
project name, title and author fields. Notes and revision clouds print with their drawing.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import time  # dates on the title strip
from pathlib import Path  # files

from PySide6.QtCore import QMarginsF, QPointF, QRectF, Qt  # geometry
from PySide6.QtGui import QColor, QFont, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen  # drawing and PDF
from PySide6.QtWidgets import QGraphicsView, QWidget  # sources

from .edit_tools import paint_annotations, views_of  # notes and clouds, and the views of a page

FOOTER = "Axiom Studio drawing. Engineering aid only: check before use; not a certified or approved drawing."  # honest line on every page
STRIP_MM = 14.0  # title strip height


def pages_of(page) -> list[tuple[str, object]]:  # (title, source) to print for a workspace page
    if hasattr(page, "print_pages"):  # the workspace says what to print
        return list(page.print_pages())  # its list
    views = views_of(page)  # its 2D drawings
    if views:  # has drawings
        return views  # print them
    target = getattr(page, "canvas", page)  # the centre area, or the whole page
    return [(getattr(getattr(page, "spec", None), "title", "Workspace"), target)]  # a picture of it


def _source_rect(src) -> QRectF:  # what part of the scene to print
    scene = src.scene()  # scene
    rect = scene.itemsBoundingRect()  # everything drawn
    return rect.adjusted(-2, -2, 2, 2) if not rect.isEmpty() else scene.sceneRect()  # small margin


def render_page(p: QPainter, page_rect: QRectF, title: str, src, info: dict, number: int, total: int) -> None:  # one drawing plus its title strip
    dpmm = p.device().logicalDpiX() / 25.4  # device pixels per mm
    strip = STRIP_MM * dpmm  # strip height
    area = QRectF(page_rect.left(), page_rect.top(), page_rect.width(), page_rect.height() - strip - 2 * dpmm)  # drawing area
    if isinstance(src, QGraphicsView):  # a drawing
        srect = _source_rect(src)  # scene part
        s = min(area.width() / max(srect.width(), 1e-6), area.height() / max(srect.height(), 1e-6))  # fit scale
        target = QRectF(area.left(), area.top(), srect.width() * s, srect.height() * s)  # drawn size
        target.moveCenter(area.center())  # centred
        src.scene().render(p, target, srect, Qt.KeepAspectRatio)  # the drawing itself
        ov = getattr(src, "_axiom_overlay", None)  # notes and clouds on this drawing
        if ov is not None and ov.annotations():  # some
            to_px = lambda x, y: QPointF(target.left() + (x - srect.left()) * s, target.top() + (y - srect.top()) * s)  # scene -> page
            paint_annotations(p, ov.annotations(), to_px, s / 4)  # print them
    elif isinstance(src, QWidget):  # a workspace without a 2D drawing: its picture
        pix = src.grab()  # screenshot of the widget
        if not pix.isNull():  # has pixels
            img = pix.scaled(int(area.width()), int(area.height()), Qt.KeepAspectRatio, Qt.SmoothTransformation)  # fit
            p.drawPixmap(QPointF(area.left() + (area.width() - img.width()) / 2, area.top()), img)  # draw
    y = page_rect.bottom() - strip  # strip top
    p.setPen(QPen(QColor("#202020"), max(1.0, 0.3 * dpmm)))  # frame line
    p.drawRect(QRectF(page_rect.left(), y, page_rect.width(), strip))  # strip box
    font = QFont("DejaVu Sans")  # font with a real text layer in PDFs
    font.setPixelSize(int(3.2 * dpmm))  # about 9 pt
    p.setFont(font)  # use it
    p.setPen(QColor("#202020"))  # text
    cols = [f"Project: {info.get('project', '')}", f"Workspace: {info.get('workspace', '')}", f"Drawing: {title}", f"Date: {info.get('date', '')}", f"Page {number} of {total}"]  # strip fields
    w = page_rect.width() / len(cols)  # column width
    for i, text in enumerate(cols):  # each field
        p.drawText(QRectF(page_rect.left() + i * w + 2 * dpmm, y + 1 * dpmm, w - 3 * dpmm, strip / 2), Qt.AlignLeft | Qt.AlignVCenter, text)  # field
    small = QFont(font)  # footer font
    small.setPixelSize(int(2.4 * dpmm))  # smaller
    p.setFont(small)  # use it
    p.setPen(QColor("#555555"))  # grey
    p.drawText(QRectF(page_rect.left() + 2 * dpmm, y + strip / 2, page_rect.width() - 4 * dpmm, strip / 2), Qt.AlignLeft | Qt.AlignVCenter, FOOTER)  # honest line


def export_pdf(pages: list[tuple[str, object]], path: str | Path, info: dict | None = None, paper: str = "A4") -> Path:  # write a PDF with bookmarks
    path = Path(path)  # normalise
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    info = {"date": time.strftime("%Y-%m-%d"), **(info or {})}  # fields
    writer = QPdfWriter(str(path))  # PDF file
    writer.setResolution(300)  # print quality
    writer.setPageSize(QPageSize(QPageSize.A3 if paper == "A3" else QPageSize.A4))  # paper
    writer.setPageOrientation(QPageLayout.Landscape)  # drawings are landscape
    writer.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Millimeter)  # margins
    writer.setTitle(f"{info.get('project', 'Axiom Studio')} - {info.get('workspace', '')}")  # PDF title
    writer.setCreator("Axiom Studio")  # creator field
    p = QPainter(writer)  # painter
    for i, (title, src) in enumerate(pages, 1):  # each page
        if i > 1:  # after the first
            writer.newPage()  # next page
        rect = QRectF(writer.pageLayout().paintRectPixels(writer.resolution()))  # printable area
        render_page(p, QRectF(0, 0, rect.width(), rect.height()), title, src, info, i, len(pages))  # draw
    p.end()  # finish the file
    add_bookmarks(path, [t for t, _s in pages], info)  # one bookmark per page
    return path  # file


def add_bookmarks(path: Path, titles: list[str], info: dict) -> None:  # PDF outline (bookmarks) and document info, with pypdf
    try:  # pypdf ships with the app; a source build may lack it
        from pypdf import PdfReader, PdfWriter  # PDF editing
    except ImportError:  # not installed
        return  # PDF stays without bookmarks
    reader = PdfReader(str(path))  # read back
    out = PdfWriter()  # new file
    for pg in reader.pages:  # copy pages
        out.add_page(pg)  # page
    for i, title in enumerate(titles[: len(reader.pages)]):  # bookmarks
        out.add_outline_item(title, i)  # jump to page i
    out.add_metadata({"/Title": f"{info.get('project', '')} - {info.get('workspace', '')}", "/Producer": "Axiom Studio", "/Subject": FOOTER})  # info
    with open(path, "wb") as fh:  # overwrite
        out.write(fh)  # write


def print_pages(pages: list[tuple[str, object]], info: dict, parent=None, preview: bool = True) -> bool:  # send to a printer, with an optional preview first
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrintPreviewDialog  # loaded only when used
    printer = QPrinter(QPrinter.HighResolution)  # printer
    printer.setPageOrientation(QPageLayout.Landscape)  # drawings are landscape
    info = {"date": time.strftime("%Y-%m-%d"), **info}  # fields

    def paint(prn) -> None:  # draw every page on the printer (also used by the preview)
        p = QPainter(prn)  # painter
        for i, (title, src) in enumerate(pages, 1):  # each page
            if i > 1:  # after the first
                prn.newPage()  # next sheet
            r = prn.pageLayout().paintRectPixels(prn.resolution())  # printable area
            render_page(p, QRectF(0, 0, r.width(), r.height()), title, src, info, i, len(pages))  # draw
        p.end()  # done

    if preview:  # Print preview
        dlg = QPrintPreviewDialog(printer, parent)  # preview window with its own Print button
        dlg.paintRequested.connect(paint)  # draw on request
        return dlg.exec() == QPrintPreviewDialog.Accepted  # printed or closed
    dlg = QPrintDialog(printer, parent)  # printer choice
    if dlg.exec() != QPrintDialog.Accepted:  # cancelled
        return False  # nothing printed
    paint(printer)  # print
    return True  # sent
