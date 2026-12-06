"""Contratos observáveis de CLI, logs e progresso, antes da refatoração."""

import queue
import sys

import pytest

import dtb_gerador as dtb


def test_queue_writer_preserves_text_and_flush_does_not_add_events():
    events = queue.Queue()
    writer = dtb.QueueLogWriter(events)
    assert writer.write("Texto sintético\n") == len("Texto sintético\n")
    assert writer.write("") == 0
    assert writer.write("continuação") == len("continuação")
    writer.flush()
    assert events.get_nowait() == ("log", "Texto sintético\n")
    assert events.get_nowait() == ("log", "continuação")
    assert events.empty()


def test_main_without_arguments_calls_gui(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["dtb_gerador.py"])
    monkeypatch.setattr(dtb, "launch_gui", lambda: 2)
    assert dtb.main() == 2


@pytest.mark.parametrize("explicit_output", [False, True])
def test_main_passes_selected_paths_to_generation(tmp_path, monkeypatch, explicit_output):
    root, output = tmp_path / "entrada", tmp_path / "saida"
    arguments = ["dtb_gerador.py", str(root)]
    if explicit_output:
        arguments += ["--output", str(output)]
    calls = []
    monkeypatch.setattr(sys, "argv", arguments)
    monkeypatch.setattr(dtb, "gerar_databook", lambda *args: calls.append(args))
    assert dtb.main() == 0
    assert calls == [(root, output if explicit_output else root / "SAIDA")]


@pytest.mark.parametrize("error,code,message", [
    (RuntimeError("Falha sintética"), 1, "ERRO FATAL"),
    (KeyboardInterrupt(), 130, "ABORTADO"),
])
def test_main_preserves_error_status_and_message(tmp_path, monkeypatch, capsys, error, code, message):
    def fail(*args):
        raise error

    monkeypatch.setattr(sys, "argv", ["dtb_gerador.py", str(tmp_path / "entrada")])
    monkeypatch.setattr(dtb, "gerar_databook", fail)
    assert dtb.main() == code
    assert message in capsys.readouterr().out


def test_generation_restarts_progress_on_each_run(tmp_path, pdf_factory, monkeypatch):
    root = tmp_path / "entrada"
    pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    events = []
    monkeypatch.setattr(dtb, "report_progress", lambda percent, message: events.append((percent, message)))
    for number in range(2):
        events.clear()
        final = dtb.gerar_databook(root, tmp_path / f"saida{number}")
        assert final.is_file()
        assert events[0][0] == 1
        assert events[-1][0] == 100
        assert all(0 <= percent <= 100 for percent, _ in events)
        assert [message for _, message in events if message.startswith("Lendo arquivos:")] == [
            "Lendo arquivos: 1/1",
        ]


def test_failed_generation_does_not_prevent_next_run(tmp_path, pdf_factory, monkeypatch):
    events = []
    monkeypatch.setattr(dtb, "report_progress", lambda percent, message: events.append((percent, message)))
    root = tmp_path / "entrada"
    root.mkdir()
    with pytest.raises(FileNotFoundError):
        dtb.gerar_databook(root, tmp_path / "saida_falha")
    pdf_factory(root / "00_capa" / "capa.pdf", ["CAPA"])
    events.clear()
    dtb.gerar_databook(root, tmp_path / "saida_valida")
    assert events[0][0] == 1
    assert events[-1][0] == 100
