from __future__ import annotations

from pathlib import Path
import os

import fitz
import pytest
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


@pytest.mark.parametrize("destination", [".", "00_capa", "01_manuais", "04_documentos", "Fabricante Teste", "Fabricante Teste/subpasta"])
def test_generation_rejects_output_in_input_folders(synthetic_databook, destination):
    root, _ = synthetic_databook
    before = {p: sha256(p) for p in root.rglob("*") if p.is_file()}
    output = root / destination
    existed = output.exists()

    with pytest.raises(ValueError, match="saída"):
        gerar_databook(root, output)

    assert {p: sha256(p) for p in root.rglob("*") if p.is_file()} == before
    assert output.exists() == existed


def test_generation_can_repeat_in_dedicated_internal_output(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    cover = pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    before = sha256(cover)
    output = root / "SAIDA"

    gerar_databook(root, output)
    final = gerar_databook(root, output)

    assert sha256(cover) == before
    assert validar_databook(final, expected_total=2, index_start_0=1)


def test_generation_rejects_source_named_like_final_pdf(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    original = pdf_factory(root / "Fabricante Teste" / FINAL_FILENAME, ["ORIGINAL"])
    before = sha256(original)

    with pytest.raises(ValueError, match="saída"):
        gerar_databook(root, original.parent)

    assert sha256(original) == before


@pytest.mark.parametrize("filename", [FINAL_FILENAME, "Databook_Final.tmp.pdf", FAILURE_REPORT_FILENAME])
@pytest.mark.parametrize("link_kind", ["symbolic", "hard"])
def test_generation_rejects_output_links_to_inputs(tmp_path, pdf_factory, filename, link_kind):
    root = tmp_path / "entrada"
    original = pdf_factory(root / "00_capa" / "capa.pdf", ["ORIGINAL"])
    before = sha256(original)
    output = tmp_path / "saida"
    output.mkdir()
    target = output / filename
    if link_kind == "symbolic":
        target.symlink_to(original)
    else:
        os.link(original, target)

    with pytest.raises(ValueError, match="saída"):
        gerar_databook(root, output)

    assert sha256(original) == before


def test_generation_rejects_external_final_without_reports(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    original = pdf_factory(tmp_path / "saida" / FINAL_FILENAME, ["ORIGINAL"])
    before = sha256(original)

    with pytest.raises(ValueError, match="saída"):
        gerar_databook(root, original.parent)

    assert sha256(original) == before


def test_generation_preserves_documents_with_tied_natural_keys(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    for name in ["arquivo1.pdf", "arquivo01.pdf", "ARQUIVO1.pdf"]:
        pdf_factory(root / "01_manuais" / name, [name])

    final = gerar_databook(root, tmp_path / "saida")

    with fitz.open(final) as doc:
        assert doc.page_count == 5
        assert [doc[i].get_text().splitlines()[0] for i in range(2, 5)] == [
            "arquivo01.pdf", "ARQUIVO1.pdf", "arquivo1.pdf",
        ]
