"""Abholvollmacht: Daten aus einer Freigabe-PDF extrahieren und die Vollmacht-Vorlage ausfüllen."""
import json
import os
import re

import pymupdf

TEMPLATE_PATH = os.path.join(os.path.dirname(__file__), "templates", "Abholvollmacht_vorlage.pdf")

# Formularfelder der Vorlage
FIELD_SPEDITION = "Dropdown1"
FIELD_HERSTELLER_TYP = "Text2"
FIELD_FIN = "Text3"
FIELD_FIRMA = "Text4"
FIELD_STRASSE = "Text5"
FIELD_PLZ_ORT = "Text6"
FIELD_DATUM = "VK_Datum"

# Position der Unterschrift über dem Stempel (wie in den manuell erstellten Vollmachten)
SIGNATURE_RECT = pymupdf.Rect(375, 700, 475, 765)

DEFAULT_SPEDITION = "Autohaus Siebrecht GmbH, Wiesenstraße 15, 37170 Uslar"

# Unter dieser Textmenge gilt die PDF als Scan -> Vision-Fallback
MIN_TEXT_CHARS = 50

DATA_KEYS = ["hersteller_typ", "fin", "abhol_firma", "abhol_strasse", "abhol_plz_ort", "farbe"]

PROMPT = """Du bekommst eine Fahrzeug-Freigabe (z.B. Transportauftrag, Abholvollmacht, Freigabe-E-Mail) eines Leasinggebers/Verkäufers.
Die Autohalle Müller & Wäcker GbR (Siebenlindenstraße 39, 72108 Rottenburg) ist der Käufer/Empfänger des Fahrzeugs.
Extrahiere die Daten für eine Abholvollmacht und gib ausschließlich JSON mit genau diesen Keys zurück:

- "hersteller_typ": Marke + Modell/Typbezeichnung, kurz und lesbar (z.B. "Opel Astra 1.2 Turbo Autom GS", "KIA Picanto 1.2 Edition 7"). Keine Karosserie-/Motordetails wie ccm, PS, Gangzahl.
- "fin": Fahrzeug-Identifizierungsnummer (17 Zeichen, ohne Leerzeichen).
- "abhol_firma": Firmenname des Ortes, an dem das Fahrzeug abgeholt wird (Ladeort / Abholort / Standort / Standplatz). NICHT der Zustellort und NICHT die Autohalle. Den Ortsnamen nicht an den Firmennamen anhängen (z.B. "CAT Automobillogistik" statt "CAT Automobillogistik Emmering").
- "abhol_strasse": Straße und Hausnummer der Abholadresse.
- "abhol_plz_ort": PLZ und Ort der Abholadresse (z.B. "82275 Emmering").
- "farbe": Fahrzeugfarbe, nur falls explizit angegeben, sonst "".

Der Text kann durch PDF-Extraktion fehlerhaft sein (z.B. fehlende Ligaturen: "Logis cs" = "Logistics", "Bi e" = "Bitte"). Korrigiere solche Fehler.
Fehlt ein Wert, gib "" zurück.
"""


# Ligaturen, die bei der Textextraktion als Sonderzeichen ankommen (z.B. "LogisƟcs")
LIGATURES = {"Ɵ": "ti", "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}


def extract_text(pdf_bytes):
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        text = "\n".join(page.get_text() for page in doc)
    for ligature, replacement in LIGATURES.items():
        text = text.replace(ligature, replacement)
    return text


def render_pages(pdf_bytes, dpi=150, max_pages=3):
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        return [page.get_pixmap(dpi=dpi).tobytes("png") for page in list(doc)[:max_pages]]


def render_preview(pdf_bytes, dpi=100):
    return render_pages(pdf_bytes, dpi=dpi, max_pages=1)[0]


def parse_internal_number(filename):
    """'1850 - Freigabe.pdf' -> '1850'; ohne führende Nummer -> None."""
    match = re.match(r"\s*(\d+)", os.path.basename(filename or ""))
    return match.group(1) if match else None


def format_hersteller_typ(nummer, hersteller_typ, farbe=""):
    text = " ".join(part for part in [str(nummer or "").strip(), hersteller_typ.strip()] if part)
    if farbe and farbe.strip():
        text += f", {farbe.strip()}"
    return text


def _normalize(data):
    result = {key: str(data.get(key) or "").strip() for key in DATA_KEYS}
    result["fin"] = re.sub(r"\s+", "", result["fin"]).upper()
    return result


def extract_vollmacht_data(pdf_bytes, get_json_response, api_key, model="gpt-4o"):
    """Extrahiert die Vollmacht-Daten per LLM. Gibt (data, used_vision) zurück."""
    text = extract_text(pdf_bytes)
    if len(text.strip()) >= MIN_TEXT_CHARS:
        response = get_json_response(f"{PROMPT}\nFreigabe-Text:\n{text}", False, api_key, model)
        used_vision = False
    else:
        response = get_json_response(PROMPT, False, api_key, model, images=render_pages(pdf_bytes))
        used_vision = True
    return _normalize(json.loads(response)), used_vision


def list_speditionen():
    with pymupdf.open(TEMPLATE_PATH) as doc:
        for widget in doc[0].widgets():
            if widget.field_name == FIELD_SPEDITION:
                return list(widget.choice_values)
    return [DEFAULT_SPEDITION]


def _signature_mask(pix):
    """Weißer Hintergrund -> transparent (Graustufen invertiert als Soft-Mask)."""
    gray = pymupdf.Pixmap(pymupdf.csGRAY, pix)
    gray.invert_irect()
    return gray.tobytes("png")


def build_vollmacht(hersteller_typ, fin, firma, strasse, plz_ort, spedition, datum, signature_bytes):
    """Füllt die Vorlage, setzt die Unterschrift und gibt eine flache PDF (bytes) zurück."""
    values = {
        FIELD_SPEDITION: spedition,
        FIELD_HERSTELLER_TYP: hersteller_typ,
        FIELD_FIN: fin,
        FIELD_FIRMA: firma,
        FIELD_STRASSE: strasse,
        FIELD_PLZ_ORT: plz_ort,
        FIELD_DATUM: datum,
    }
    with pymupdf.open(TEMPLATE_PATH) as doc:
        page = doc[0]
        for widget in page.widgets():
            if widget.field_name in values:
                widget.field_value = values[widget.field_name]
                widget.update()

        pix = pymupdf.Pixmap(signature_bytes)
        if pix.alpha:
            page.insert_image(SIGNATURE_RECT, stream=signature_bytes, keep_proportion=True)
        else:
            page.insert_image(SIGNATURE_RECT, stream=signature_bytes, mask=_signature_mask(pix), keep_proportion=True)

        doc.bake()
        return doc.tobytes(garbage=3, deflate=True)
