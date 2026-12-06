"""Interface Tkinter; recebe a função de geração sem importar o processamento de PDF."""

from __future__ import annotations

import contextlib
from pathlib import Path
import queue
import threading
from typing import Callable

from dtb_progress import QueueLogWriter, progress_session


def launch_gui(generate_databook: Callable[[Path, Path], Path], default_output_dirname: str) -> int:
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
            selected_output.set(str(Path(chosen) / default_output_dirname))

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
        try:
            with progress_session(progress_callback), contextlib.redirect_stdout(QueueLogWriter(events)), contextlib.redirect_stderr(QueueLogWriter(events)):
                final_path = generate_databook(root_path, output_path)
            events.put(("done", str(final_path)))
        except Exception as exc:
            import traceback
            events.put(("error", f"{type(exc).__name__}: {exc}\n\n{traceback.format_exc()}"))

    def start_generation() -> None:
        if running["value"]:
            return
        root_text = selected_root.get().strip()
        output_text = selected_output.get().strip()
        if not root_text:
            messagebox.showwarning("Pasta não selecionada", "Selecione a pasta raiz dos documentos.", parent=root_window)
            return
        if not output_text:
            output_text = str(Path(root_text) / default_output_dirname)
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


