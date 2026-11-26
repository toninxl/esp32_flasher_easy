"""Interface gráfica CustomTkinter para o Easymine Gateway Updater.

Versão simplificada para usuários não técnicos:
- Importação de firmware via arquivo ZIP (busca .bin por padrão de nome)
- Chip fixo ESP32 — sem seletor de chip
- Baud de flash fixo em 921600 — sem campo editável
- Erase flash sempre ativo antes de gravar
- Monitor serial abre após gravação bem-sucedida (opcional, via checkbox)
- Reset do ESP32 (DTR/RTS) ao abrir o monitor é opcional, via checkbox
- Log pode ser salvo em arquivo .txt (botão "Salvar Log")
- CRLF sempre ativo no envio serial
- Erros do esptool traduzidos para português com dicas contextuais
- Sem botão "Limpar Flash", sem "Detectar chip", sem filtro regex
"""

import json
import os
import re
import sys
import tempfile
import threading
import zipfile
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from esp32_flasher.flasher import ESP32Flasher
from esp32_flasher.serial_monitor import SerialMonitor

# Chip fixo — apenas ESP32 suportado nesta versão simplificada
_FIXED_CHIP = "ESP32"

# Endereços fixos para ESP32 (PlatformIO / Arduino)
_FIXED_ADDRESSES = {
    "bootloader": "0x1000",
    "partitions": "0x8000",
    "boot_app0":  "0xe000",
    "firmware":   "0x10000",
}

# Baud rate fixo para gravação (não editável pelo usuário)
_FLASH_BAUD = 921600

# Diretório e arquivo de configuração em ~/.easymine_gateway_updater/config.json
_CONFIG_DIR = Path.home() / ".easymine_gateway_updater"
CONFIG_FILE = _CONFIG_DIR / "config.json"

# Regex para parsear progresso do esptool: "Writing at 0x00010000... (45 %)"
_RE_PROGRESS = re.compile(r"\((\d+)\s*%\)")


def _resource_path(*parts: str) -> Path:
    """Resolve caminho de recurso (assets) em dev e em build PyInstaller.

    Em modo frozen os recursos são extraídos para ``sys._MEIPASS``; em
    desenvolvimento ficam ao lado deste módulo.

    Args:
        *parts: Componentes do caminho relativo dentro do pacote.

    Returns:
        Caminho absoluto para o recurso.
    """
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    else:
        base = Path(__file__).parent
    return base.joinpath(*parts)

class ESP32FlasherApp(ctk.CTk):
    """Janela principal da aplicação Easymine Gateway Updater."""

    def __init__(self):
        """Inicializa a interface gráfica simplificada."""
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Easymine Gateway Updater")
        self.geometry("700x650")
        self.minsize(600, 550)
        self._set_window_icon()

        self.flasher = ESP32Flasher(output_callback=self._on_flash_output)
        self.serial_monitor = SerialMonitor(callback=self._on_serial_data)
        self._flashing = False

        # CRLF sempre ativo — sem checkbox exposto ao usuário
        self.serial_monitor.crlf_enabled = True

        # erase_var: comportamento fixo (sempre ativo, sem checkbox)
        self.erase_var = ctk.BooleanVar(value=True)
        # monitor_var: controla se o monitor serial abre após gravar (checkbox)
        self.monitor_var = ctk.BooleanVar(value=True)
        # monitor_reset_var: reinicia o ESP32 (pulso RTS) ao abrir o monitor.
        # Desmarcado, o monitor abre sem DTR/RTS e não reinicia o gateway.
        self.monitor_reset_var = ctk.BooleanVar(value=True)

        # Caminhos dos arquivos .bin (preenchidos via importação ZIP)
        self._file_paths: dict[str, str] = {}
        # Labels que exibem os nomes dos arquivos encontrados no ZIP
        self._file_labels: dict[str, ctk.CTkLabel] = {}

        self._build_ui()
        self._load_config()
        self._refresh_ports()

    def _set_window_icon(self):
        """Define o ícone da janela (barra de título e barra de tarefas).

        Usa ``iconbitmap`` com o ``.ico`` no Windows e ``iconphoto`` (via
        Pillow) como reforço multiplataforma para a barra de tarefas.
        Falhas são silenciosas — o ícone é puramente cosmético.
        """
        ico_path = _resource_path("assets", "icon.ico")
        png_path = _resource_path("assets", "logo.png")
        try:
            if ico_path.is_file():
                self.iconbitmap(default=str(ico_path))
        except Exception:  # noqa: BLE001 — ícone é cosmético
            pass
        try:
            if png_path.is_file():
                from PIL import Image, ImageTk

                self._icon_image = ImageTk.PhotoImage(Image.open(png_path))
                self.iconphoto(True, self._icon_image)
        except Exception:  # noqa: BLE001 — ícone é cosmético
            pass

    # ── Construção da UI ──────────────────────────────────────────────

    def _build_ui(self):
        """Constrói todos os widgets da interface simplificada."""
        self.grid_columnconfigure(0, weight=1)

        row = 0

        # --- Seção Conexão: Porta + Refresh + Baud monitor ---
        conn_frame = ctk.CTkFrame(self)
        conn_frame.grid(row=row, column=0, padx=10, pady=(10, 5), sticky="ew")
        conn_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(conn_frame, text="Porta:").grid(row=0, column=0, padx=5, pady=5)
        self.port_combo = ctk.CTkComboBox(conn_frame, values=[], width=150)
        self.port_combo.grid(row=0, column=1, padx=5, pady=5, sticky="ew")

        self.btn_refresh = ctk.CTkButton(
            conn_frame, text="⟳", width=35,
            command=self._refresh_ports,
        )
        self.btn_refresh.grid(row=0, column=2, padx=5, pady=5)

        # Baud do monitor serial (editável — diferente do baud de flash que é fixo)
        ctk.CTkLabel(conn_frame, text="Baud monitor:").grid(row=0, column=3, padx=5, pady=5)
        self.monitor_baud_entry = ctk.CTkEntry(conn_frame, width=80)
        self.monitor_baud_entry.insert(0, "115200")
        self.monitor_baud_entry.grid(row=0, column=4, padx=5, pady=5)

        row += 1

        # --- Seção Arquivos ---
        files_frame = ctk.CTkFrame(self)
        files_frame.grid(row=row, column=0, padx=10, pady=5, sticky="ew")
        files_frame.grid_columnconfigure(2, weight=1)

        # Botão "Importar Firmware" (abre ZIP)
        self.btn_import_fw = ctk.CTkButton(
            files_frame, text="Importar Firmware (.zip)", width=200,
            command=self._import_firmware_zip,
        )
        self.btn_import_fw.grid(row=0, column=0, columnspan=3, padx=5, pady=(5, 8), sticky="w")

        # 4 linhas de arquivo (somente leitura — preenchidas via importação ZIP)
        file_rows = [
            ("bootloader", "Bootloader:"),
            ("partitions", "Partitions:"),
            ("boot_app0",  "boot_app0 (opc.):"),
            ("firmware",   "Firmware:"),
        ]

        for i, (key, label_text) in enumerate(file_rows):
            ui_row = i + 1

            ctk.CTkLabel(files_frame, text=label_text).grid(
                row=ui_row, column=0, padx=5, pady=3, sticky="w",
            )

            ctk.CTkLabel(
                files_frame,
                text=_FIXED_ADDRESSES[key],
                width=70,
                font=ctk.CTkFont(family="Courier", size=12),
            ).grid(row=ui_row, column=1, padx=5, pady=3)

            file_label = ctk.CTkLabel(
                files_frame,
                text="(nenhum arquivo)",
                anchor="w",
                text_color="gray",
            )
            file_label.grid(row=ui_row, column=2, padx=5, pady=3, sticky="ew")
            self._file_labels[key] = file_label

        # Label de resultado da importação (visível, fora do terminal)
        self.import_result_label = ctk.CTkLabel(
            files_frame,
            text="",
            anchor="w",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.import_result_label.grid(
            row=len(file_rows) + 1, column=0, columnspan=3,
            padx=5, pady=(5, 5), sticky="ew",
        )

        row += 1

        # --- Botões principais ---
        btn_frame = ctk.CTkFrame(self)
        btn_frame.grid(row=row, column=0, padx=10, pady=5, sticky="ew")

        self.btn_flash = ctk.CTkButton(
            btn_frame, text="Gravar Firmware",
            command=self._start_flash,
            fg_color="green",
        )
        self.btn_flash.grid(row=0, column=0, padx=5, pady=5)

        self.btn_monitor = ctk.CTkButton(
            btn_frame, text="Monitor Serial",
            command=self._toggle_monitor,
        )
        self.btn_monitor.grid(row=0, column=1, padx=5, pady=5)

        # Checkbox: abre o monitor serial automaticamente após gravar
        self.chk_open_monitor = ctk.CTkCheckBox(
            btn_frame, text="Abrir monitor serial após gravar",
            variable=self.monitor_var,
        )
        self.chk_open_monitor.grid(row=0, column=2, padx=10, pady=5, sticky="w")

        self.btn_save_log = ctk.CTkButton(
            btn_frame, text="Salvar Log",
            command=self._save_log,
        )
        self.btn_save_log.grid(row=1, column=0, padx=5, pady=5)

        # Checkbox: reinicia o ESP32 ao abrir o monitor (desmarcar evita o reset)
        self.chk_monitor_reset = ctk.CTkCheckBox(
            btn_frame, text="Reiniciar ESP32 ao abrir monitor",
            variable=self.monitor_reset_var,
        )
        self.chk_monitor_reset.grid(row=1, column=2, padx=10, pady=5, sticky="w")

        row += 1

        # --- Área de Log (com suporte a tag "error" para texto vermelho) ---
        self.log_text = ctk.CTkTextbox(self, height=220, state="disabled")
        self.log_text.grid(row=row, column=0, padx=10, pady=5, sticky="nsew")
        self.grid_rowconfigure(row, weight=1)

        # Configura tag de erro com cor vermelha no widget Tk subjacente
        self.log_text._textbox.tag_configure("error", foreground="#ff4444")

        row += 1

        # --- Barra de Progresso ---
        self.progress_bar = ctk.CTkProgressBar(self, mode="determinate")
        self.progress_bar.set(0)
        self.progress_bar.grid(row=row, column=0, padx=10, pady=(0, 2), sticky="ew")

        row += 1

        # --- Banner de resultado da gravação (grande, colorido, bem visível) ---
        self.flash_result_label = ctk.CTkLabel(
            self, text="", anchor="center",
            font=ctk.CTkFont(size=18, weight="bold"),
        )
        self.flash_result_label.grid(row=row, column=0, padx=10, pady=(2, 4), sticky="ew")

        row += 1

        # --- Controles do monitor serial (envio + timestamps) ---
        monitor_ctrl_frame = ctk.CTkFrame(self)
        monitor_ctrl_frame.grid(row=row, column=0, padx=10, pady=(0, 5), sticky="ew")
        monitor_ctrl_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(monitor_ctrl_frame, text="Enviar:").grid(
            row=0, column=0, padx=(5, 2), pady=4, sticky="w",
        )
        self.monitor_send_entry = ctk.CTkEntry(
            monitor_ctrl_frame, placeholder_text="comando...",
        )
        self.monitor_send_entry.grid(row=0, column=1, padx=2, pady=4, sticky="ew")
        self.monitor_send_entry.bind("<Return>", lambda _e: self._send_monitor_command())

        self.btn_send_cmd = ctk.CTkButton(
            monitor_ctrl_frame, text="Enviar", width=70,
            command=self._send_monitor_command,
        )
        self.btn_send_cmd.grid(row=0, column=2, padx=(2, 8), pady=4)

        # Timestamps — único checkbox mantido nesta versão simplificada
        self.timestamps_var = ctk.BooleanVar(value=False)
        self.chk_timestamps = ctk.CTkCheckBox(
            monitor_ctrl_frame, text="Timestamps",
            variable=self.timestamps_var,
            command=self._on_timestamps_changed,
            width=110,
        )
        self.chk_timestamps.grid(row=0, column=3, padx=(0, 8), pady=4, sticky="w")

        row += 1

        # --- Barra de Status ---
        self.status_label = ctk.CTkLabel(self, text="Pronto", anchor="w")
        self.status_label.grid(row=row, column=0, padx=10, pady=(0, 5), sticky="ew")

    # ── Importar Firmware via ZIP ─────────────────────────────────────

    def _reset_file_labels(self):
        """Limpa todos os caminhos de arquivo e reseta labels para o estado inicial."""
        self._file_paths.clear()
        for key, label in self._file_labels.items():
            if key == "boot_app0":
                label.configure(text="(opcional)", text_color="gray")
            else:
                label.configure(text="(nenhum arquivo)", text_color="gray")
        self.import_result_label.configure(text="", text_color="gray")

    def _import_firmware_zip(self):
        """Abre seletor de arquivo ZIP e extrai .bin para campos de firmware."""
        zip_path = filedialog.askopenfilename(
            title="Selecionar arquivo de firmware (.zip)",
            filetypes=[("Arquivo ZIP", "*.zip"), ("Todos", "*.*")],
        )
        if not zip_path:
            return

        # Sempre limpa estado anterior ao importar novo ZIP
        self._reset_file_labels()

        if not zipfile.is_zipfile(zip_path):
            msg = "Arquivo selecionado nao e um ZIP valido"
            self.import_result_label.configure(text=msg, text_color="#ff4444")
            self.log_append_error(f"[Erro] {msg}: {zip_path}")
            return

        extract_dir = tempfile.mkdtemp(prefix="esp32fw_")
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)
        except zipfile.BadZipFile as exc:
            msg = f"Falha ao extrair ZIP: {exc}"
            self.import_result_label.configure(text=msg, text_color="#ff4444")
            self.log_append_error(f"[Erro] {msg}")
            return

        # Coleta todos os .bin extraídos (busca recursiva)
        all_bins: list[Path] = []
        for root, _dirs, files in os.walk(extract_dir):
            for fname in files:
                if fname.lower().endswith(".bin"):
                    all_bins.append(Path(root) / fname)

        if not all_bins:
            msg = "Nenhum arquivo .bin encontrado no ZIP"
            self.import_result_label.configure(text=msg, text_color="#ff4444")
            self.log_append_error(f"[Erro] {msg}")
            return

        # Classifica cada .bin pelo padrão de nome
        mapped: dict[str, Path | None] = {
            "bootloader": None,
            "partitions": None,
            "boot_app0": None,
            "firmware": None,
        }
        remaining: list[Path] = []

        for bin_path in all_bins:
            name_lower = bin_path.name.lower()
            if "bootloader" in name_lower:
                mapped["bootloader"] = bin_path
            elif "partitions" in name_lower:
                mapped["partitions"] = bin_path
            elif "boot_app0" in name_lower:
                mapped["boot_app0"] = bin_path
            elif bin_path.name.lower() == "firmware.bin":
                mapped["firmware"] = bin_path
            else:
                remaining.append(bin_path)

        # Se firmware ainda não foi identificado, usa o maior .bin restante
        if mapped["firmware"] is None and remaining:
            largest = max(remaining, key=lambda p: p.stat().st_size)
            mapped["firmware"] = largest
            self.log_append(
                f"[ZIP] firmware identificado pelo maior .bin restante: {largest.name}"
            )

        # Atualiza caminhos internos e labels de exibição
        missing_essential = []

        for key, bin_path in mapped.items():
            label = self._file_labels[key]
            if bin_path is not None:
                self._file_paths[key] = str(bin_path)
                label.configure(text=bin_path.name, text_color="#66cc66")
            else:
                if key == "boot_app0":
                    label.configure(text="(opcional — nao encontrado)", text_color="gray")
                else:
                    label.configure(text="NAO ENCONTRADO", text_color="#ff4444")
                    missing_essential.append(key)

        zip_name = Path(zip_path).name
        if missing_essential:
            nomes = ", ".join(missing_essential)
            msg = f"Faltam arquivos essenciais: {nomes}"
            self.import_result_label.configure(text=msg, text_color="#ff4444")
            self.log_append_error(
                f"[Erro] {msg}\n"
                "  -> O ZIP deve conter bootloader, partitions e firmware (.bin)."
            )
        else:
            msg = f"Firmware importado com sucesso: {zip_name}"
            self.import_result_label.configure(text=msg, text_color="#66cc66")
            self.log_append(f"[ZIP] Importacao concluida de: {zip_name}")

    # ── Ações ─────────────────────────────────────────────────────────

    def _refresh_ports(self):
        """Atualiza a lista de portas e auto-detecta a porta do ESP32.

        Espelha o modo "Auto" do PlatformIO: filtra as portas pelos VID:PID
        dos chips USB-serial comuns em placas ESP32 e seleciona a mais
        provável automaticamente.  Se nenhuma for identificada como ESP32,
        cai para a primeira porta disponível.
        """
        ports = self.flasher.list_serial_ports()
        self.port_combo.configure(values=ports)

        if not ports:
            self.port_combo.set("")
            self._set_status("Nenhuma porta encontrada — conecte o Gateway via USB")
            return

        detected = self.flasher.detect_esp32_ports()
        if detected:
            device, desc = detected[0]
            self.port_combo.set(device)
            self._set_status(f"ESP32 detectado automaticamente: {device} ({desc})")
        else:
            self.port_combo.set(ports[0])
            self._set_status(f"Porta {ports[0]} selecionada (ESP32 nao identificado)")

    def _start_flash(self):
        """Inicia gravação de firmware em thread separada.

        Chip fixo ESP32, baud fixo 921600, erase sempre ativo.
        Fecha monitor serial antes de iniciar para liberar a porta.
        """
        if self._flashing:
            return

        port = self.port_combo.get()
        if not port:
            self._set_status("Erro: nenhuma porta selecionada")
            return

        # Monta lista de pares (endereço, caminho) — boot_app0 é opcional
        files_with_addresses = []
        required_keys = ["bootloader", "partitions", "firmware"]

        for key in ["bootloader", "partitions", "boot_app0", "firmware"]:
            filepath = self._file_paths.get(key, "")
            address = _FIXED_ADDRESSES[key]

            if filepath:
                if not os.path.isfile(filepath):
                    self._set_status(f"Erro: arquivo nao encontrado — {Path(filepath).name}")
                    self.log_append_error(
                        f"[Erro] Arquivo nao encontrado: {filepath}"
                    )
                    return
                files_with_addresses.append((address, filepath))
            elif key in required_keys:
                self._set_status(f"Erro: {key} e obrigatorio")
                self.log_append_error(
                    f"[Erro] Campo obrigatorio vazio: {key}\n"
                    "Use 'Importar Firmware' para importar o arquivo ZIP."
                )
                return

        # Fecha monitor serial se estiver ativo — libera a porta serial
        if self.serial_monitor.is_running:
            self.serial_monitor.stop()
            self.log_append("[Monitor serial fechado para gravação]")

        self._flashing = True
        self._set_buttons_state(False)
        self._set_status("Gravando...")
        self.progress_bar.set(0)
        self.flash_result_label.configure(text="")

        self.log_append("=" * 50)
        self.log_append(
            f"Iniciando gravação — {_FIXED_CHIP} em {port} @ {_FLASH_BAUD} (erase: sim)"
        )
        self.log_append("=" * 50)

        thread = threading.Thread(
            target=self._flash_worker,
            args=(port, files_with_addresses),
            daemon=True,
        )
        thread.start()

    def _flash_worker(self, port: str, files_with_addresses: list):
        """Worker de gravação — roda em thread daemon separada.

        Args:
            port: Porta serial selecionada.
            files_with_addresses: Lista de tuplas (endereço, caminho_arquivo).
        """
        try:
            ret = self.flasher.flash(
                port,
                _FLASH_BAUD,
                files_with_addresses,
                erase_before=True,
            )
        except Exception as exc:  # noqa: BLE001
            self.after(0, lambda e=exc: self.log_append_error(f"[Erro inesperado] {e}"))
            ret = 1
        self.after(0, lambda: self._on_flash_complete(ret, port))

    def _on_flash_complete(self, returncode: int, port: str):
        """Callback chamado na main thread após conclusão da gravação.

        Args:
            returncode: Código de retorno do esptool (0 = sucesso).
            port: Porta usada — passada para abrir o monitor serial automaticamente.
        """
        self._flashing = False
        self._set_buttons_state(True)

        if returncode == 0:
            self.progress_bar.set(1.0)
            self._set_status("Gravacao concluida com sucesso!")
            self.flash_result_label.configure(
                text="✓  FIRMWARE GRAVADO COM SUCESSO", text_color="#22aa44",
            )
            messagebox.showinfo(
                "Gravação concluída", "Firmware gravado com sucesso!",
            )
            # Monitor abre apenas se a checkbox estiver marcada
            if self.monitor_var.get():
                self._start_monitor(port)
        else:
            self.progress_bar.set(0)
            self._set_status(f"Erro na gravacao (codigo {returncode})")
            self.flash_result_label.configure(
                text=f"✗  ERRO NA GRAVAÇÃO (código {returncode})", text_color="#ff4444",
            )
            messagebox.showerror(
                "Erro na gravação",
                f"A gravação falhou (código {returncode}).\n"
                "Veja o log para detalhes.",
            )

    def _toggle_monitor(self):
        """Abre ou fecha o monitor serial manualmente."""
        if self.serial_monitor.is_running:
            self.serial_monitor.stop()
            self.log_append("[Monitor serial fechado]")
            self._set_status("Pronto")
            self.btn_monitor.configure(text="Monitor Serial")
        else:
            port = self.port_combo.get()
            if not port:
                self._set_status("Erro: nenhuma porta selecionada")
                return
            self._start_monitor(port)

    def _start_monitor(self, port: str):
        """Inicia o monitor serial na porta indicada.

        Args:
            port: Porta serial a monitorar.
        """
        try:
            baud = int(self.monitor_baud_entry.get().strip())
        except ValueError:
            baud = 115200

        reset = self.monitor_reset_var.get()
        try:
            self.serial_monitor.start(port, baud, reset=reset)
        except Exception as exc:  # noqa: BLE001
            self.log_append_error(f"[Erro ao abrir monitor] {exc}")
            self._set_status("Erro no monitor serial")
            self.btn_monitor.configure(text="Monitor Serial")
            return

        reset_info = "ESP32 reiniciado" if reset else "sem reiniciar o ESP32"
        self.log_append(f"[Monitor serial aberto — {port} @ {baud}, {reset_info}]")
        self._set_status("Monitor Serial")
        self.btn_monitor.configure(text="Parar Monitor")

    # ── Controles do monitor serial ───────────────────────────────────

    def _send_monitor_command(self):
        """Envia o comando digitado no entry para a porta serial."""
        text = self.monitor_send_entry.get()
        if not text:
            return

        if not self.serial_monitor.is_running:
            self.log_append("[Monitor] Nao ha monitor ativo para enviar comandos")
            return

        success = self.serial_monitor.send(text)
        if success:
            self.log_append(f">>> {text}")
            self.monitor_send_entry.delete(0, "end")
        else:
            self.log_append("[Monitor] Falha ao enviar comando")

    def _on_timestamps_changed(self):
        """Propaga alteração do toggle de timestamps para o SerialMonitor."""
        self.serial_monitor.timestamps_enabled = self.timestamps_var.get()

    # ── Callbacks internos ────────────────────────────────────────────

    def _on_flash_output(self, line: str):
        """Callback do esptool — recebe output linha a linha (thread daemon).

        Parseia percentual de progresso para a barra e verifica se a linha
        contém um erro conhecido para exibição em vermelho com dica traduzida.

        Args:
            line: Linha de texto emitida pelo esptool.
        """
        # Atualiza barra de progresso se linha tiver percentual
        match = _RE_PROGRESS.search(line)
        if match:
            percent = int(match.group(1))
            value = percent / 100.0
            self.after(0, lambda v=value: self.progress_bar.set(v))

        # Erros traduzidos pelo flasher começam com "[ERRO]"; erros internos com "[Erro"
        if "[ERRO]" in line or line.startswith("[Erro"):
            self.after(0, lambda ln=line: self.log_append_error(ln))
        else:
            self.after(0, lambda ln=line: self.log_append(ln))

    def _on_serial_data(self, line: str):
        """Callback do serial monitor — recebe dados da porta serial (thread daemon).

        Args:
            line: Linha recebida da porta serial (pode ter timestamp se ativo).
        """
        self.after(0, lambda ln=line: self.log_append(ln))
        # Se o monitor caiu (ex.: desconexão), restaura botão no thread principal
        if not self.serial_monitor.is_running:
            self.after(0, self._reset_monitor_button)

    def _reset_monitor_button(self):
        """Restaura o botão do monitor para o estado inicial após desconexão."""
        self.btn_monitor.configure(text="Monitor Serial")

    # ── Utilidades ────────────────────────────────────────────────────

    def log_append(self, text: str):
        """Adiciona texto normal à área de log com scroll automático.

        Args:
            text: Texto a inserir (sem \\n final — adicionado internamente).
        """
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def log_append_error(self, text: str):
        """Adiciona texto de erro em vermelho à área de log com scroll automático.

        Usa a tag "error" configurada no widget Tk subjacente com cor #ff4444.

        Args:
            text: Texto de erro a inserir (sem \\n final — adicionado internamente).
        """
        self.log_text.configure(state="normal")
        # Insere com tag de erro no widget Tk interno do CTkTextbox
        self.log_text._textbox.insert("end", text + "\n", "error")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _save_log(self):
        """Salva todo o conteúdo da área de log em um arquivo .txt (UTF-8).

        Sugere o nome ``easymine_log_AAAA-MM-DD_HH-MM-SS.txt``. As cores não
        são preservadas; as linhas de erro mantêm o prefixo ``[ERRO]``/``[Erro``.
        """
        content = self.log_text.get("1.0", "end-1c")
        if not content.strip():
            messagebox.showinfo("Salvar log", "O log está vazio. Não há nada para salvar.")
            return

        default_name = datetime.now().strftime("easymine_log_%Y-%m-%d_%H-%M-%S.txt")
        path = filedialog.asksaveasfilename(
            title="Salvar log como",
            initialfile=default_name,
            defaultextension=".txt",
            filetypes=[("Arquivo de texto", "*.txt"), ("Todos", "*.*")],
        )
        if not path:
            return  # usuário cancelou

        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
                if not content.endswith("\n"):
                    f.write("\n")
        except OSError as exc:
            messagebox.showerror("Salvar log", f"Não foi possível salvar o log:\n{exc}")
            self._set_status("Erro ao salvar log")
            return

        self._set_status(f"Log salvo em {path}")

    def _set_status(self, text: str):
        """Atualiza a barra de status.

        Args:
            text: Texto a exibir na barra de status.
        """
        self.status_label.configure(text=text)

    def _set_buttons_state(self, enabled: bool):
        """Habilita ou desabilita botões e campos editáveis durante operações.

        Trava todos os controles de ação durante gravação para evitar
        conflitos de acesso à porta serial.

        Args:
            enabled: True para habilitar, False para desabilitar.
        """
        state = "normal" if enabled else "disabled"

        # Botões de ação
        self.btn_flash.configure(state=state)
        self.btn_monitor.configure(state=state)
        self.btn_refresh.configure(state=state)
        self.btn_import_fw.configure(state=state)
        self.chk_open_monitor.configure(state=state)
        self.chk_monitor_reset.configure(state=state)

        # Campos de conexão
        self.port_combo.configure(state=state)
        self.monitor_baud_entry.configure(state=state)

    # ── Persistência ──────────────────────────────────────────────────

    def _load_config(self):
        """Carrega configurações salvas de ~/.easymine_gateway_updater/config.json.

        Campos salvos: port, monitor_baud, timestamps, open_monitor,
        monitor_reset, file_*.
        Campos fixos (chip, baud flash, erase, crlf) não são restaurados.
        """
        if not CONFIG_FILE.is_file():
            return
        try:
            with CONFIG_FILE.open("r", encoding="utf-8") as f:
                cfg = json.load(f)
        except (json.JSONDecodeError, OSError):
            return

        if cfg.get("port"):
            self.port_combo.set(cfg["port"])

        if cfg.get("monitor_baud"):
            self.monitor_baud_entry.delete(0, "end")
            self.monitor_baud_entry.insert(0, cfg["monitor_baud"])

        if "timestamps" in cfg:
            self.timestamps_var.set(cfg["timestamps"])
            self.serial_monitor.timestamps_enabled = cfg["timestamps"]

        if "open_monitor" in cfg:
            self.monitor_var.set(cfg["open_monitor"])

        if "monitor_reset" in cfg:
            self.monitor_reset_var.set(cfg["monitor_reset"])

        # Restaura caminhos de arquivo salvos
        for key in ["bootloader", "partitions", "boot_app0", "firmware"]:
            path = cfg.get(f"file_{key}", "")
            if path and os.path.isfile(path):
                self._file_paths[key] = path
                self._file_labels[key].configure(
                    text=Path(path).name, text_color="#66cc66",
                )

    def _save_config(self):
        """Salva configurações atuais em ~/.easymine_gateway_updater/config.json.

        Persiste apenas: port, monitor_baud, timestamps, open_monitor,
        monitor_reset e file_*.
        Configurações fixas (chip, baud flash, erase, crlf) não são salvas.
        """
        cfg = {
            "port": self.port_combo.get(),
            "monitor_baud": self.monitor_baud_entry.get(),
            "timestamps": self.timestamps_var.get(),
            "open_monitor": self.monitor_var.get(),
            "monitor_reset": self.monitor_reset_var.get(),
        }
        for key in ["bootloader", "partitions", "boot_app0", "firmware"]:
            cfg[f"file_{key}"] = self._file_paths.get(key, "")

        try:
            _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            with CONFIG_FILE.open("w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
        except OSError:
            pass

    def destroy(self):
        """Salva configurações e encerra a aplicação graciosamente."""
        if self.serial_monitor.is_running:
            self.serial_monitor.stop()
        self._save_config()
        super().destroy()
