"""Le carnet d'entretien en PDF : un récapitulatif, puis toutes les factures, dans l'ordre."""
from __future__ import annotations

import io
import os

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

LARGEUR, HAUTEUR = 595, 842          # A4, en points
MARGE = 40
COLONNES = (("Date", 70), ("Km", 60), ("Catégorie", 120), ("Coût", 70), ("Commentaire", 0))
PIXELS_MAX = (1240, 1754)            # A4 à 150 points par pouce : net à l'impression, sans fichier énorme
LIGNE = {"new_x": XPos.LMARGIN, "new_y": YPos.NEXT}


def _nouveau() -> FPDF:
    pdf = FPDF(format="A4", unit="pt")
    pdf.core_fonts_encoding = "windows-1252"      # accents, €, œ et apostrophes d'iPhone
    pdf.set_margin(MARGE)
    pdf.set_auto_page_break(True, margin=50)
    pdf.add_page()
    return pdf


def _propre(s) -> str:
    """Un signe que la police du PDF ne sait pas dessiner (emoji…) devient « ? »."""
    return str(s or "").encode("cp1252", "replace").decode("cp1252")


def _date(d) -> str:
    return "/".join(reversed((d or "").split("-")))


def _nombre(n, decimales=0) -> str:
    return f"{n:,.{decimales}f}".replace(",", " ").replace(".", ",")


def _recapitulatif(entretiens: list[dict], vehicule: dict | None) -> bytes:
    pdf = _nouveau()
    pdf.set_font("Helvetica", "B", 22)
    pdf.cell(0, 26, "Carnet d'entretien", **LIGNE)
    if vehicule:
        details = [vehicule["nom"], f"{vehicule['marque'] or ''} {vehicule['modele'] or ''}".strip(),
                   vehicule["immatriculation"], str(vehicule["annee"] or "")]
        pdf.set_font("Helvetica", "B", 12)
        pdf.multi_cell(0, 16, _propre(" · ".join(x for x in details if x)), **LIGNE)
    n = len(entretiens)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 14, _propre(f"{n} intervention{'s' if n > 1 else ''} · total "
                            f"{_nombre(sum(e['cout'] or 0 for e in entretiens), 2)} €"), **LIGNE)
    pdf.ln(8)
    pdf.set_font("Helvetica", "", 9)
    largeur = pdf.epw - sum(w for _, w in COLONNES)
    with pdf.table(col_widths=[w or largeur for _, w in COLONNES], line_height=13, padding=(3, 4, 3, 0),
                   borders_layout="HORIZONTAL_LINES", text_align="LEFT") as table:
        table.row([titre for titre, _ in COLONNES])
        for e in entretiens:
            table.row([_date(e["date"]), _nombre(e["km"]) if e["km"] else "-", _propre(e["categorie"] or "-"),
                       f"{_nombre(e['cout'] or 0, 2)} €", _propre(e["commentaire"])])
    return bytes(pdf.output())


def _page_photo(chemin: str, legende: str) -> bytes:
    """Une photo dans le bon sens, entière sur la page."""
    with Image.open(chemin) as photo:
        photo.draft("RGB", PIXELS_MAX)
        photo = ImageOps.exif_transpose(photo).convert("RGB")
    photo.thumbnail(PIXELS_MAX)
    pdf = _nouveau()
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(0, 14, _propre(legende), **LIGNE)
    haut = pdf.get_y() + 6
    pdf.image(photo, x=MARGE, y=haut, w=LARGEUR - 2 * MARGE, h=HAUTEUR - MARGE - haut, keep_aspect_ratio=True)
    return bytes(pdf.output())


def _page_absente(legende: str) -> bytes:
    pdf = _nouveau()
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 14, _propre(f"{legende}\nCette pièce jointe n'a pas pu être ajoutée : fichier absent ou abîmé."), **LIGNE)
    return bytes(pdf.output())


def carnet(entretiens: list[dict], vehicule: dict | None, dossier: str) -> bytes:
    sortie = PdfWriter()

    def ajouter(contenu) -> None:
        for page in list(PdfReader(contenu).pages):
            sortie.add_page(page)

    ajouter(io.BytesIO(_recapitulatif(entretiens, vehicule)))
    for e in entretiens:
        for f in e["fichiers"]:
            chemin = os.path.join(dossier, os.path.basename(f["filename"]))
            legende = f"{_date(e['date'])} - {e['categorie'] or 'Entretien'}"
            try:
                ajouter(chemin if f["mimetype"] == "application/pdf" else io.BytesIO(_page_photo(chemin, legende)))
            except Exception:  # noqa: BLE001 : une facture illisible n'empêche pas les autres de sortir
                ajouter(io.BytesIO(_page_absente(legende)))
    tampon = io.BytesIO()
    sortie.write(tampon)
    return tampon.getvalue()
