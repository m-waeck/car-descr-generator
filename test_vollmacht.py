# test_vollmacht.py – offline Tests (kein API-Key nötig)
import json

import pymupdf

import vollmacht


def _signature_png(alpha=False):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 80), alpha)
    pix.set_rect(pix.irect, (255, 255, 255, 255) if alpha else (255, 255, 255))
    pix.set_rect(pymupdf.IRect(20, 30, 180, 45), (0, 0, 80, 255) if alpha else (0, 0, 80))
    return pix.tobytes("png")


def test_parse_internal_number():
    assert vollmacht.parse_internal_number("1850 - Freigabe.PDF") == "1850"
    assert vollmacht.parse_internal_number("/tmp/1843 - Freigabe.pdf") == "1843"
    assert vollmacht.parse_internal_number("Freigabe.pdf") is None
    assert vollmacht.parse_internal_number("Freigabe_1850.pdf") == "1850"
    assert vollmacht.parse_internal_number("Freigabe 1846 BMW.PDF") == "1846"


def test_format_hersteller_typ():
    assert vollmacht.format_hersteller_typ("1850", "Opel Astra", "Grau") == "1850 Opel Astra, Grau"
    assert vollmacht.format_hersteller_typ("1850", "Opel Astra", "") == "1850 Opel Astra"
    assert vollmacht.format_hersteller_typ("", "Opel Astra", "  ") == "Opel Astra"


def test_list_speditionen_contains_default():
    assert vollmacht.DEFAULT_SPEDITION in vollmacht.list_speditionen()


def test_extract_uses_text_and_normalizes():
    pdf = pymupdf.open()
    pdf.new_page().insert_text((50, 50), "Fahrgestell-Nummer: VXKFPHNS4R1088716 Ladeort: CAT Automobillogistik " * 2)
    calls = {}

    def fake_llm(message, save_chat, api_key, model, images=None):
        calls["images"] = images
        return json.dumps({"hersteller_typ": "Opel Astra", "fin": "vxkf phns4r1088716", "abhol_firma": "CAT"})

    data, used_vision = vollmacht.extract_vollmacht_data(pdf.tobytes(), fake_llm, "key")
    assert not used_vision and calls["images"] is None
    assert data["fin"] == "VXKFPHNS4R1088716"
    assert data["farbe"] == "" and set(data) == set(vollmacht.DATA_KEYS)


def test_extract_falls_back_to_vision_for_scans():
    pdf = pymupdf.open()
    pdf.new_page()

    def fake_llm(message, save_chat, api_key, model, images=None):
        assert images and images[0].startswith(b"\x89PNG")
        return "{}"

    _, used_vision = vollmacht.extract_vollmacht_data(pdf.tobytes(), fake_llm, "key")
    assert used_vision


def _build(signature):
    return vollmacht.build_vollmacht(
        hersteller_typ="1850 Opel Astra 1.2 Turbo Autom GS, Aluminium Grau",
        fin="VXKFPHNS4R1088716",
        firma="CAT Automobillogistik",
        strasse="Reginawerk 4",
        plz_ort="82275 Emmering",
        spedition="Hess Fahrzeuglogistik GmbH, Landecker Str 4-6, 36251 Bad Hersfeld",
        datum="28.11.2026",
        signature_bytes=signature,
    )


def test_build_vollmacht_is_flat_and_filled():
    for alpha in (False, True):
        doc = pymupdf.open(stream=_build(_signature_png(alpha)), filetype="pdf")
        page = doc[0]
        assert not list(page.widgets())
        text = page.get_text()
        for expected in ["1850 Opel Astra", "VXKFPHNS4R1088716", "CAT Automobillogistik",
                         "Reginawerk 4", "82275 Emmering", "Hess Fahrzeuglogistik", "28.11.2026"]:
            assert expected in text
        assert page.get_images()


def test_signature_without_alpha_gets_transparent_background():
    pix = vollmacht._signature_pixmap(_signature_png(alpha=False))
    assert pix.alpha
    assert pix.pixel(0, 0)[3] == 0       # weißes Papier -> transparent
    assert pix.pixel(50, 35)[3] > 150    # Tinte -> deckend
