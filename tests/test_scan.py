from pathlib import Path

import pytest

from dtb_gerador import scan_structure


def test_scan_classifies_folders_and_preserves_natural_order(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    output = tmp_path / "saida"
    pdf_factory(root / "00_CAPA" / "capa.pdf", ["capa"])
    pdf_factory(root / "01_manuais" / "arquivo10.pdf", ["manual 10"])
    pdf_factory(root / "01_manuais" / "arquivo2.pdf", ["manual 2"])
    pdf_factory(root / "03_ensaios" / "ensaio.pdf", ["ensaio"])
    pdf_factory(root / "04_2_extra" / "extra2.pdf", ["extra 2"])
    pdf_factory(root / "04_10_extra" / "extra10.pdf", ["extra 10"])
    pdf_factory(root / "Fabricante Teste" / "(M-2) doc dois.pdf", ["dois"])
    pdf_factory(root / "Fabricante Teste" / "(M-1) doc um.pdf", ["um"])
    (root / "01_manuais" / "leia-me.txt").write_text("sintético", encoding="utf-8")
    (root / "01_manuais" / "subpasta").mkdir()
    pdf_factory(root / "nao_deve_entrar.pdf", ["raiz"])

    result = scan_structure(root, output)

    assert [item.path.name for item in result.manuals] == ["arquivo2.pdf", "arquivo10.pdf"]
    assert [item.path.name for item in result.extras] == ["extra2.pdf", "extra10.pdf"]
    assert [item.path.name for item in result.manufacturers[0].files] == [
        "(M-1) doc um.pdf",
        "(M-2) doc dois.pdf",
    ]
    assert len(result.ignored_non_pdf) == 1
    assert all("subpasta" not in str(path) for path, _ in result.failed_pdfs)
    assert any(path.name == "nao_deve_entrar.pdf" for path, _ in result.failed_pdfs)


def test_scan_uses_fallback_and_reports_unidentified_metadata(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["capa"])
    document = root / "Fabricante Teste" / "documento sem padrão.pdf"
    pdf_factory(document, ["documento"])

    result = scan_structure(root, tmp_path / "saida")
    item = result.manufacturers[0].files[0]

    assert item.model == "Fabricante Teste"
    assert item.metadata_identified is False
    assert result.unidentified[0][0] == document


def test_scan_rejects_missing_root_and_missing_cover(tmp_path):
    with pytest.raises(FileNotFoundError, match="Pasta raiz"):
        scan_structure(tmp_path / "inexistente", tmp_path / "saida")

    root = tmp_path / "entrada"
    root.mkdir()
    with pytest.raises(FileNotFoundError, match="00_capa"):
        scan_structure(root, tmp_path / "saida")


def test_scan_rejects_cover_without_valid_pdf(tmp_path, empty_pdf_factory):
    root = tmp_path / "entrada"
    empty_pdf_factory(root / "00_capa" / "vazio.pdf")

    with pytest.raises(RuntimeError, match="não contém nenhum PDF válido"):
        scan_structure(root, tmp_path / "saida")


def test_scan_ignores_corrupt_and_encrypted_pdfs(
    tmp_path, pdf_factory, encrypted_pdf_factory
):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["capa"])
    corrupt = root / "Fabricante Teste" / "corrompido.pdf"
    corrupt.parent.mkdir(parents=True)
    corrupt.write_bytes(b"nao e um pdf")
    encrypted_pdf_factory(root / "Fabricante Teste" / "protegido.pdf")

    result = scan_structure(root, tmp_path / "saida")

    assert result.manufacturers == []
    assert {path.name for path, _ in result.failed_pdfs} == {
        "corrompido.pdf",
        "protegido.pdf",
    }


def test_scan_fails_when_no_valid_pdf_exists_anywhere(tmp_path):
    root = tmp_path / "entrada"
    (root / "00_capa").mkdir(parents=True)
    (root / "00_capa" / "arquivo.txt").write_text("fictício", encoding="utf-8")

    with pytest.raises(RuntimeError, match="não contém nenhum PDF válido"):
        scan_structure(root, tmp_path / "saida")


def test_external_output_does_not_hide_manufacturer_with_same_name(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["capa"])
    pdf_factory(root / "Fabricante Teste" / "(M) Documento.pdf", ["documento"])

    result = scan_structure(root, tmp_path / "externa" / "Fabricante Teste")

    assert [group.name for group in result.manufacturers] == ["Fabricante Teste"]


def test_scan_excludes_actual_output_but_keeps_distinct_case_variant(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["capa"])
    output = root / "SAIDA"
    pdf_factory(output / "anterior.pdf", ["saída anterior"])
    manufacturer = root / "saida"
    manufacturer.mkdir(exist_ok=True)
    if manufacturer.samefile(output):
        pytest.skip("Sistema de arquivos não diferencia maiúsculas e minúsculas")
    pdf_factory(manufacturer / "(M) Documento.pdf", ["documento"])

    result = scan_structure(root, output)

    assert [group.name for group in result.manufacturers] == ["saida"]


@pytest.mark.parametrize("folder", ["00_capa", "01_manuais", "02_projetos", "03_ensaios"])
def test_scan_rejects_ambiguous_reserved_folders(tmp_path, pdf_factory, folder):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["capa"])
    (root / folder).mkdir(exist_ok=True)
    other = root / folder.upper()
    other.mkdir(exist_ok=True)
    if other.samefile(root / folder):
        pytest.skip("Sistema de arquivos não diferencia maiúsculas e minúsculas")

    with pytest.raises(ValueError, match="ambígua"):
        scan_structure(root, tmp_path / "saida")


def test_scan_reuses_listings_without_recursion_and_refreshes_next_run(tmp_path, pdf_factory, monkeypatch):
    root = tmp_path / "entrada"
    output = root / "SAIDA"
    pdf_factory(root / "00_capa" / "capa.pdf", ["capa"])
    pdf_factory(root / "01_manuais" / "manual1.pdf", ["manual"])
    nested = root / "01_manuais" / "subpasta"
    pdf_factory(nested / "interno.pdf", ["não incluir"])
    pdf_factory(output / "anterior.pdf", ["não incluir"])
    original_iterdir = Path.iterdir
    visits = {}

    def count_listing(folder):
        assert folder not in (nested, output), "Subpasta interna ou saída foi percorrida"
        visits[folder] = visits.get(folder, 0) + 1
        return original_iterdir(folder)

    monkeypatch.setattr(Path, "iterdir", count_listing)
    first = scan_structure(root, output)
    assert len(first.manuals) == 1
    assert visits == {root: 1, root / "00_capa": 1, root / "01_manuais": 1}

    pdf_factory(root / "01_manuais" / "manual2.pdf", ["novo manual"])
    second = scan_structure(root, output)
    assert len(second.manuals) == 2
    assert set(visits.values()) == {2}


def test_scan_propagates_directory_read_errors(tmp_path, pdf_factory, monkeypatch):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["capa"])
    restricted = root / "Fabricante Teste"
    restricted.mkdir()
    original_iterdir = Path.iterdir

    def unreadable(folder):
        if folder == restricted:
            raise PermissionError("Falha sintética de leitura")
        return original_iterdir(folder)

    monkeypatch.setattr(Path, "iterdir", unreadable)
    with pytest.raises(PermissionError, match="Falha sintética"):
        scan_structure(root, tmp_path / "saida")
