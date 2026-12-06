"""Referência funcional com documentos sintéticos para a refatoração."""

import re

import pymupdf as fitz
import pytest
from pypdf import PdfReader

import dtb_gerador as dtb
from conftest import sha256


def test_multipage_index_points_to_actual_documents(tmp_path, pdf_factory):
    root, output = tmp_path / "entrada", tmp_path / "saida"
    covers = [
        pdf_factory(root / "00_capa" / "capa2.pdf", ["CAPA DOIS A", "CAPA DOIS B"]),
        pdf_factory(root / "00_capa" / "capa10.pdf", ["CAPA DEZ"]),
    ]
    # A expectativa é construída dos dados fictícios, sem usar o cálculo
    # de páginas ou a ordenação do código que está sendo verificado.
    documents = []
    for number in range(80, 0, -1):
        label = f"Manual ficticio {number:03d}"
        texts = [f"CONTEUDO MANUAL {number:03d} A", f"CONTEUDO MANUAL {number:03d} B"]
        path = pdf_factory(root / "01_manuais" / f"{label}.pdf", texts)
        documents.insert(0, (path, label, texts))
    for folder, label in [
        ("02_projetos", "Projeto ficticio"),
        ("03_ensaios", "Ensaio ficticio"),
        ("04_2_documentos", "Adicional dois"),
        ("04_10_documentos", "Adicional dez"),
    ]:
        texts = [f"CONTEUDO {label}"]
        documents.append((pdf_factory(root / folder / f"{label}.pdf", texts), label, texts))
    manufacturer_documents = []
    for number in [2, 10]:
        label = f"Documento fabricante {number}"
        texts = [f"CONTEUDO FABRICANTE {number} A", f"CONTEUDO FABRICANTE {number} B"]
        path = pdf_factory(root / f"Fabricante Teste {number}" / f"(MOD-{number}) {label}.pdf", texts)
        manufacturer_documents.append((path, f"MOD-{number} {label}", texts))
    originals = covers + [item[0] for item in documents + manufacturer_documents]
    hashes = {path: sha256(path) for path in originals}

    final = dtb.gerar_databook(root, output)

    with fitz.open(final) as doc:
        texts = [page.get_text() for page in doc]
        first_manual = next(i for i, text in enumerate(texts) if "CONTEUDO MANUAL 001 A" in text)
        index_pages = first_manual - 3
        assert index_pages > 1
        assert [text.splitlines()[0] for text in texts[:3]] == [
            "CAPA DOIS A", "CAPA DOIS B", "CAPA DEZ",
        ]
        index_text = " ".join(" ".join(texts[3:first_manual]).split())
        assert "ÍNDICE" in index_text
        position = first_manual
        for path, label, expected_texts in documents + manufacturer_documents:
            if path.parent.name.startswith("Fabricante Teste"):
                assert "FABRICANTE:" in texts[position]
                assert path.parent.name in texts[position]
                position += 1
            entry = re.search(re.escape(label) + r"\s+(\d+)\b", index_text)
            assert entry is not None, f"Entrada fictícia ausente: {label}"
            assert int(entry.group(1)) == position + 1
            for expected in expected_texts:
                assert texts[position].splitlines()[0] == expected
                position += 1
        assert position == doc.page_count == 173 + index_pages
        for number, text in enumerate(texts, start=1):
            assert f"Página {number} de {doc.page_count}" in text
        total = doc.page_count
    assert len(PdfReader(str(final)).pages) == total
    assert dtb.validar_databook(final, expected_total=total, index_start_0=3)
    assert {path: sha256(path) for path in originals} == hashes


@pytest.mark.parametrize("size", [(595, 842), (842, 595), (420, 595), (1191, 842)])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_generation_preserves_page_geometry_and_content(tmp_path, pdf_factory, size, rotation):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    source = pdf_factory(root / "02_projetos" / "projeto.pdf", ["PROJETO SINTETICO"], page_size=size)
    with fitz.open(source) as doc:
        doc[0].set_rotation(rotation)
        doc.saveIncr()
    before = sha256(source)

    final = dtb.gerar_databook(root, tmp_path / "saida")

    with fitz.open(source) as original, fitz.open(final) as result:
        source_page, final_page = original[0], result[2]
        assert final_page.mediabox == source_page.mediabox
        assert final_page.cropbox == source_page.cropbox
        assert final_page.rotation == source_page.rotation
        assert final_page.rect == source_page.rect
        assert "PROJETO SINTETICO" in final_page.get_text()
        # Compara a região do texto original, distante do rodapé visual.
        clip = source_page.search_for("PROJETO SINTETICO")[0] * source_page.rotation_matrix
        assert final_page.get_pixmap(clip=clip).samples == source_page.get_pixmap(clip=clip).samples
        assert "Página 3 de 3" in final_page.get_text()
        footer = final_page.search_for("Página 3 de 3")
        assert len(footer) == 1
        visual_footer = footer[0] * final_page.rotation_matrix
        assert final_page.rect.contains(visual_footer)
        assert visual_footer.x0 > final_page.rect.width / 2
        assert visual_footer.y0 > final_page.rect.height - 40
        # O texto deve ficar horizontal e legível na orientação exibida.
        line = next(line for block in final_page.get_text("dict")["blocks"]
                    if "lines" in block for line in block["lines"]
                    if any("Página 3 de 3" in span["text"] for span in line["spans"]))
        visual_direction = fitz.Point(line["dir"]) * fitz.Matrix(final_page.rotation)
        assert visual_direction.x == pytest.approx(1)
        assert visual_direction.y == pytest.approx(0, abs=1e-6)
    assert dtb.validar_databook(final, expected_total=3, index_start_0=1)
    assert sha256(source) == before


def test_index_nonconvergence_stops_generation(tmp_path, pdf_factory, monkeypatch):
    root, output = tmp_path / "entrada", tmp_path / "saida"
    source = pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    before = sha256(source)
    attempts = []

    def oscillating_index(path, scan, starts, font_regular, font_bold):
        pages = 2 if len(attempts) % 2 == 0 else 1
        attempts.append(pages)
        pdf_factory(path, ["ÍNDICE"] * pages)
        return pages

    monkeypatch.setattr(dtb, "generate_index_pdf", oscillating_index)

    with pytest.raises(RuntimeError, match="Não foi possível estabilizar"):
        dtb.gerar_databook(root, output)

    assert len(attempts) == dtb.MAX_INDEX_ITERATIONS
    assert not (output / dtb.FINAL_FILENAME).exists()
    assert sha256(source) == before
