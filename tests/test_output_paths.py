"""Política de saída: somente a raiz é proibida; a saída não é entrada."""

import shutil

import pymupdf as fitz
import pytest

import dtb_gerador as dtb
from conftest import sha256


@pytest.mark.parametrize("destination,expected_pages", [
    ("01_manuais", 4), ("02_projetos", 5), ("03_ensaios", 5),
    ("04_documentos", 5), ("Fabricante Teste", 3),
    ("Fabricante Teste/subpasta", 5), ("resultados/interna", 5), ("../externa", 5),
])
def test_any_non_root_output_is_allowed_and_ignored_as_input(
    tmp_path, pdf_factory, destination, expected_pages,
):
    root = tmp_path / "entrada"
    cover = pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    pdf_factory(root / "01_manuais" / "manual.pdf", ["MANUAL"])
    pdf_factory(root / "Fabricante Teste" / "(MOD) Documento.pdf", ["FABRICANTE"])
    output = (root / destination).resolve()
    ignored = pdf_factory(output / "anterior.pdf", ["DOCUMENTO DA SAIDA"])
    note = output / "observacao.txt"
    note.write_text("Texto fictício a preservar.", encoding="utf-8")
    before = {path: sha256(path) for path in (cover, ignored, note)}

    for _ in range(2):
        final = dtb.gerar_databook(root, output)
        with fitz.open(final) as document:
            assert document.page_count == expected_pages
            assert "DOCUMENTO DA SAIDA" not in " ".join(page.get_text() for page in document)
        assert dtb.validar_databook(final, expected_total=expected_pages, index_start_0=1)

    assert {path: sha256(path) for path in before} == before


def test_output_equal_to_cover_is_excluded_and_missing_cover_is_reported(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    cover = pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    before = sha256(cover)
    dtb.validate_output_directory(root, cover.parent)

    with pytest.raises(FileNotFoundError, match="00_capa"):
        dtb.gerar_databook(root, cover.parent)

    assert sha256(cover) == before
    assert not (cover.parent / dtb.FINAL_FILENAME).exists()


@pytest.mark.parametrize("filename", [
    dtb.FINAL_FILENAME, dtb.FAILURE_REPORT_FILENAME, dtb.UNIDENTIFIED_REPORT_FILENAME,
    dtb.VALIDATION_REPORT_FILENAME, "Databook_Final.tmp.pdf",
])
def test_existing_result_or_temporary_file_does_not_block_generation(tmp_path, pdf_factory, filename):
    root, output = tmp_path / "entrada", tmp_path / "saida"
    pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    output.mkdir()
    (output / filename).write_bytes(b"Resultado sintetico anterior, incompleto ou editado.")

    final = dtb.gerar_databook(root, output)

    assert dtb.validar_databook(final, expected_total=2, index_start_0=1)
    report = (output / dtb.VALIDATION_REPORT_FILENAME).read_text(encoding="utf-8")
    assert "CONTROLE_INTEGRIDADE" not in report
    assert not (output / "Databook_Final.tmp.pdf").exists()


def test_copied_and_edited_output_can_be_reused_without_integrity_control(tmp_path, pdf_factory):
    root, output = tmp_path / "entrada", tmp_path / "saida"
    source = pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    before = sha256(source)
    dtb.gerar_databook(root, output)
    copied = tmp_path / "copia"
    shutil.copytree(output, copied)
    (copied / dtb.VALIDATION_REPORT_FILENAME).write_text("Relatório editado.", encoding="utf-8")

    final = dtb.gerar_databook(root, copied)

    assert dtb.validar_databook(final, expected_total=2, index_start_0=1)
    assert sha256(source) == before


def test_link_to_root_is_also_rejected(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    source = pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    alias = tmp_path / "atalho"
    alias.symlink_to(root, target_is_directory=True)

    with pytest.raises(ValueError, match="saída"):
        dtb.gerar_databook(root, alias)

    assert not (root / dtb.FINAL_FILENAME).exists()
    assert source.is_file()
