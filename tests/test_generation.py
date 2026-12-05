from __future__ import annotations

from pathlib import Path

import fitz
from pypdf import PdfReader

from dtb_gerador import (
    FINAL_FILENAME,
    FAILURE_REPORT_FILENAME,
    UNIDENTIFIED_REPORT_FILENAME,
    VALIDATION_REPORT_FILENAME,
    gerar_databook,
    validar_databook,
)
from conftest import sha256


def test_full_generation_creates_valid_databook_and_reports(synthetic_databook):
    root, output = synthetic_databook
    source_files = sorted(root.rglob("*.pdf"))
    before = {path: sha256(path) for path in source_files}

    final_path = gerar_databook(root, output)

    assert final_path == output / FINAL_FILENAME
    assert final_path.is_file()
    assert {path: sha256(path) for path in source_files} == before

    with fitz.open(final_path) as document:
        assert document.page_count == 9
        text = "\n".join(page.get_text() for page in document)
        assert "ÍNDICE" in text
        assert "FABRICANTE:" in text
        assert "Fabricante Teste" in text
        assert "Página 1 de 9" in text
        assert "Página 9 de 9" in text

        # O índice vem logo após a capa e os documentos preservam a ordem definida.
        assert text.index("CAPA PRINCIPAL") < text.index("ÍNDICE")
        assert text.index("MANUAL 2") < text.index("MANUAL 10")
        assert text.index("FABRICANTE UM") < text.index("FABRICANTE DOIS")

    assert len(PdfReader(str(final_path)).pages) == 9
    assert validar_databook(final_path, expected_total=9, index_start_0=1)

    for filename in (
        FAILURE_REPORT_FILENAME,
        UNIDENTIFIED_REPORT_FILENAME,
        VALIDATION_REPORT_FILENAME,
    ):
        assert (output / filename).is_file()

    unidentified = (output / UNIDENTIFIED_REPORT_FILENAME).read_text(encoding="utf-8")
    validation = (output / VALIDATION_REPORT_FILENAME).read_text(encoding="utf-8")
    assert "Todos os PDFs de fabricantes" in unidentified
    assert "APROVADO" in validation


def test_generation_reports_non_pdf_and_unidentified_file(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    output = tmp_path / "saida"
    pdf_factory(root / "00_capa" / "capa.pdf", ["capa"])
    pdf_factory(root / "Fabricante Teste" / "documento sem metadados.pdf", ["doc"])
    (root / "Fabricante Teste" / "observacao.txt").write_text("fictício", encoding="utf-8")

    gerar_databook(root, output)

    failures = (output / FAILURE_REPORT_FILENAME).read_text(encoding="utf-8")
    unidentified = (output / UNIDENTIFIED_REPORT_FILENAME).read_text(encoding="utf-8")
    assert "observacao.txt" in failures
    assert "documento sem metadados.pdf" in unidentified


def test_public_validator_rejects_wrong_page_count(synthetic_databook):
    root, output = synthetic_databook
    final_path = gerar_databook(root, output)

    assert not validar_databook(final_path, expected_total=999, index_start_0=1)


def test_public_validator_rejects_missing_file(tmp_path):
    assert not validar_databook(tmp_path / "inexistente.pdf", expected_total=1)
