"""Certificates, as PDFs: made each time one's downloaded, from the business's template."""

from __future__ import annotations

import io
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from . import clock, content, storage
from .api.settings import get_group, portal_settings
from .config import Place
from .schemas import Strict

FONTS = Path(__file__).parent / "fonts"


class Template(Strict):
    heading: Annotated[str, Field(max_length=60)] = "Certificate of Completion"
    wording: Annotated[str, Field(max_length=100)] = "has successfully completed"
    signer: Annotated[str, Field(max_length=100)] = ""
    signature_file: str = ""
    logo_file: str = ""


def template(conn: sqlite3.Connection) -> Template:
    result: Template = get_group(conn, "certificate", Template)
    return result


def _fonts() -> None:
    if "MSerif" not in pdfmetrics.getRegisteredFontNames():
        for name, file in (("MSerif", "DejaVuSerif.ttf"), ("MSans", "DejaVuSans.ttf")):
            pdfmetrics.registerFont(TTFont(name, FONTS / file))


def _picture(conn: sqlite3.Connection, where: Place, file_id: str) -> ImageReader | None:
    version = content.current_version(conn, file_id) if file_id else None
    if version is None:
        return None
    try:
        return ImageReader(io.BytesIO(storage.read(conn, where, storage.Stored(version["storage"], version["key"]))))
    except Exception:  # a picture that can't be read is left off
        return None


def _centred(c: Canvas, text: str, y: float, font: str, size: float, width: float) -> None:
    """Centred, and made smaller if that's what it takes to fit."""
    mid = landscape(A4)[0] / 2
    while size > 8 and pdfmetrics.stringWidth(text, font, size) > width:
        size -= 0.5
    c.setFont(font, size)
    c.drawCentredString(mid, y, text)


def pdf(conn: sqlite3.Connection, where: Place, cert: dict[str, Any], business: str, verify_url: str) -> bytes:
    _fonts()
    t = template(conn)
    accent = HexColor(portal_settings(conn).accent)
    ink, quiet = HexColor("#2f2a22"), HexColor("#6b6355")
    out = io.BytesIO()
    page: tuple[float, float] = landscape(A4)
    width, height = page
    c = Canvas(out, pagesize=page)
    c.setTitle(f"{cert['course']}: {cert['name']}")
    c.setAuthor(business)
    c.setStrokeColor(accent)
    c.setLineWidth(3)
    c.rect(28, 28, width - 56, height - 56)
    c.setLineWidth(0.8)
    c.rect(36, 36, width - 72, height - 72)

    logo = _picture(conn, where, t.logo_file)
    if logo is not None:
        c.drawImage(logo, width / 2 - 110, height - 135, 220, 70, preserveAspectRatio=True, mask="auto")
    else:
        c.setFillColor(quiet)
        _centred(c, business, height - 105, "MSans", 18, width - 200)
    c.setFillColor(accent)
    _centred(c, t.heading, height - 195, "MSerif", 34, width - 160)
    c.setFillColor(ink)
    _centred(c, cert["name"], height - 262, "MSerif", 30, width - 200)
    c.setLineWidth(0.6)
    c.line(width / 2 - 190, height - 273, width / 2 + 190, height - 273)
    c.setFillColor(quiet)
    _centred(c, t.wording, height - 303, "MSans", 14, width - 200)
    c.setFillColor(ink)
    _centred(c, cert["course"], height - 342, "MSerif", 24, width - 160)
    c.setFillColor(quiet)
    if cert["extra"]:
        _centred(c, cert["extra"], height - 368, "MSans", 12, width - 200)
    d = datetime.fromisoformat(cert["issued_at"]).astimezone(clock.zone(conn))
    _centred(c, f"{d.day} {d:%B %Y}", height - 395, "MSans", 13, width - 200)

    signature = _picture(conn, where, t.signature_file)
    if signature is not None:
        c.drawImage(signature, 80, 100, 180, 60, preserveAspectRatio=True, anchor="sw", mask="auto")
    if t.signer or signature is not None:
        c.line(80, 96, 280, 96)
        c.setFont("MSans", 11)
        c.drawString(80, 80, t.signer or business)
    qr = QrCodeWidget(verify_url)
    x0, y0, x1, y1 = qr.getBounds()
    side = 72
    drawing = Drawing(side, side, transform=[side / (x1 - x0), 0, 0, side / (y1 - y0), 0, 0])
    drawing.add(qr)
    renderPDF.draw(drawing, c, width - 80 - side, 92)
    c.setFont("MSans", 8)
    c.drawRightString(width - 80, 80, f"Certificate {cert['id']}")
    c.drawRightString(width - 80, 68, "Scan to check it's real")
    if cert.get("revoked_at"):
        c.setFillColor(HexColor("#a8322a"))
        _centred(c, "REVOKED", height / 2, "MSans", 60, width)
    c.showPage()
    c.save()
    return out.getvalue()
