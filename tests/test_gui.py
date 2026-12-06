"""Verificação da interface extraída, sem abrir janelas."""

import sys
from types import SimpleNamespace

import dtb_gerador as dtb
import dtb_gui


def test_entry_point_injects_generator_and_output_convention(monkeypatch):
    calls = []

    def open_window(generate, output_name):
        calls.append((generate, output_name))
        return 2

    monkeypatch.setattr(dtb_gui, "launch_gui", open_window)
    assert dtb.launch_gui() == 2
    assert calls == [(dtb.gerar_databook, dtb.DEFAULT_OUTPUT_DIRNAME)]


def test_gui_reports_missing_tkinter(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "tkinter", None)
    assert dtb.launch_gui() == 2
    assert "Não foi possível carregar Tkinter" in capsys.readouterr().out


def test_gui_reports_unavailable_display(monkeypatch, capsys):
    def unavailable_display():
        raise RuntimeError("Tela sintética indisponível")

    fake_tk = SimpleNamespace(Tk=unavailable_display, filedialog=None, messagebox=None, ttk=None)
    monkeypatch.setitem(sys.modules, "tkinter", fake_tk)
    assert dtb.launch_gui() == 2
    assert "Não foi possível abrir a janela" in capsys.readouterr().out
