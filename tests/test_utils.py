from pathlib import Path

from dtb_gerador import (
    clean_description,
    clean_text,
    extract_component_metadata,
    is_pdf,
    natural_sort_key,
    sample_page_indices,
)


def test_natural_sort_orders_numeric_parts_before_larger_numbers():
    values = ["arquivo10.pdf", "arquivo2.pdf", "arquivo1.pdf"]

    assert sorted(values, key=natural_sort_key) == [
        "arquivo1.pdf",
        "arquivo2.pdf",
        "arquivo10.pdf",
    ]


def test_natural_sort_breaks_ties_independently_of_input_order():
    values = ["arquivo1.pdf", "arquivo01.pdf", "ARQUIVO1.pdf"]
    expected = ["arquivo01.pdf", "ARQUIVO1.pdf", "arquivo1.pdf"]

    assert sorted(values, key=natural_sort_key) == expected
    assert sorted(reversed(values), key=natural_sort_key) == expected


def test_text_cleaning_normalizes_whitespace_and_description_separators():
    assert clean_text("  texto\n com\t espaços  ") == "texto com espaços"
    assert clean_description("  -_: Descrição fictícia") == "Descrição fictícia"


def test_extract_component_metadata_handles_valid_and_invalid_names():
    assert extract_component_metadata("(MOD-001) Manual fictício.pdf") == (
        "MOD-001",
        "Manual fictício",
        True,
    )
    assert extract_component_metadata("Documento sem padrão.pdf") == (
        "NÃO IDENTIFICADO",
        "Documento sem padrão",
        False,
    )
    assert extract_component_metadata("(MOD-001).pdf") == (
        "MOD-001",
        "NÃO IDENTIFICADA",
        False,
    )


def test_is_pdf_requires_file_and_case_insensitive_suffix(tmp_path):
    pdf = tmp_path / "arquivo.PDF"
    pdf.write_bytes(b"sintetico")
    directory = tmp_path / "pasta.pdf"
    directory.mkdir()

    assert is_pdf(pdf)
    assert not is_pdf(directory)
    assert not is_pdf(tmp_path / "nao-pdf.txt")


def test_sample_page_indices_is_bounded_and_deterministic():
    assert sample_page_indices(0) == []
    assert sample_page_indices(1, sample_count=5) == [0]
    assert sample_page_indices(10, sample_count=5) == [0, 2, 5, 7, 9]
