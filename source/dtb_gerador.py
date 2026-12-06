from __future__ import annotations

import argparse
import contextlib
import os
import queue
import re
import shutil
import sys
import tempfile
import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence
from xml.sax.saxutils import escape as xml_escape

import pymupdf as fitz  # PyMuPDF: API atual, sem o aviso de depreciação
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    LongTable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


# =============================================================================
# CONFIGURAÇÕES PADRÃO
# =============================================================================

DEFAULT_ROOT_DIR = Path(r"C:\DATABOOK")
DEFAULT_OUTPUT_DIRNAME = "SAIDA"
FINAL_FILENAME = "Databook_Final.pdf"
FAILURE_REPORT_FILENAME = "Arquivos_Nao_Processados.txt"
UNIDENTIFIED_REPORT_FILENAME = "Arquivos_Nao_Identificados.txt"
VALIDATION_REPORT_FILENAME = "Validacao_Databook.txt"

# Pastas fixas da estrutura do usuário.
SPECIAL_FOLDERS = {
    "00_capa": "CAPA PRINCIPAL",
    "01_manuais": "MANUAIS",
    "02_projetos": "PROJETOS / DIAGRAMAS",
    "03_ensaios": "ENSAIOS E TESTES",
}
OPTIONAL_PREFIX = "04_"

# Aparência do rodapé.
FOOTER_FONT_SIZE = 7.5
FOOTER_HEIGHT = 16  # pontos
FOOTER_RIGHT_MARGIN = 8
FOOTER_BOTTOM_MARGIN = 5
FOOTER_PADDING_X = 4
FOOTER_PADDING_Y = 2
FOOTER_MIN_WIDTH = 58
FOOTER_MAX_WIDTH = 105

# Desempenho para databooks extensos (milhares de páginas).
# Logs periódicos evitam a impressão de que o programa travou.
PROGRESS_LOG_INTERVAL = 100
PDF_SAVE_GARBAGE_LEVEL = 1  # evita a deduplicação completa, custosa em PDFs grandes
PDF_SAVE_DEFLATE = False   # não recomprime os fluxos de conteúdo durante a gravação

# Até algumas dezenas de milhares de páginas continua sendo viável, mas o
# processo de gravação pode ser mais pesado. Este valor limita apenas a
# quantidade de iterações necessárias para estabilizar o número de páginas do
# índice.
MAX_INDEX_ITERATIONS = 10

# Callback opcional usado pela interface gráfica. No modo terminal, permanece None.
ProgressCallback = Callable[[int, str], None]
_PROGRESS_CALLBACK: ProgressCallback | None = None
_SCAN_FILES_TOTAL = 0
_SCAN_FILES_DONE = 0


def report_progress(percent: float, message: str) -> None:
    """Publica progresso para a interface gráfica, se ela estiver ativa."""
    callback = _PROGRESS_CALLBACK
    if callback is not None:
        try:
            callback(max(0, min(100, int(percent))), message)
        except Exception:
            # Falhas na atualização visual não devem interromper a geração.
            pass


# =============================================================================
# MODELOS DE DADOS
# =============================================================================

@dataclass
class PdfInfo:
    path: Path
    pages: int
    section: str
    manufacturer: str | None = None
    model: str = ""
    description: str = ""
    start_page: int | None = None
    order_index: int = 0
    metadata_identified: bool = True


@dataclass
class ManufacturerGroup:
    name: str
    files: list[PdfInfo] = field(default_factory=list)


@dataclass
class ScanResult:
    root: Path
    cover_files: list[PdfInfo]
    manuals: list[PdfInfo]
    projects: list[PdfInfo]
    tests: list[PdfInfo]
    extras: list[PdfInfo]
    manufacturers: list[ManufacturerGroup]
    ignored_non_pdf: list[Path] = field(default_factory=list)
    failed_pdfs: list[tuple[Path, str]] = field(default_factory=list)
    unidentified: list[tuple[Path, str]] = field(default_factory=list)

    @property
    def all_valid_pdfs(self) -> list[PdfInfo]:
        result: list[PdfInfo] = []
        result.extend(self.cover_files)
        result.extend(self.manuals)
        result.extend(self.projects)
        result.extend(self.tests)
        result.extend(self.extras)
        for group in self.manufacturers:
            result.extend(group.files)
        return result

    @property
    def valid_input_pages(self) -> int:
        return sum(item.pages for item in self.all_valid_pdfs)

    @property
    def manufacturer_cover_pages(self) -> int:
        return len(self.manufacturers)


# =============================================================================
# UTILITÁRIOS
# =============================================================================

def natural_sort_key(value: str | Path) -> tuple[list[object], str, str]:
    """Ordena strings de forma natural: arquivo2 vem antes de arquivo10."""
    text = str(value).casefold()
    parts = re.split(r"(\d+)", text)
    return ([int(part) if part.isdigit() else part for part in parts], text, str(value))


def clean_text(text: str) -> str:
    """Normaliza espaços e quebras de linha sem alterar o conteúdo semântico."""
    text = text.replace("\r", " ").replace("\n", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def clean_description(text: str) -> str:
    """Remove apenas separadores artificiais no início da descrição."""
    text = clean_text(text)
    text = re.sub(r"^[\s\-_:;.,|/\\]+", "", text)
    return text.strip()


def sanitize_for_reportlab(text: str) -> str:
    """Garante que o texto possa ser usado com fontes padrão do ReportLab."""
    text = clean_text(text)
    # Deixa caracteres latinos comuns intactos. Substitui caracteres de
    # controle para evitar PDF malformado.
    text = "".join(ch if ch >= " " else " " for ch in text)
    return text


def xml_text(text: str) -> str:
    return xml_escape(sanitize_for_reportlab(text))


def display_path(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def normalize_folder_name(name: str) -> str:
    return clean_text(name).casefold()


def find_folder_case_insensitive(root: Path, folder_name: str) -> Path | None:
    target = normalize_folder_name(folder_name)
    matches = [child for child in root.iterdir()
               if child.is_dir() and normalize_folder_name(child.name) == target]
    if len(matches) > 1:
        raise ValueError("Estrutura ambígua: mais de uma pasta corresponde à mesma seção reservada.")
    return matches[0] if matches else None


def validate_output_directory(root: Path, output_dir: Path) -> None:
    """Recusa destinos que possam sobrescrever documentos de entrada."""
    root, output_dir = root.resolve(), output_dir.resolve()
    artifacts = {FINAL_FILENAME, FAILURE_REPORT_FILENAME,
                 UNIDENTIFIED_REPORT_FILENAME, VALIDATION_REPORT_FILENAME}
    if output_dir == root:
        raise ValueError("A pasta de saída deve ser diferente da pasta raiz.")
    if output_dir.is_relative_to(root):
        relative = output_dir.relative_to(root)
        name = normalize_folder_name(relative.parts[0])
        if len(relative.parts) != 1 or name in SPECIAL_FOLDERS or name.startswith(OPTIONAL_PREFIX):
            raise ValueError("A pasta de saída não pode ocupar uma seção de entrada ou subpasta interna.")
        if output_dir.is_dir() and any(
            not item.is_file() or item.name not in artifacts for item in output_dir.iterdir()
        ):
            raise ValueError("A pasta de saída contém arquivos de entrada; escolha uma pasta exclusiva.")
    for filename in artifacts | {Path(FINAL_FILENAME).with_suffix('.tmp.pdf').name}:
        target = output_dir / filename
        if target.is_symlink() or (target.is_file() and target.stat().st_nlink > 1):
            raise ValueError("Um arquivo de saída é um link; escolha uma pasta exclusiva sem links.")
    if (output_dir / FINAL_FILENAME).exists() and not all(
        (output_dir / filename).is_file() for filename in artifacts
    ):
        raise ValueError("A pasta de saída contém um PDF sem o conjunto de relatórios de uma saída anterior.")


def is_pdf(path: Path) -> bool:
    return path.is_file() and path.suffix.casefold() == ".pdf"


def extract_component_metadata(filename: str) -> tuple[str, str, bool]:
    """
    Extrai o modelo do primeiro parêntese e a descrição como o restante do
    nome do arquivo. Quando não houver parênteses, retorna fallback.
    """
    stem = Path(filename).stem
    stem = clean_text(stem)
    match = re.search(r"\(([^()]*)\)", stem)

    if match:
        model = clean_text(match.group(1))
        description = clean_description(stem[match.end():])
        identified = bool(model and description)
        if not model:
            model = "NÃO IDENTIFICADO"
        if not description:
            description = "NÃO IDENTIFICADA"
        return model, description, identified

    # Regra de fallback (alternativa C): usa o nome completo para não perder
    # o documento, mas registra a falta de identificação no relatório.
    return "NÃO IDENTIFICADO", stem or "ARQUIVO SEM NOME", False


# =============================================================================
# FONTES DO RELATÓRIO
# =============================================================================

def load_windows_font() -> tuple[str, str]:
    """
    Tenta usar uma fonte TrueType comum do Windows para melhorar suporte a
    acentos. Caso não encontre, usa Helvetica, que é uma fonte PDF padrão.
    """
    candidates = [
        ("Arial", r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
        ("Calibri", r"C:\Windows\Fonts\calibri.ttf", r"C:\Windows\Fonts\calibrib.ttf"),
        ("SegoeUI", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf"),
    ]

    for family, regular, bold in candidates:
        if Path(regular).exists() and Path(bold).exists():
            try:
                regular_name = f"{family}-Regular"
                bold_name = f"{family}-Bold"
                pdfmetrics.registerFont(TTFont(regular_name, regular))
                pdfmetrics.registerFont(TTFont(bold_name, bold))
                return regular_name, bold_name
            except Exception:
                continue

    return "Helvetica", "Helvetica-Bold"


# =============================================================================
# LEITURA / PRÉ-FLIGHT DOS PDFs
# =============================================================================

def inspect_pdf(path: Path, section: str, manufacturer: str | None, root: Path,
                failures: list[tuple[Path, str]]) -> PdfInfo | None:
    """Abre um PDF, verifica senha e retorna o número de páginas."""
    try:
        with fitz.open(path) as doc:
            if doc.needs_pass:
                reason = "PDF protegido por senha (não é esperado neste projeto)."
                failures.append((path, reason))
                print(f"[AVISO] Ignorado: {display_path(path, root)} - {reason}")
                return None
            pages = doc.page_count
            if pages <= 0:
                reason = "PDF sem páginas válidas."
                failures.append((path, reason))
                print(f"[AVISO] Ignorado: {display_path(path, root)} - {reason}")
                return None
    except Exception as exc:
        reason = f"Erro ao abrir/ler PDF: {type(exc).__name__}: {exc}"
        failures.append((path, reason))
        print(f"[AVISO] Ignorado: {display_path(path, root)} - {reason}")
        return None

    model = ""
    description = ""
    identified = True
    if manufacturer is not None:
        model, description, identified = extract_component_metadata(path.name)
        # Se não houver modelo entre parênteses, usa o nome do fabricante como modelo.
        # O arquivo continua marcado como não identificado para constar no relatório.
        if model == "NÃO IDENTIFICADO":
            model = manufacturer

    return PdfInfo(
        path=path,
        pages=pages,
        section=section,
        manufacturer=manufacturer,
        model=model,
        description=description,
        metadata_identified=identified,
    )


def scan_pdf_folder(
    folder: Path | None,
    section: str,
    root: Path,
    failures: list[tuple[Path, str]],
    non_pdf: list[Path],
    unidentified: list[tuple[Path, str]],
    manufacturer: str | None = None,
) -> list[PdfInfo]:
    """Lê uma pasta de PDFs em ordem natural."""
    if folder is None:
        return []

    files = sorted(folder.iterdir(), key=natural_sort_key)
    result: list[PdfInfo] = []

    global _SCAN_FILES_DONE
    for item in files:
        _SCAN_FILES_DONE += 1
        if _SCAN_FILES_TOTAL > 0:
            scan_percent = 2 + 9 * min(_SCAN_FILES_DONE, _SCAN_FILES_TOTAL) / _SCAN_FILES_TOTAL
            report_progress(scan_percent, f"Lendo arquivos: {_SCAN_FILES_DONE}/{_SCAN_FILES_TOTAL}")
        if item.is_dir():
            # Não há níveis adicionais de pasta pela especificação.
            print(f"[AVISO] Subpasta ignorada: {display_path(item, root)}")
            continue
        if not is_pdf(item):
            non_pdf.append(item)
            print(f"[INFO] Arquivo não-PDF ignorado: {display_path(item, root)}")
            continue

        info = inspect_pdf(item, section, manufacturer, root, failures)
        if info is None:
            continue

        if manufacturer is not None and not info.metadata_identified:
            detail = "Modelo/descrição não puderam ser identificados pelo padrão de parênteses."
            unidentified.append((item, detail))
            print(
                f"[AVISO] Metadados não identificados: {display_path(item, root)} "
                f"(fallback aplicado no índice)."
            )

        info.order_index = len(result)
        result.append(info)

    return result


def scan_structure(root: Path, output_dir: Path) -> ScanResult:
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Pasta raiz não encontrada: {root}")

    # Detectar ambiguidades antes de ler PDFs de qualquer seção.
    for folder_name in SPECIAL_FOLDERS:
        find_folder_case_insensitive(root, folder_name)

    result = ScanResult(
        root=root,
        cover_files=[],
        manuals=[],
        projects=[],
        tests=[],
        extras=[],
        manufacturers=[],
    )

    # Pasta 00_capa: espera-se uma capa, mas todas as PDFs encontrados são
    # inseridos em ordem natural para evitar perda acidental de conteúdo.
    cover_dir = find_folder_case_insensitive(root, "00_capa")
    if cover_dir is None:
        raise FileNotFoundError("A pasta obrigatória '00_capa' não foi encontrada.")

    result.cover_files = scan_pdf_folder(
        cover_dir,
        SPECIAL_FOLDERS["00_capa"],
        root,
        result.failed_pdfs,
        result.ignored_non_pdf,
        result.unidentified,
        manufacturer=None,
    )
    if not result.cover_files:
        raise RuntimeError("A pasta '00_capa' não contém nenhum PDF válido.")
    if len(result.cover_files) > 1:
        print(
            "[AVISO] '00_capa' contém mais de um PDF. Todos serão inseridos em ordem natural."
        )

    # Pastas especiais.
    for folder_key, destination_attr, label in [
        ("01_manuais", "manuals", SPECIAL_FOLDERS["01_manuais"]),
        ("02_projetos", "projects", SPECIAL_FOLDERS["02_projetos"]),
        ("03_ensaios", "tests", SPECIAL_FOLDERS["03_ensaios"]),
    ]:
        folder = find_folder_case_insensitive(root, folder_key)
        if folder is None:
            print(f"[AVISO] Pasta opcional/vazia não encontrada: {folder_key}")
            setattr(result, destination_attr, [])
        else:
            setattr(
                result,
                destination_attr,
                scan_pdf_folder(
                    folder,
                    label,
                    root,
                    result.failed_pdfs,
                    result.ignored_non_pdf,
                    result.unidentified,
                ),
            )

    # 04_X: qualquer pasta que comece por 04_ é considerada documento adicional
    # antes dos fabricantes. Isso mantém a solução flexível sem criar níveis extras.
    extra_dirs = sorted(
        [
            child
            for child in root.iterdir()
            if child.is_dir() and child.name.casefold().startswith(OPTIONAL_PREFIX.casefold())
            and child.resolve() != output_dir.resolve()
        ],
        key=natural_sort_key,
    )
    for extra_dir in extra_dirs:
        result.extras.extend(
            scan_pdf_folder(
                extra_dir,
                clean_text(extra_dir.name),
                root,
                result.failed_pdfs,
                result.ignored_non_pdf,
                result.unidentified,
            )
        )

    reserved_names = {
        normalize_folder_name("00_capa"),
        normalize_folder_name("01_manuais"),
        normalize_folder_name("02_projetos"),
        normalize_folder_name("03_ensaios"),
    }
    reserved_names.update(normalize_folder_name(d.name) for d in extra_dirs)

    # Todo diretório restante no primeiro nível é fabricante. Ordenação
    # alfabética/natural para obter uma montagem determinística.
    manufacturer_dirs = sorted(
        [
            child
            for child in root.iterdir()
            if child.is_dir()
            and normalize_folder_name(child.name) not in reserved_names
            and child.resolve() != output_dir.resolve()
        ],
        key=natural_sort_key,
    )

    for manufacturer_dir in manufacturer_dirs:
        pdfs = scan_pdf_folder(
            manufacturer_dir,
            clean_text(manufacturer_dir.name),
            root,
            result.failed_pdfs,
            result.ignored_non_pdf,
            result.unidentified,
            manufacturer=clean_text(manufacturer_dir.name),
        )
        if not pdfs:
            print(
                f"[AVISO] Fabricante sem PDFs válidos; pasta ignorada: "
                f"{display_path(manufacturer_dir, root)}"
            )
            continue
        result.manufacturers.append(
            ManufacturerGroup(name=clean_text(manufacturer_dir.name), files=pdfs)
        )

    # PDFs diretamente na raiz são documentos fora da estrutura definida.
    for child in sorted(root.iterdir(), key=natural_sort_key):
        if child.is_file() and is_pdf(child):
            result.failed_pdfs.append(
                (child, "PDF encontrado diretamente na raiz; a estrutura esperada usa subpastas.")
            )
            print(
                f"[AVISO] PDF fora da estrutura de pastas, não inserido: "
                f"{display_path(child, root)}"
            )

    if not result.manufacturers:
        print("[AVISO] Nenhum fabricante com PDF válido foi encontrado.")

    return result


# =============================================================================
# GERAÇÃO DAS PÁGINAS CRIADAS PELO SCRIPT
# =============================================================================

def generate_manufacturer_cover_pdf(path: Path, manufacturer: str,
                                     font_regular: str, font_bold: str) -> None:
    """Cria uma divisória A4 simples para um fabricante."""
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4

    # Elementos decorativos discretos.
    line_y = height - 42 * mm
    c.setStrokeColor(colors.HexColor("#1F3A5F"))
    c.setLineWidth(2)
    c.line(25 * mm, line_y, width - 25 * mm, line_y)

    c.setFillColor(colors.HexColor("#1F3A5F"))
    c.setFont(font_regular, 11)
    c.drawCentredString(width / 2, line_y + 12 * mm, "DOCUMENTAÇÃO TÉCNICA")

    title = Paragraph(
        f"<font name='{font_bold}'>FABRICANTE:</font><br/>{xml_text(manufacturer)}",
        ParagraphStyle(
            "cover",
            fontName=font_regular,
            fontSize=22,
            leading=28,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#222222"),
            spaceAfter=0,
        ),
    )
    max_w = width - 50 * mm
    _, h = title.wrap(max_w, 120 * mm)
    title.drawOn(c, 25 * mm, height / 2 - h / 2)

    c.setStrokeColor(colors.HexColor("#1F3A5F"))
    c.setLineWidth(2)
    c.line(25 * mm, 42 * mm, width - 25 * mm, 42 * mm)

    c.setFillColor(colors.HexColor("#555555"))
    c.setFont(font_regular, 8.5)
    c.drawCentredString(width / 2, 30 * mm, "Databook Técnico - Painel Elétrico")

    c.showPage()
    c.save()


def paragraph(text: str, font: str, size: float = 7.5, leading: float = 9,
              align: int = TA_LEFT, color=colors.HexColor("#222222"), bold: bool = False) -> Paragraph:
    return Paragraph(
        xml_text(text),
        ParagraphStyle(
            name="cell",
            fontName=font,
            fontSize=size,
            leading=leading,
            alignment=align,
            textColor=color,
            wordWrap="CJK",
            allowWidows=0,
            allowOrphans=0,
        ),
    )


def build_index_story(scan: ScanResult, start_pages: dict[str, int],
                      font_regular: str, font_bold: str) -> list[object]:
    """Constrói o conteúdo do índice usando as páginas já calculadas."""
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "IndexTitle",
        parent=styles["Title"],
        fontName=font_bold,
        fontSize=15,
        leading=18,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#1F1F1F"),
        spaceAfter=7 * mm,
    )
    section_style = ParagraphStyle(
        "Section",
        parent=styles["Heading2"],
        fontName=font_bold,
        fontSize=9.5,
        leading=12,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#1F3A5F"),
        spaceBefore=4 * mm,
        spaceAfter=2 * mm,
    )
    manufacturer_style = ParagraphStyle(
        "Manufacturer",
        parent=section_style,
        fontSize=10.5,
        leading=13,
        spaceBefore=5 * mm,
        spaceAfter=2 * mm,
    )

    story: list[object] = [Paragraph("ÍNDICE", title_style)]

    def special_table(items: Sequence[PdfInfo]) -> LongTable:
        data = [[
            paragraph("Nº", font_bold, 7.2, 8.5, TA_CENTER, bold=True),
            paragraph("DOCUMENTO", font_bold, 7.2, 8.5, TA_LEFT, bold=True),
            paragraph("PÁG.", font_bold, 7.2, 8.5, TA_RIGHT, bold=True),
        ]]
        for idx, item in enumerate(items, start=1):
            page = start_pages[str(item.path)]
            data.append([
                paragraph(f"{idx:02d}", font_regular, 7.2, 8.5, TA_CENTER),
                paragraph(Path(item.path).stem, font_regular, 7.2, 8.5),
                paragraph(str(page), font_regular, 7.2, 8.5, TA_RIGHT),
            ])
        table = LongTable(data, colWidths=[13 * mm, 157 * mm, 15 * mm], repeatRows=1,
                          hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E9EEF5")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1F3A5F")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9CED6")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ]))
        return table

    def manufacturer_table(group: ManufacturerGroup) -> LongTable:
        data = [[
            paragraph("Nº", font_bold, 7.2, 8.5, TA_CENTER, bold=True),
            paragraph("MODELO", font_bold, 7.2, 8.5, TA_LEFT, bold=True),
            paragraph("DESCRIÇÃO", font_bold, 7.2, 8.5, TA_LEFT, bold=True),
            paragraph("PÁG.", font_bold, 7.2, 8.5, TA_RIGHT, bold=True),
        ]]
        for idx, item in enumerate(group.files, start=1):
            page = start_pages[str(item.path)]
            data.append([
                paragraph(str(idx), font_regular, 7.2, 8.5, TA_CENTER),
                paragraph(item.model, font_regular, 7.2, 8.5),
                paragraph(item.description, font_regular, 7.2, 8.5),
                paragraph(str(page), font_regular, 7.2, 8.5, TA_RIGHT),
            ])
        table = LongTable(
            data,
            colWidths=[12 * mm, 49 * mm, 109 * mm, 15 * mm],
            repeatRows=1,
            hAlign="LEFT",
        )
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E9EEF5")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1F3A5F")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9CED6")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ]))
        return table

    sections: list[tuple[str, list[PdfInfo]]] = [
        (SPECIAL_FOLDERS["01_manuais"], scan.manuals),
        (SPECIAL_FOLDERS["02_projetos"], scan.projects),
        (SPECIAL_FOLDERS["03_ensaios"], scan.tests),
    ]
    if scan.extras:
        sections.append(("DOCUMENTOS ADICIONAIS", scan.extras))

    for section_name, items in sections:
        if not items:
            continue
        story.append(Paragraph(xml_text(section_name), section_style))
        story.append(special_table(items))
        story.append(Spacer(1, 1.5 * mm))

    for group in scan.manufacturers:
        story.append(Paragraph(xml_text(group.name), manufacturer_style))
        story.append(manufacturer_table(group))
        story.append(Spacer(1, 1.5 * mm))

    return story


def generate_index_pdf(path: Path, scan: ScanResult, start_pages: dict[str, int],
                       font_regular: str, font_bold: str) -> int:
    """Gera o índice e retorna a quantidade de páginas produzidas."""
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title="Índice do Databook Técnico",
        author="Gerador de Databook",
        subject="Índice",
    )

    story = build_index_story(scan, start_pages, font_regular, font_bold)

    def first_page(canvas, doc_obj):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#D6DAE0"))
        canvas.line(15 * mm, 8 * mm, A4[0] - 15 * mm, 8 * mm)
        canvas.restoreState()

    doc.build(story, onFirstPage=first_page, onLaterPages=first_page)

    with fitz.open(path) as generated:
        return generated.page_count


# =============================================================================
# CÁLCULO DE PÁGINAS / OFFSET
# =============================================================================

def calculate_page_starts(scan: ScanResult, index_pages: int) -> tuple[dict[str, int], int]:
    """
    Calcula a página inicial 1-based de cada PDF no Databook final.

    Estrutura:
      capa principal -> índice -> manuais -> projetos -> ensaios -> 04_X ->
      fabricante (capa) -> componentes -> fabricante seguinte...
    """
    current_page = 0
    starts: dict[str, int] = {}

    # Capa principal.
    current_page += sum(item.pages for item in scan.cover_files)

    # Índice.
    current_page += index_pages

    # Seções especiais.
    for item in scan.manuals:
        current_page += 1
        starts[str(item.path)] = current_page
        current_page += item.pages - 1

    for item in scan.projects:
        current_page += 1
        starts[str(item.path)] = current_page
        current_page += item.pages - 1

    for item in scan.tests:
        current_page += 1
        starts[str(item.path)] = current_page
        current_page += item.pages - 1

    for item in scan.extras:
        current_page += 1
        starts[str(item.path)] = current_page
        current_page += item.pages - 1

    # Fabricantes.
    for group in scan.manufacturers:
        # Capa gerada do fabricante.
        current_page += 1
        for item in group.files:
            current_page += 1
            starts[str(item.path)] = current_page
            current_page += item.pages - 1

    return starts, current_page


def stabilize_index(scan: ScanResult, temp_dir: Path,
                    font_regular: str, font_bold: str) -> tuple[Path, int, dict[str, int], int]:
    """Resolve iterativamente o número de páginas do índice até estabilizar."""
    assumed_index_pages = 1
    last_pdf: Path | None = None
    final_starts: dict[str, int] = {}
    final_total = 0

    for iteration in range(1, MAX_INDEX_ITERATIONS + 1):
        report_progress(13 + min(6, iteration) * 1.0, f"Calculando o índice (iteração {iteration})...")
        starts, theoretical_total = calculate_page_starts(scan, assumed_index_pages)
        index_pdf = temp_dir / f"indice_iter_{iteration}.pdf"
        actual_index_pages = generate_index_pdf(
            index_pdf, scan, starts, font_regular, font_bold
        )

        print(
            f"[ÍNDICE] Iteração {iteration}: estimado={assumed_index_pages} página(s), "
            f"gerado={actual_index_pages} página(s)."
        )

        if actual_index_pages == assumed_index_pages:
            final_starts, final_total = starts, theoretical_total
            last_pdf = index_pdf
            break

        assumed_index_pages = actual_index_pages
        last_pdf = index_pdf
    else:
        raise RuntimeError(
            "Não foi possível estabilizar a quantidade de páginas do índice após "
            f"{MAX_INDEX_ITERATIONS} iterações."
        )

    # Regerar uma última vez com o estado estabilizado para garantir que o
    # arquivo salvo corresponde exatamente ao mapeamento usado.
    assert last_pdf is not None
    starts, final_total = calculate_page_starts(scan, assumed_index_pages)
    stabilized_pdf = temp_dir / "indice_final.pdf"
    actual_pages = generate_index_pdf(
        stabilized_pdf, scan, starts, font_regular, font_bold
    )
    if actual_pages != assumed_index_pages:
        raise RuntimeError(
            "O índice deixou de ser estável durante a última verificação: "
            f"esperado={assumed_index_pages}, obtido={actual_pages}."
        )

    final_starts = starts
    final_total = calculate_page_starts(scan, actual_pages)[1]
    return stabilized_pdf, actual_pages, final_starts, final_total


# =============================================================================
# MONTAGEM DO PDF FINAL
# =============================================================================

def insert_pdf_document(destination: fitz.Document, source_path: Path) -> None:
    """Insere todas as páginas de um PDF no documento destino."""
    with fitz.open(source_path) as source:
        if source.needs_pass:
            raise RuntimeError(f"PDF protegido por senha: {source_path}")
        destination.insert_pdf(source, links=True, annots=True, widgets=True)


def assemble_base_pdf(scan: ScanResult, index_pdf: Path,
                      manufacturer_cover_paths: dict[str, Path],
                      base_output: Path) -> int:
    """Monta o PDF completo, ainda sem a paginação de rodapé.

    Para grandes databooks, usa opções de gravação menos custosas do que a
    deduplicação total (garbage=4). As páginas e seus conteúdos não são
    redimensionados nem rasterizados.
    """
    output = fitz.open()
    try:
        with fitz.open(index_pdf) as index_doc:
            index_pages = index_doc.page_count
    except Exception:
        index_pages = 1
    total_target_pages = max(1, scan.valid_input_pages + index_pages + scan.manufacturer_cover_pages)
    inserted_pages = 0

    def update_assembly_progress(message: str) -> None:
        percent = 22 + 32 * min(inserted_pages, total_target_pages) / total_target_pages
        report_progress(percent, message)

    def insert_item(item: PdfInfo) -> None:
        nonlocal inserted_pages
        print(
            f"[MONTAGEM] Inserindo {item.section}: {item.path.name} "
            f"({item.pages} página(s))...",
            flush=True,
        )
        insert_pdf_document(output, item.path)
        inserted_pages += item.pages
        update_assembly_progress(f"Montando PDF: {inserted_pages}/{total_target_pages} páginas")

    try:
        # 1) Capa principal.
        for item in scan.cover_files:
            insert_item(item)

        # 2) Índice.
        print("[MONTAGEM] Inserindo índice...", flush=True)
        insert_pdf_document(output, index_pdf)
        inserted_pages += index_pages
        update_assembly_progress(f"Montando PDF: {inserted_pages}/{total_target_pages} páginas")

        # 3) Manuais.
        for item in scan.manuals:
            insert_item(item)

        # 4) Projetos / diagramas.
        for item in scan.projects:
            insert_item(item)

        # 5) Ensaios / testes.
        for item in scan.tests:
            insert_item(item)

        # 6) 04_X e eventuais 04_*.
        for item in scan.extras:
            insert_item(item)

        # 7) Fabricantes.
        for group in scan.manufacturers:
            cover_path = manufacturer_cover_paths[group.name]
            print(f"[MONTAGEM] Inserindo capa do fabricante: {group.name}...", flush=True)
            insert_pdf_document(output, cover_path)
            inserted_pages += 1
            update_assembly_progress(f"Montando PDF: {inserted_pages}/{total_target_pages} páginas")
            for item in group.files:
                insert_item(item)

        if output.page_count == 0:
            raise RuntimeError("A montagem resultou em PDF vazio.")

        print(
            f"[MONTAGEM] Gravando PDF base ({output.page_count} páginas). "
            "Em projetos grandes, esta etapa pode demorar...",
            flush=True,
        )
        report_progress(54, "Gravando PDF-base. Em arquivos grandes, esta etapa pode demorar...")
        output.save(
            str(base_output),
            garbage=PDF_SAVE_GARBAGE_LEVEL,
            deflate=PDF_SAVE_DEFLATE,
        )
        print(f"[MONTAGEM] PDF base salvo: {base_output.stat().st_size / (1024**2):.1f} MiB.", flush=True)
        report_progress(55, "PDF-base montado. Preparando a paginação...")
        return output.page_count
    finally:
        output.close()


def stamp_footer(base_pdf: Path, final_pdf: Path) -> int:
    """Adiciona 'Página X de Y' dinamicamente em todas as páginas, com progresso."""
    print(f"[PAGINAÇÃO] Abrindo PDF base para numerar: {base_pdf.name}...", flush=True)
    doc = fitz.open(base_pdf)
    total = doc.page_count
    temp_final = final_pdf.with_suffix(".tmp.pdf")
    footer_font = fitz.Font("helv")  # cria a fonte uma única vez, não em cada página

    print(f"[PAGINAÇÃO] Aplicando rodapé em {total} páginas...", flush=True)

    try:
        for page_index in range(total):
            page = doc[page_index]
            rect = page.rect
            width = rect.width
            height = rect.height

            label = f"Página {page_index + 1} de {total}"

            # Caixa discreta branca atrás do número para garantir legibilidade
            # sem alterar escala/orientação/conteúdo original da folha.
            estimated_width = min(
                FOOTER_MAX_WIDTH,
                max(FOOTER_MIN_WIDTH, 6.0 * len(label) + 2 * FOOTER_PADDING_X + 20),
            )
            box_width = min(estimated_width, max(40.0, width - 10.0))
            box_height = min(FOOTER_HEIGHT, max(12.0, height - 10.0))

            x1 = max(2.0, width - FOOTER_RIGHT_MARGIN - box_width)
            y1 = max(2.0, height - FOOTER_BOTTOM_MARGIN - box_height)
            x2 = min(width - 2.0, x1 + box_width)
            y2 = min(height - 2.0, y1 + box_height)
            footer_rect = fitz.Rect(x1, y1, x2, y2)

            # O layout usa a página exibida; a escrita exige coordenadas sem
            # rotação. Converter a caixa e a origem mantém o rodapé no canto
            # inferior direito, com texto horizontal após a rotação da página.
            page.draw_rect(
                footer_rect * page.derotation_matrix,
                color=(1, 1, 1),
                fill=(1, 1, 1),
                width=0,
                overlay=True,
            )

            text_width = footer_font.text_length(label, fontsize=FOOTER_FONT_SIZE)
            baseline_y = footer_rect.y1 - 4.5
            text_x = footer_rect.x1 - FOOTER_PADDING_X - text_width
            text_x = max(footer_rect.x0 + FOOTER_PADDING_X, text_x)
            page.insert_text(
                fitz.Point(text_x, baseline_y) * page.derotation_matrix,
                label,
                fontname="helv",
                fontsize=FOOTER_FONT_SIZE,
                rotate=page.rotation,
                color=(0, 0, 0),
                overlay=True,
            )

            done = page_index + 1
            overall_percent = 55 + 30 * (done / total if total else 1.0)
            report_progress(overall_percent, f"Aplicando rodapé: {done}/{total} páginas")
            if done % PROGRESS_LOG_INTERVAL == 0 or done == total:
                percent = done * 100.0 / total if total else 100.0
                print(f"[PAGINAÇÃO] Rodapé: {done}/{total} páginas ({percent:.1f}%).", flush=True)

        if temp_final.exists():
            temp_final.unlink()
        print("[PAGINAÇÃO] Gravando PDF final; a gravação pode ser a etapa mais demorada...", flush=True)
        report_progress(85, "Gravando PDF final. Aguarde a conclusão da gravação...")
        doc.save(
            str(temp_final),
            garbage=PDF_SAVE_GARBAGE_LEVEL,
            deflate=PDF_SAVE_DEFLATE,
        )
        print(f"[PAGINAÇÃO] Arquivo temporário salvo ({temp_final.stat().st_size / (1024**2):.1f} MiB).", flush=True)
    finally:
        doc.close()

    os.replace(temp_final, final_pdf)
    report_progress(87, "Paginação concluída. Validando o Databook...")
    return total


# =============================================================================
# VALIDAÇÃO
# =============================================================================

def sample_page_indices(total_pages: int, sample_count: int = 3) -> list[int]:
    if total_pages <= 0:
        return []
    candidates = {0, total_pages - 1, total_pages // 2}
    if sample_count >= 5:
        candidates.update({total_pages // 4, (3 * total_pages) // 4})
    return sorted(i for i in candidates if 0 <= i < total_pages)


def validate_final_pdf(final_pdf: Path, expected_total: int, index_start_0: int) -> tuple[bool, list[str]]:
    """Executa validações estruturais e uma verificação de renderização amostral."""
    statuses: list[str] = []
    ok = True

    # 1. Arquivo existe e possui bytes.
    exists_ok = final_pdf.exists() and final_pdf.is_file() and final_pdf.stat().st_size > 0
    statuses.append(f"[{'APROVADO' if exists_ok else 'REPROVADO'}] Arquivo final existe e tem tamanho > 0 bytes.")
    ok = ok and exists_ok

    if not exists_ok:
        return False, statuses

    # 2. Leitura pelo PyMuPDF e contagem de páginas.
    try:
        with fitz.open(final_pdf) as doc:
            actual_total = doc.page_count
            count_ok = actual_total == expected_total and actual_total > 0
            statuses.append(
                f"[{'APROVADO' if count_ok else 'REPROVADO'}] "
                f"Páginas: esperado={expected_total}, obtido={actual_total}."
            )
            ok = ok and count_ok

            # 3. Estrutura básica de todas as páginas.
            print(f"[VALIDAÇÃO] Verificando dimensões de {actual_total} páginas...", flush=True)
            structure_ok = True
            for page_number in range(actual_total):
                page = doc[page_number]
                if page.rect.width <= 0 or page.rect.height <= 0:
                    structure_ok = False
                    statuses.append(
                        f"[REPROVADO] Página {page_number + 1} possui dimensões inválidas."
                    )
                    break
                done = page_number + 1
                report_progress(88 + 7 * (done / actual_total if actual_total else 1.0),
                                f"Validando estrutura: {done}/{actual_total} páginas")
                if done % 500 == 0 or done == actual_total:
                    print(f"[VALIDAÇÃO] Dimensões: {done}/{actual_total} páginas.", flush=True)
            if structure_ok:
                statuses.append("[APROVADO] Estrutura: todas as páginas possuem dimensões válidas.")
            ok = ok and structure_ok

            # 4. O índice deve existir e conter o título.
            index_check_ok = False
            if 0 <= index_start_0 < actual_total:
                check_end = min(actual_total, index_start_0 + 5)
                text = "".join(doc[i].get_text("text") for i in range(index_start_0, check_end))
                normalized = unicodedata.normalize("NFKD", text).casefold()
                normalized = "".join(
                    ch for ch in normalized if not unicodedata.combining(ch)
                )
                index_check_ok = "indice" in normalized
            statuses.append(
                f"[{'APROVADO' if index_check_ok else 'REPROVADO'}] "
                "Estrutura do índice detectada no PDF final."
            )
            ok = ok and index_check_ok

            # 5. Renderização amostral para detectar PDF quebrado/clipped.
            print("[VALIDAÇÃO] Renderizando páginas de amostra...", flush=True)
            rendering_ok = True
            sample_indices = sample_page_indices(actual_total, sample_count=5)
            for idx in sample_indices:
                try:
                    pix = doc[idx].get_pixmap(matrix=fitz.Matrix(0.6, 0.6), alpha=False)
                    if pix.width <= 0 or pix.height <= 0 or len(pix.samples) == 0:
                        rendering_ok = False
                        statuses.append(
                            f"[REPROVADO] Renderização da página {idx + 1} retornou imagem inválida."
                        )
                        break
                except Exception as exc:
                    rendering_ok = False
                    statuses.append(
                        f"[REPROVADO] Falha ao renderizar página {idx + 1}: {exc}"
                    )
                    break
            if rendering_ok:
                statuses.append(
                    f"[APROVADO] Renderização amostral: {len(sample_indices)} página(s) renderizada(s) sem erro."
                )
            ok = ok and rendering_ok

            # 6. Verificação do rodapé nas páginas amostradas.
            footer_ok = True
            for idx in sample_indices:
                text = doc[idx].get_text("text")
                expected_footer = rf"(?<!\w)Página\s+{idx + 1}\s+de\s+{actual_total}(?!\w)"
                if re.search(expected_footer, text) is None:
                    footer_ok = False
                    statuses.append(
                        f"[REPROVADO] Rodapé não localizado na página {idx + 1}."
                    )
                    break
            if footer_ok:
                statuses.append("[APROVADO] Rodapé de paginação localizado nas páginas amostradas.")
            ok = ok and footer_ok

    except Exception as exc:
        statuses.append(f"[REPROVADO] PyMuPDF não conseguiu validar o PDF final: {exc}")
        return False, statuses

    # 7. Segunda leitura independente com pypdf.
    try:
        print("[VALIDAÇÃO] Iniciando leitura independente com pypdf...", flush=True)
        reader = PdfReader(str(final_pdf), strict=False)
        pypdf_total = len(reader.pages)
        pypdf_ok = pypdf_total == expected_total
        statuses.append(
            f"[{'APROVADO' if pypdf_ok else 'REPROVADO'}] "
            f"Leitura independente com pypdf: esperado={expected_total}, obtido={pypdf_total}."
        )
        ok = ok and pypdf_ok
    except Exception as exc:
        statuses.append(f"[REPROVADO] pypdf não conseguiu ler o PDF final: {exc}")
        ok = False

    return ok, statuses


def write_reports(output_dir: Path, scan: ScanResult, validation_lines: Iterable[str]) -> None:
    failures_path = output_dir / FAILURE_REPORT_FILENAME
    unidentified_path = output_dir / UNIDENTIFIED_REPORT_FILENAME
    validation_path = output_dir / VALIDATION_REPORT_FILENAME

    with failures_path.open("w", encoding="utf-8") as f:
        f.write("ARQUIVOS NAO PROCESSADOS / IGNORADOS\n")
        f.write("=" * 70 + "\n\n")
        if not scan.failed_pdfs and not scan.ignored_non_pdf:
            f.write("Nenhum arquivo foi ignorado por erro ou por ser não-PDF.\n")
        else:
            if scan.failed_pdfs:
                f.write("PDFs não processados:\n")
                for path, reason in scan.failed_pdfs:
                    f.write(f"- {display_path(path, scan.root)}\n  Motivo: {reason}\n\n")
            if scan.ignored_non_pdf:
                f.write("Arquivos não-PDF ignorados:\n")
                for path in scan.ignored_non_pdf:
                    f.write(f"- {display_path(path, scan.root)}\n")

    with unidentified_path.open("w", encoding="utf-8") as f:
        f.write("ARQUIVOS PROCESSADOS COM METADADOS NAO IDENTIFICADOS\n")
        f.write("=" * 70 + "\n\n")
        if not scan.unidentified:
            f.write("Todos os PDFs de fabricantes seguiram o padrão (MODELO) DESCRIÇÃO.\n")
        else:
            f.write(
                "Os arquivos abaixo foram inseridos normalmente usando fallback no índice.\n"
            )
            f.write("Quando não havia modelo entre parênteses, o índice usa o nome do fabricante como modelo.\n")
            f.write("O arquivo está listado aqui porque não seguiu o padrão esperado de identificação.\n\n")
            for path, reason in scan.unidentified:
                f.write(f"- {display_path(path, scan.root)}\n  Motivo: {reason}\n\n")

    with validation_path.open("w", encoding="utf-8") as f:
        f.write("VALIDACAO DO DATABOOK\n")
        f.write("=" * 70 + "\n\n")
        for line in validation_lines:
            f.write(line + "\n")


# =============================================================================
# FUNÇÃO PRINCIPAL DE GERAÇÃO
# =============================================================================

def gerar_databook(root_dir: Path, output_dir: Path) -> Path:
    global _SCAN_FILES_TOTAL, _SCAN_FILES_DONE
    root_dir = root_dir.resolve()
    output_dir = output_dir.resolve()
    validate_output_directory(root_dir, output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _SCAN_FILES_DONE = 0
    _SCAN_FILES_TOTAL = 0
    if root_dir.exists() and root_dir.is_dir():
        try:
            _SCAN_FILES_TOTAL = sum(
                1 for folder in root_dir.iterdir()
                if folder.is_dir() and folder.resolve() != output_dir
                for _ in folder.iterdir()
            )
        except OSError:
            _SCAN_FILES_TOTAL = 0
    report_progress(1, "Verificando a estrutura de pastas...")

    if output_dir.parent == root_dir:
        # Normal.
        pass

    print("=" * 78)
    print("GERADOR DE DATABOOK TECNICO")
    print("=" * 78)
    print(f"Pasta raiz : {root_dir}")
    print(f"Pasta saída: {output_dir}")
    print()

    scan = scan_structure(root_dir, output_dir)
    report_progress(12, "Leitura concluída. Preparando índice e capas...")

    print()
    print("[RESUMO DA LEITURA]")
    print(f"  PDFs válidos de entrada : {len(scan.all_valid_pdfs)}")
    print(f"  Páginas de entrada      : {scan.valid_input_pages}")
    print(f"  Fabricantes              : {len(scan.manufacturers)}")
    print(f"  Capas de fabricantes     : {scan.manufacturer_cover_pages}")
    print(f"  Não-PDF ignorados        : {len(scan.ignored_non_pdf)}")
    print(f"  PDFs com erro            : {len(scan.failed_pdfs)}")
    print(f"  Metadados não identific.: {len(scan.unidentified)}")

    if scan.valid_input_pages == 0:
        raise RuntimeError("Nenhum PDF válido encontrado para montar o Databook.")

    font_regular, font_bold = load_windows_font()
    print(f"[FONTE] Índice/capas: {font_regular} / {font_bold}")

    final_path = output_dir / FINAL_FILENAME

    with tempfile.TemporaryDirectory(prefix="databook_work_") as tmp:
        temp_dir = Path(tmp)

        # Gera capas dos fabricantes.
        report_progress(13, "Gerando capas dos fabricantes...")
        manufacturer_cover_paths: dict[str, Path] = {}
        for idx, group in enumerate(scan.manufacturers, start=1):
            cover_path = temp_dir / f"fabricante_capa_{idx:03d}.pdf"
            generate_manufacturer_cover_pdf(
                cover_path, group.name, font_regular, font_bold
            )
            manufacturer_cover_paths[group.name] = cover_path

        # Resolve o offset do índice por iteração.
        index_pdf, index_pages, start_pages, expected_total = stabilize_index(
            scan, temp_dir, font_regular, font_bold
        )
        report_progress(22, "Índice calculado. Iniciando a montagem do PDF...")

        print()
        print("[PAGINAÇÃO CALCULADA]")
        print(f"  Capa principal (páginas) : {sum(x.pages for x in scan.cover_files)}")
        print(f"  Índice (páginas)         : {index_pages}")
        print(f"  Total teórico final      : {expected_total}")

        # Monta o PDF sem rodapé.
        base_path = temp_dir / "Databook_Base.pdf"
        assembled_pages = assemble_base_pdf(
            scan, index_pdf, manufacturer_cover_paths, base_path
        )
        if assembled_pages != expected_total:
            raise RuntimeError(
                "A montagem não bateu com o total teórico antes da paginação: "
                f"esperado={expected_total}, montado={assembled_pages}."
            )

        print(f"[MONTAGEM] PDF base criado com {assembled_pages} páginas.")

        # Paginação unificada.
        print("[PAGINAÇÃO] Iniciando aplicação do rodapé em todas as páginas...", flush=True)
        stamp_footer(base_path, final_path)
        print(f"[PAGINAÇÃO] Rodapé aplicado em {assembled_pages} páginas.")

        # Índice começa logo após a capa principal; índice_start_0 é 0-based.
        index_start_0 = sum(item.pages for item in scan.cover_files)
        validation_ok, validation_lines = validate_final_pdf(
            final_path, expected_total, index_start_0
        )
        report_progress(98, "Validação concluída. Gravando relatórios...")

    # Grava relatórios fora do diretório temporário.
    write_reports(output_dir, scan, validation_lines)

    print()
    print("[VALIDAÇÃO]")
    for line in validation_lines:
        print(line)

    if validation_ok:
        report_progress(100, "Concluído! O Databook foi gerado e validado.")
        print()
        print("=" * 78)
        print("DATABOOK GERADO E VALIDADO COM SUCESSO")
        print(f"Arquivo: {final_path}")
        print("=" * 78)
        return final_path

    report_progress(100, "Concluído com avisos. Verifique o relatório de validação.")
    print()
    print("=" * 78)
    print("DATABOOK GERADO, MAS A VALIDAÇÃO ENCONTROU PROBLEMAS")
    print(f"Arquivo: {final_path}")
    print(f"Consulte: {output_dir / VALIDATION_REPORT_FILENAME}")
    print("=" * 78)
    return final_path


# =============================================================================
# ALIAS EXIGIDO PELO USUÁRIO
# =============================================================================

def validar_databook(final_pdf: str | Path,
                     expected_total: int,
                     index_start_0: int = 0) -> bool:
    """
    Função pública de validação solicitada.

    Retorna True quando todas as validações são aprovadas e imprime o relatório.
    """
    path = Path(final_pdf).resolve()
    ok, lines = validate_final_pdf(path, expected_total, index_start_0)
    print("\n".join(lines))
    print(f"STATUS FINAL: {'APROVADO' if ok else 'REPROVADO'}")
    return ok


# =============================================================================
# INTERFACE GRÁFICA (Tkinter) E CLI
# =============================================================================

class QueueLogWriter:
    """Redireciona prints de uma thread de trabalho para a fila da interface."""
    def __init__(self, events: "queue.Queue[tuple[str, object]]", kind: str = "log"):
        self.events = events
        self.kind = kind

    def write(self, text: str) -> int:
        if text:
            self.events.put((self.kind, text))
        return len(text)

    def flush(self) -> None:
        pass


def launch_gui() -> int:
    """Abre a interface para selecionar pastas e acompanhar o processamento."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except Exception as exc:
        print("Não foi possível carregar Tkinter para abrir a interface gráfica.")
        print("No Ubuntu/WSL, instale-o com: sudo apt install python3-tk")
        print(f"Detalhes: {exc}")
        print("Alternativamente, execute o script passando a pasta raiz no terminal.")
        return 2

    try:
        root_window = tk.Tk()
    except Exception as exc:
        print("Não foi possível abrir a janela gráfica neste ambiente.")
        print("Se estiver no WSL, confirme que o suporte gráfico/WSLg está ativo.")
        print(f"Detalhes: {exc}")
        print("Alternativamente, execute o script passando a pasta raiz no terminal.")
        return 2

    root_window.title("Gerador de Databook Técnico")
    root_window.geometry("840x650")
    root_window.minsize(720, 560)

    events: "queue.Queue[tuple[str, object]]" = queue.Queue()
    selected_root = tk.StringVar(value="")
    selected_output = tk.StringVar(value="")
    status_var = tk.StringVar(value="Selecione a pasta raiz e a pasta de saída.")
    progress_var = tk.DoubleVar(value=0.0)
    running = {"value": False}

    outer = ttk.Frame(root_window, padding=16)
    outer.pack(fill="both", expand=True)
    ttk.Label(outer, text="GERADOR DE DATABOOK TÉCNICO", font=("TkDefaultFont", 15, "bold")).pack(anchor="w")
    ttk.Label(
        outer,
        text="Selecione a pasta com 00_capa, 01_manuais, 02_projetos, 03_ensaios e as pastas dos fabricantes.",
        wraplength=790,
    ).pack(anchor="w", pady=(4, 14))

    # Pasta de entrada.
    ttk.Label(outer, text="Pasta raiz dos documentos:").pack(anchor="w")
    root_row = ttk.Frame(outer)
    root_row.pack(fill="x", pady=(4, 12))
    root_entry = ttk.Entry(root_row, textvariable=selected_root)
    root_entry.pack(side="left", fill="x", expand=True)

    # Pasta de saída.
    ttk.Label(outer, text="Pasta onde os arquivos de saída serão salvos:").pack(anchor="w")
    output_row = ttk.Frame(outer)
    output_row.pack(fill="x", pady=(4, 12))
    output_entry = ttk.Entry(output_row, textvariable=selected_output)
    output_entry.pack(side="left", fill="x", expand=True)

    def choose_root() -> None:
        chosen = filedialog.askdirectory(title="Selecione a pasta raiz do Databook", mustexist=True)
        if chosen:
            selected_root.set(chosen)
            # Sugestão automática; o usuário pode escolher outra pasta de saída depois.
            selected_output.set(str(Path(chosen) / DEFAULT_OUTPUT_DIRNAME))

    def choose_output() -> None:
        chosen = filedialog.askdirectory(title="Selecione a pasta de saída", mustexist=False)
        if chosen:
            selected_output.set(chosen)

    ttk.Button(root_row, text="Procurar...", command=choose_root).pack(side="left", padx=(8, 0))
    ttk.Button(output_row, text="Procurar...", command=choose_output).pack(side="left", padx=(8, 0))

    action_row = ttk.Frame(outer)
    action_row.pack(fill="x", pady=(0, 10))
    progress = ttk.Progressbar(action_row, mode="determinate", maximum=100, variable=progress_var)
    progress.pack(fill="x", expand=True, pady=(0, 8))
    status_label = ttk.Label(action_row, textvariable=status_var, wraplength=790)
    status_label.pack(anchor="w")

    log_frame = ttk.LabelFrame(outer, text="Andamento do processamento", padding=8)
    log_frame.pack(fill="both", expand=True, pady=(12, 10))
    log_text = tk.Text(log_frame, height=14, wrap="word", state="disabled", font=("TkFixedFont", 9))
    log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=log_text.yview)
    log_text.configure(yscrollcommand=log_scroll.set)
    log_scroll.pack(side="right", fill="y")
    log_text.pack(side="left", fill="both", expand=True)

    button_row = ttk.Frame(outer)
    button_row.pack(fill="x")
    start_button = ttk.Button(button_row, text="Gerar Databook")
    start_button.pack(side="left")
    def on_close() -> None:
        if running["value"]:
            messagebox.showwarning(
                "Processamento em andamento",
                "Aguarde o Databook terminar antes de fechar a janela.",
                parent=root_window,
            )
            return
        root_window.destroy()

    close_button = ttk.Button(button_row, text="Fechar", command=on_close)
    close_button.pack(side="right")
    root_window.protocol("WM_DELETE_WINDOW", on_close)

    def append_log(text: str) -> None:
        log_text.configure(state="normal")
        log_text.insert("end", text)
        log_text.see("end")
        log_text.configure(state="disabled")

    def progress_callback(percent: int, message: str) -> None:
        events.put(("progress", (percent, message)))

    def worker(root_path: Path, output_path: Path) -> None:
        global _PROGRESS_CALLBACK
        _PROGRESS_CALLBACK = progress_callback
        try:
            with contextlib.redirect_stdout(QueueLogWriter(events)), contextlib.redirect_stderr(QueueLogWriter(events)):
                final_path = gerar_databook(root_path, output_path)
            events.put(("done", str(final_path)))
        except Exception as exc:
            import traceback
            events.put(("error", f"{type(exc).__name__}: {exc}\n\n{traceback.format_exc()}"))
        finally:
            _PROGRESS_CALLBACK = None

    def start_generation() -> None:
        if running["value"]:
            return
        root_text = selected_root.get().strip()
        output_text = selected_output.get().strip()
        if not root_text:
            messagebox.showwarning("Pasta não selecionada", "Selecione a pasta raiz dos documentos.", parent=root_window)
            return
        if not output_text:
            output_text = str(Path(root_text) / DEFAULT_OUTPUT_DIRNAME)
            selected_output.set(output_text)
        root_path = Path(root_text).expanduser()
        output_path = Path(output_text).expanduser()
        if not root_path.exists() or not root_path.is_dir():
            messagebox.showerror("Pasta inválida", "A pasta raiz selecionada não existe ou não é uma pasta.", parent=root_window)
            return
        if root_path.resolve() == output_path.resolve():
            messagebox.showerror(
                "Pasta de saída inválida",
                "Escolha uma pasta de saída diferente da pasta raiz. Recomendação: uma subpasta chamada SAIDA.",
                parent=root_window,
            )
            return

        running["value"] = True
        start_button.configure(state="disabled")
        close_button.configure(state="disabled")
        progress_var.set(0)
        status_var.set("Iniciando... mantenha esta janela aberta até a conclusão.")
        log_text.configure(state="normal")
        log_text.delete("1.0", "end")
        log_text.configure(state="disabled")
        append_log(f"Pasta raiz : {root_path}\nPasta saída: {output_path}\n\n")
        threading.Thread(target=worker, args=(root_path, output_path), daemon=True).start()

    start_button.configure(command=start_generation)

    def poll_events() -> None:
        try:
            while True:
                kind, payload = events.get_nowait()
                if kind == "log":
                    append_log(str(payload))
                elif kind == "progress":
                    percent, message = payload  # type: ignore[misc]
                    progress_var.set(percent)
                    status_var.set(f"{percent}% — {message}")
                elif kind == "done":
                    running["value"] = False
                    start_button.configure(state="normal")
                    close_button.configure(state="normal")
                    progress_var.set(100)
                    status_var.set(f"100% — Processo concluído: {payload}")
                    append_log(f"\nCONCLUÍDO\nArquivo final: {payload}\n")
                    messagebox.showinfo(
                        "Databook concluído",
                        f"O processo terminou.\n\nArquivo final:\n{payload}\n\nConsulte Validacao_Databook.txt na pasta de saída.",
                        parent=root_window,
                    )
                elif kind == "error":
                    running["value"] = False
                    start_button.configure(state="normal")
                    close_button.configure(state="normal")
                    status_var.set("O processo terminou com erro. Consulte o registro abaixo.")
                    append_log(f"\nERRO FATAL\n{payload}\n")
                    messagebox.showerror("Erro ao gerar Databook", str(payload), parent=root_window)
        except queue.Empty:
            pass
        if root_window.winfo_exists():
            root_window.after(100, poll_events)

    root_window.after(100, poll_events)
    root_window.mainloop()
    return 0


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Monta um Databook Técnico em PDF único a partir da estrutura de pastas definida."
    )
    parser.add_argument(
        "root",
        nargs="?",
        type=Path,
        default=DEFAULT_ROOT_DIR,
        help=f"Pasta raiz do Databook (padrão: {DEFAULT_ROOT_DIR})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Pasta de saída. Padrão: <root>/SAIDA",
    )
    return parser.parse_args(argv)


def main() -> int:
    # Sem argumentos, abre a interface gráfica. Com argumentos, preserva o CLI.
    if len(sys.argv) == 1:
        return launch_gui()

    args = parse_args()
    root = args.root
    output = args.output if args.output is not None else root / DEFAULT_OUTPUT_DIRNAME

    try:
        gerar_databook(root, output)
        return 0
    except KeyboardInterrupt:
        print("\n[ABORTADO] Operação interrompida pelo usuário.")
        return 130
    except Exception as exc:
        print(f"\n[ERRO FATAL] {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
