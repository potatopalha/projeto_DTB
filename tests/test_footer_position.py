"""O número correto no corpo do documento não comprova a existência de rodapé."""

import pymupdf as fitz
import pytest

import dtb_gerador as dtb


@pytest.mark.parametrize("baseline", [80, 400, 760])
def test_correct_page_label_outside_footer_region_is_rejected(tmp_path, pdf_factory, baseline):
    final = pdf_factory(tmp_path / "corpo.pdf", ["ÍNDICE"])
    with fitz.open(final) as document:
        document[0].insert_text((40, baseline), "Página 1 de 1")
        document.saveIncr()

    ok, statuses = dtb.validate_final_pdf(final, expected_total=1, index_start_0=0)

    assert not ok
    assert any("Rodapé" in line and "REPROVADO" in line for line in statuses)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_footer_position_accepts_rotated_cropped_pages(tmp_path, pdf_factory, rotation):
    source = pdf_factory(tmp_path / "original.pdf", ["ÍNDICE"], page_size=(842, 595))
    with fitz.open(source) as document:
        document[0].set_cropbox(fitz.Rect(20, 30, 822, 565))
        document[0].set_rotation(rotation)
        document.saveIncr()
    final = tmp_path / "final.pdf"
    dtb.stamp_footer(source, final)

    ok, _ = dtb.validate_final_pdf(final, expected_total=1, index_start_0=0)

    assert ok
