"""Verifica o isolamento introduzido para o estado de progresso."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import dtb_gerador as dtb
from dtb_progress import progress_session, report_progress


@pytest.mark.parametrize("value,expected", [(-10, 0), (15.9, 15), (100, 100), (120, 100)])
def test_callback_receives_bounded_integer_progress(value, expected):
    events = []
    with progress_session(lambda percent, message: events.append((percent, message))):
        report_progress(value, "Mensagem sintética")
    assert events == [(expected, "Mensagem sintética")]


def test_nested_session_restores_callback_after_failure():
    outer, inner = [], []
    with progress_session(lambda percent, message: outer.append(message)):
        report_progress(1, "antes")
        with pytest.raises(RuntimeError, match="Falha sintética"):
            with progress_session(lambda percent, message: inner.append(message)):
                report_progress(2, "durante")
                raise RuntimeError("Falha sintética")
        report_progress(3, "depois")
    report_progress(4, "fora")
    assert outer == ["antes", "depois"]
    assert inner == ["durante"]


def test_progress_callbacks_are_isolated_between_threads():
    barrier = Barrier(2)

    def publish(label):
        events = []
        with progress_session(lambda percent, message: events.append(message)):
            barrier.wait(timeout=5)
            report_progress(50, label)
        report_progress(100, "fora da sessão")
        return events

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(publish, "primeira")
        second = executor.submit(publish, "segunda")
        assert first.result(timeout=10) == ["primeira"]
        assert second.result(timeout=10) == ["segunda"]


def test_callback_failure_does_not_interrupt_generation(tmp_path, pdf_factory):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    calls = []

    def unavailable_interface(percent, message):
        calls.append(percent)
        raise RuntimeError("Interface sintética indisponível")

    with progress_session(unavailable_interface):
        final = dtb.gerar_databook(root, tmp_path / "saida")
    assert calls[0] == 1 and calls[-1] == 100
    assert dtb.validar_databook(final, expected_total=2, index_start_0=1)


def test_nested_scans_have_independent_counters(tmp_path, pdf_factory, monkeypatch):
    outer, inner = tmp_path / "externa", tmp_path / "interna"
    cover = pdf_factory(outer / "00_capa" / "capa.pdf", ["CAPA EXTERNA"])
    pdf_factory(outer / "01_manuais" / "manual.pdf", ["MANUAL"])
    pdf_factory(inner / "00_capa" / "capa.pdf", ["CAPA INTERNA"])
    events = []
    original_inspect = dtb.inspect_pdf

    def inspect_with_nested_scan(path, *args):
        if path == cover:
            dtb.scan_structure(inner, tmp_path / "saida_interna")
        return original_inspect(path, *args)

    monkeypatch.setattr(dtb, "inspect_pdf", inspect_with_nested_scan)
    with progress_session(lambda percent, message: events.append(message)):
        result = dtb.scan_structure(outer, tmp_path / "saida_externa")
    assert len(result.all_valid_pdfs) == 2
    assert [message for message in events if message.startswith("Lendo arquivos:")] == [
        "Lendo arquivos: 1/2", "Lendo arquivos: 1/1", "Lendo arquivos: 2/2",
    ]
