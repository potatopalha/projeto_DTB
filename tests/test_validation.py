from pathlib import Path

import fitz
import pytest

from dtb_gerador import validate_final_pdf
from conftest import create_pdf


def test_validate_final_pdf_accepts_synthetic_pdf_with_index_and_footer(tmp_path):
    source = tmp_path / "source.pdf"
    final = tmp_path / "final.pdf"
    create_pdf(source, ["ÍNDICE", "conteúdo"])
    document = fitz.open(source)
    for number, page in enumerate(document, start=1):
        page.insert_text((40, 800), f"Página {number} de 2")
    document.save(final)
    document.close()

    ok, statuses = validate_final_pdf(final, expected_total=2, index_start_0=0)

    assert ok
    assert any("Leitura independente com pypdf" in line for line in statuses)


def test_validate_final_pdf_rejects_pdf_without_index_or_footer(tmp_path, pdf_factory):
    final = tmp_path / "sem-validacoes.pdf"
    pdf_factory(final, ["conteúdo sem sumário", "outro conteúdo"])

    ok, statuses = validate_final_pdf(final, expected_total=2, index_start_0=0)

    assert not ok
    assert any("índice" in line.lower() and "REPROVADO" in line for line in statuses)
    assert any("Rodapé" in line and "REPROVADO" in line for line in statuses)


def test_validate_final_pdf_rejects_wrong_page_count(tmp_path, pdf_factory):
    final = tmp_path / "um.pdf"
    pdf_factory(final, ["ÍNDICE", "Página 2 de 2"])

    ok, statuses = validate_final_pdf(final, expected_total=3, index_start_0=0)

    assert not ok
    assert any("Páginas:" in line and "REPROVADO" in line for line in statuses)


@pytest.mark.parametrize("label", ["Página de exemplo", "Página 2 de 1", "Página 1 de 9", "Página 1 de 10"])
def test_validator_rejects_incorrect_footer(tmp_path, pdf_factory, label):
    final = pdf_factory(tmp_path / "final.pdf", [f"ÍNDICE - {label}"])

    ok, statuses = validate_final_pdf(final, expected_total=1, index_start_0=0)

    assert not ok
    assert any("Rodapé" in line and "REPROVADO" in line for line in statuses)
