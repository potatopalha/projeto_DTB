"""Mede somente entradas sintéticas próprias, criadas em pastas temporárias."""

from __future__ import annotations

import argparse
import contextlib
from functools import wraps
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = {
    "muitos_pequenos": (60, 1),
    "poucos_extensos": (1, 60),
}
STAGES = {
    "scan_structure": "leitura",
    "load_windows_font": "fontes",
    "generate_manufacturer_cover_pdf": "capas",
    "stabilize_index": "indice",
    "assemble_base_pdf": "montagem_e_gravacao_base",
    "stamp_footer": "rodapes_e_gravacao_final",
    "validate_final_pdf": "validacao",
    "write_reports": "relatorios",
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def peak_memory_mib() -> float | None:
    try:
        import resource
    except ImportError:
        return None
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value / (1024 ** 2 if sys.platform == "darwin" else 1024)


def run_synthetic(scenario: str) -> dict:
    sys.path.insert(0, str(PROJECT_ROOT / "source"))
    import dtb_gerador as dtb
    from reportlab.pdfgen import canvas

    count, pages = SCENARIOS[scenario]
    timings = {label: 0.0 for label in STAGES.values()}
    details = {"geracoes_indice": 0, "bytes_pdf_base": 0, "validacao_aprovada": False}

    def timed(name, function):
        @wraps(function)
        def measured(*args, **kwargs):
            started = perf_counter()
            try:
                result = function(*args, **kwargs)
            finally:
                timings[STAGES[name]] += perf_counter() - started
            if name == "assemble_base_pdf":
                details["bytes_pdf_base"] = args[3].stat().st_size
            elif name == "validate_final_pdf":
                details["validacao_aprovada"] = result[0]
            return result
        return measured

    original_index = dtb.generate_index_pdf

    def count_index(*args, **kwargs):
        details["geracoes_indice"] += 1
        return original_index(*args, **kwargs)

    with tempfile.TemporaryDirectory(prefix="dtb_benchmark_sintetico_") as temporary:
        root, output = Path(temporary) / "entrada", Path(temporary) / "saida"
        inputs = []

        def create(path, page_count):
            path.parent.mkdir(parents=True, exist_ok=True)
            pdf = canvas.Canvas(str(path), invariant=1)
            for number in range(page_count):
                pdf.drawString(40, 780, f"Documento sintetico - pagina {number + 1}")
                pdf.showPage()
            pdf.save()
            inputs.append(path)

        create(root / "00_capa" / "capa.pdf", 1)
        for manufacturer in range(1, 5):
            for number in range(1, count + 1):
                create(root / f"Fabricante Teste {manufacturer}" /
                       f"(MOD-{number:03d}) Documento sintetico {number:03d}.pdf", pages)
        before = {path: digest(path) for path in inputs}
        with contextlib.ExitStack() as stack:
            for name in STAGES:
                stack.enter_context(patch.object(dtb, name, timed(name, getattr(dtb, name))))
            stack.enter_context(patch.object(dtb, "generate_index_pdf", count_index))
            sink = stack.enter_context(open(os.devnull, "w"))
            stack.enter_context(contextlib.redirect_stdout(sink))
            started = perf_counter()
            final = dtb.gerar_databook(root, output)
            total_time = perf_counter() - started
        memory = peak_memory_mib()
        if not details["validacao_aprovada"]:
            raise RuntimeError("O benchmark produziu um PDF reprovado na validação.")
        if {path: digest(path) for path in inputs} != before:
            raise RuntimeError("O benchmark detectou alteração de entrada sintética.")
        with dtb.fitz.open(final) as document:
            final_pages = document.page_count
        return {
            "cenario": scenario,
            "pdfs_entrada": len(inputs),
            "paginas_entrada": 1 + 4 * count * pages,
            "paginas_finais": final_pages,
            "bytes_entrada": sum(path.stat().st_size for path in inputs),
            "bytes_pdf_final": final.stat().st_size,
            "tempo_total_s": total_time,
            "tempos_etapas_s": timings,
            "pico_rss_processo_mib": memory,
            **details,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeticoes", type=int, default=3)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", choices=SCENARIOS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(run_synthetic(args.worker), ensure_ascii=False))
        return
    if args.repeticoes < 1:
        parser.error("--repeticoes deve ser maior que zero")
    runs = []
    for scenario in SCENARIOS:
        for _ in range(args.repeticoes):
            completed = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", scenario],
                check=True, capture_output=True, text=True,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            runs.append(json.loads(completed.stdout))
    summary = {}
    for scenario in SCENARIOS:
        selected = [run for run in runs if run["cenario"] == scenario]
        summary[scenario] = {
            "mediana_total_s": statistics.median(run["tempo_total_s"] for run in selected),
            "minimo_total_s": min(run["tempo_total_s"] for run in selected),
            "maximo_total_s": max(run["tempo_total_s"] for run in selected),
            "medianas_etapas_s": {
                label: statistics.median(run["tempos_etapas_s"][label] for run in selected)
                for label in STAGES.values()
            },
        }
    report = {
        "ambiente": {
            "python": platform.python_version(), "sistema": platform.system(),
            "arquitetura": platform.machine(), "cpus_logicas": os.cpu_count(),
            "dependencias": {name: version(name) for name in ("PyMuPDF", "pypdf", "reportlab")},
            "sha256_codigo": digest(PROJECT_ROOT / "source" / "dtb_gerador.py"),
        },
        "metodo": {
            "repeticoes": args.repeticoes,
            "tempo": "Somente gerar_databook, sem criação das entradas e verificação de hashes.",
            "memoria": "Pico RSS do processo isolado, incluindo imports e criação das entradas; null se indisponível.",
            "limites": "PDFs simples com texto; não representa imagens, CAD ou compressão complexa. Sem controle de cache de disco.",
        },
        "resumo": summary, "execucoes": runs,
    }
    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        # Criação exclusiva evita sobrescrever qualquer arquivo existente.
        with args.output.open("x", encoding="utf-8") as destination:
            destination.write(serialized)
    else:
        print(serialized, end="")


if __name__ == "__main__":
    main()
