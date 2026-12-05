from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import fitz
import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = PROJECT_ROOT / "source"
if str(SOURCE_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_DIR))


def create_pdf(path: Path, texts: list[str], *, page_size=None) -> Path:
    """Cria um PDF pequeno e sintético, sem depender de data/raw."""
    path.parent.mkdir(parents=True, exist_ok=True)
    size = page_size or (595.2756, 841.8898)
    pdf = canvas.Canvas(str(path), pagesize=size)
    for text in texts:
        pdf.setFont("Helvetica", 12)
        pdf.drawString(40, size[1] - 60, text)
        pdf.showPage()
    pdf.save()
    return path


def create_empty_pdf(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    with path.open("wb") as output:
        writer.write(output)
    return path


def create_encrypted_pdf(path: Path, text: str = "PDF protegido sintético") -> Path:
    plain = path.with_name(f"{path.stem}_plain.pdf")
    create_pdf(plain, [text])
    reader = PdfReader(str(plain))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt("senha-teste")
    with path.open("wb") as output:
        writer.write(output)
    plain.unlink()
    return path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def pdf_factory():
    return create_pdf


@pytest.fixture
def encrypted_pdf_factory():
    return create_encrypted_pdf


@pytest.fixture
def empty_pdf_factory():
    return create_empty_pdf


@pytest.fixture
def synthetic_databook(tmp_path: Path, pdf_factory):
    root = tmp_path / "entrada"
    output = tmp_path / "saida"

    pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA PRINCIPAL"])
    pdf_factory(root / "01_manuais" / "manual10.pdf", ["MANUAL 10"])
    pdf_factory(root / "01_manuais" / "manual2.pdf", ["MANUAL 2"])
    pdf_factory(root / "02_projetos" / "diagrama.pdf", ["PROJETO"])
    pdf_factory(root / "04_documentos" / "adicional.pdf", ["ADICIONAL"])
    pdf_factory(
        root / "Fabricante Teste" / "(MOD-002) Documento dois.pdf",
        ["FABRICANTE DOIS"],
    )
    pdf_factory(
        root / "Fabricante Teste" / "(MOD-001) Documento um.pdf",
        ["FABRICANTE UM"],
    )
    return root, output
