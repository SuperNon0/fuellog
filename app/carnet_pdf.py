"""Le carnet d'entretien en PDF : un récapitulatif, puis toutes les factures, dans l'ordre."""
from __future__ import annotations

import io
import os

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

from . import metier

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
    return _relier([_recapitulatif(entretiens, vehicule)], entretiens, dossier)


def _relier(pages: list[bytes], entretiens: list[dict], dossier: str) -> bytes:
    """Les pages écrites par FuelLog, puis chaque facture."""
    sortie = PdfWriter()

    def ajouter(contenu) -> None:
        for page in list(PdfReader(contenu).pages):
            sortie.add_page(page)

    for p in pages:
        ajouter(io.BytesIO(p))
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


# ------------------------------------------------------------------ dossier de vente
def dossier_vente(vehicule: dict, pleins: list[dict], entretiens: list[dict], pneus: list[dict], dossier: str,
                  factures: bool) -> bytes:
    """Ce qui rassure un acheteur : le kilométrage dans le temps, la consommation, les pneus, l'entretien."""
    pages = [_presentation(vehicule, pleins, pneus)]
    if entretiens:
        pages.append(_recapitulatif(entretiens, vehicule))
    return _relier(pages, entretiens if factures else [], dossier)


def _releves(pleins: list[dict]) -> list[tuple[str, int]]:
    """Le dernier kilométrage noté chaque mois."""
    mois: dict[str, tuple[str, int]] = {}
    for p in pleins:
        if p["kmDepart"]:
            mois[p["date"][:7]] = (p["date"], p["kmDepart"])
    return list(mois.values())


def _presentation(v: dict, pleins: list[dict], pneus: list[dict]) -> bytes:
    pdf, releves, stats = _nouveau(), _releves(pleins), metier.statistiques(pleins)
    pdf.set_font("Helvetica", "B", 22)
    pdf.cell(0, 28, _propre(f"{v['marque'] or ''} {v['modele'] or ''}".strip() or v["nom"]), **LIGNE)
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 16, _propre(" · ".join(str(x) for x in (v["annee"], v["immatriculation"]) if x)), **LIGNE)
    pdf.ln(10)
    chiffres = []
    if releves:
        km = max(k for k in (x for p in pleins for x in (p["kmDepart"], p["kmTotal"])) if k)
        chiffres.append(("Kilométrage", f"{_nombre(km)} km"))
        if stats["km_par_mois"] and len(releves) > 1:
            chiffres.append(("Roule environ", f"{_nombre(stats['km_par_mois'])} km par mois"))
    if stats["consommation_moyenne_l_100km"]:
        chiffres.append(("Consommation mesurée", f"{_nombre(stats['consommation_moyenne_l_100km'], 1)} L aux 100 km"))
    for p in pneus:
        if p["retire_km"] is None:
            chiffres.append((f"Pneus ({p['position'].lower()})",
                             f"{p['marque']} ".lstrip() + f"posés le {_date(p['pose_le'])}"
                             + (f", {_nombre(p['km'])} km faits" if p["km"] is not None else "")))
    for titre, valeur in chiffres:
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(150, 18, _propre(titre))
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 18, _propre(valeur), **LIGNE)
    if len(releves) > 1:
        pdf.ln(12)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 20, _propre("Kilométrage dans le temps"), **LIGNE)
        _courbe(pdf, releves)
        pdf.set_font("Helvetica", "", 9)
        colonnes = 3
        with pdf.table(line_height=13, padding=(3, 4, 3, 0), borders_layout="HORIZONTAL_LINES", text_align="LEFT") as table:
            table.row(["Date", "Kilométrage"] * colonnes)
            hauteur = -(-len(releves) // colonnes)
            for i in range(hauteur):
                cases = [releves[i + c * hauteur] if i + c * hauteur < len(releves) else None for c in range(colonnes)]
                table.row([x for r in cases for x in ((_date(r[0]), f"{_nombre(r[1])} km") if r else ("", ""))])
    pdf.ln(10)
    pdf.set_font("Helvetica", "", 9)
    pdf.multi_cell(0, 13, _propre("Relevés notés par le propriétaire à chaque passage à la pompe, avec FuelLog."), **LIGNE)
    return bytes(pdf.output())


def _courbe(pdf: FPDF, releves: list[tuple[str, int]]) -> None:
    from datetime import date
    jours = [date.fromisoformat(d[:10]).toordinal() for d, _ in releves]
    kms = [k for _, k in releves]
    if jours[-1] == jours[0] or max(kms) == min(kms):
        return
    x0, y0, largeur, hauteur = pdf.l_margin, pdf.get_y() + 6, pdf.epw, 110
    points = [(x0 + (j - jours[0]) / (jours[-1] - jours[0]) * largeur,
               y0 + hauteur - (k - min(kms)) / (max(kms) - min(kms)) * hauteur) for j, k in zip(jours, kms)]
    pdf.set_draw_color(210, 210, 210)
    pdf.line(x0, y0 + hauteur, x0 + largeur, y0 + hauteur)
    pdf.set_draw_color(60, 60, 60)
    pdf.set_line_width(1.6)
    pdf.polyline(points)
    pdf.set_line_width(.6)
    pdf.set_y(y0 + hauteur + 12)
