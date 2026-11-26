"""Wrapper do esptool para gravação de firmware ESP32 via subprocesso.

Versão simplificada que suporta apenas ESP32 (chip fixo).

Quando empacotado com PyInstaller (``sys.frozen = True``), ``sys.executable``
aponta para o próprio ``.exe`` e não pode invocar ``-m esptool`` via
subprocesso sem reentrância no bootloader PyInstaller.  Nesse caso, o esptool
é chamado in-process via ``esptool.main()``, com stdout redirecionado para o
callback de linha usando ``contextlib.redirect_stdout``.

Fora do modo frozen (desenvolvimento normal), o subprocesso é mantido para
isolamento de processo e captura de stderr combinado.
"""

import contextlib
import io
import os
import subprocess
import sys

from serial.tools import list_ports

# VID:PID dos chips USB-serial mais comuns em placas ESP32.  Usado para
# auto-detectar a porta do dispositivo (equivalente ao modo "Auto" do
# PlatformIO, que filtra as portas por estes identificadores de hardware).
_ESP32_VIDPID = {
    (0x10C4, 0xEA60),  # Silicon Labs CP2102/CP210x
    (0x10C4, 0xEA70),  # Silicon Labs CP2105 (porta dupla)
    (0x10C4, 0xEA71),  # Silicon Labs CP2108
    (0x1A86, 0x7523),  # WCH CH340/CH341
    (0x1A86, 0x5523),  # WCH CH341 (modo serial)
    (0x1A86, 0x55D4),  # WCH CH9102
    (0x0403, 0x6001),  # FTDI FT232R
    (0x0403, 0x6010),  # FTDI FT2232
    (0x0403, 0x6014),  # FTDI FT232H
    (0x0403, 0x6015),  # FTDI FT-X
    (0x067B, 0x2303),  # Prolific PL2303
}

# VIDs cujo qualquer PID indica ESP32 (USB nativo da Espressif: S2/S3/C3).
_ESP32_VID_ANY = {0x303A}  # Espressif Systems (USB-JTAG/serial integrado)

# Prioridade de exibição por VID na auto-detecção: FTDI primeiro, depois
# CH340 (WCH); demais chips mantêm a ordem de enumeração do sistema.
_VID_PRIORITY = {
    0x0403: 0,  # FTDI
    0x1A86: 1,  # WCH CH340/CH341/CH9102
}


class ESP32Flasher:
    """Encapsula o esptool para operações de flash e erase no ESP32."""

    def __init__(self, output_callback):
        """Inicializa o flasher com callback para output em tempo real.

        Args:
            output_callback: Função chamada com cada linha de output do esptool.
        """
        self._callback = output_callback

    @staticmethod
    def list_serial_ports():
        """Retorna lista de portas seriais disponíveis."""
        return [p.device for p in list_ports.comports()]

    @staticmethod
    def detect_esp32_ports():
        """Auto-detecta portas que provavelmente são um ESP32.

        Filtra as portas seriais pelos VID:PID dos chips USB-serial comuns
        em placas ESP32 (CP210x, CH340, FTDI, PL2303) e pelo USB nativo da
        Espressif (VID 0x303A).  Equivale ao modo "Auto" do PlatformIO.

        Returns:
            Lista de tuplas ``(device, descrição)`` das portas candidatas,
            ordenadas por prioridade de chip (FTDI primeiro, depois CH340,
            demais por último).  Vazia se nenhuma casar.
        """
        candidates = []
        for idx, p in enumerate(list_ports.comports()):
            vid = getattr(p, "vid", None)
            pid = getattr(p, "pid", None)
            if vid is None:
                continue
            if vid in _ESP32_VID_ANY or (vid, pid) in _ESP32_VIDPID:
                # Chave de ordenação: prioridade do VID e, em empate, a ordem
                # de enumeração do sistema (idx) — estável e determinística.
                priority = _VID_PRIORITY.get(vid, 99)
                candidates.append((priority, idx, p.device, p.description or "USB-serial"))

        candidates.sort(key=lambda c: (c[0], c[1]))
        return [(device, desc) for _prio, _idx, device, desc in candidates]

    @staticmethod
    def _translate_error(line):
        """Traduz mensagens de erro do esptool para português amigável.

        Verifica se a linha corresponde a um padrão de erro conhecido e,
        caso positivo, retorna uma mensagem traduzida prefixada com ``[ERRO]``.
        Retorna ``None`` se a linha não corresponder a nenhum padrão.

        Args:
            line: Linha de texto gerada pelo esptool.

        Returns:
            Mensagem traduzida (str) ou None se não houver correspondência.
        """
        if "Failed to connect" in line:
            return (
                "[ERRO] Falha na conexão com o dispositivo.\n"
                "  → Verifique: cabo USB conectado, driver instalado "
                "(CP210x/CH340), e se nenhum outro programa está usando a porta."
            )
        if "Permission denied" in line or "Access is denied" in line:
            return (
                "[ERRO] Acesso negado à porta serial.\n"
                "  → Feche outros programas que possam estar usando a porta "
                "(Arduino IDE, PuTTY, etc.)."
            )
        if "No serial data received" in line or "wrong boot mode" in line:
            return (
                "[ERRO] Dispositivo não respondeu.\n"
                "  → Tente: pressione e segure o botão BOOT do ESP32, clique "
                "em Gravar, e solte o BOOT após 2 segundos."
            )
        if "Invalid head of packet" in line or "Timed out waiting" in line:
            return (
                "[ERRO] Comunicação instável com o dispositivo.\n"
                "  → Tente desconectar e reconectar o cabo USB."
            )
        if "A fatal error occurred" in line:
            return (
                "[ERRO] Erro fatal durante a gravação.\n"
                "  → Reconecte o dispositivo e tente novamente."
            )
        if "serial.serialutil.SerialException" in line or "could not open port" in line:
            return (
                "[ERRO] Não foi possível abrir a porta serial.\n"
                "  → Verifique se o dispositivo está conectado e se a porta "
                "correta foi selecionada."
            )
        return None

    def flash(self, port, baud, files_with_addresses,
              erase_before=True, flash_mode="dio"):
        """Grava firmware no dispositivo ESP32.

        O chip é fixo como ``esp32``.  Valida existência dos arquivos antes de
        iniciar.  Se ``erase_before`` for True, apaga a flash primeiro.

        Args:
            port: Porta serial (ex: COM3).
            baud: Baud rate para upload (ex: 921600).
            files_with_addresses: Lista de tuplas (endereço, caminho_arquivo).
            erase_before: Se True, apaga flash antes de gravar (padrão: True).
            flash_mode: Modo de flash (padrão: "dio").

        Returns:
            Código de retorno do esptool (0 = sucesso).
        """
        # Validar que os arquivos existem antes de qualquer operação
        for address, filepath in files_with_addresses:
            if not os.path.isfile(filepath):
                self._callback(f"[Erro] Arquivo não encontrado: {filepath}")
                return 1

        if erase_before:
            self._callback("--- Apagando flash ---")
            ret = self.erase_flash(port)
            if ret != 0:
                return ret
            self._callback("--- Flash apagada. Iniciando gravação ---")

        cmd = [
            sys.executable, "-m", "esptool",
            "--chip", "esp32",
            "--port", port,
            "--baud", str(baud),
            "--before", "default_reset",
            "--after", "hard_reset",
            "write-flash",
            "--flash-mode", flash_mode,
            "--flash-size", "detect",
            "-z",
        ]
        for address, filepath in files_with_addresses:
            cmd.extend([address, filepath])

        return self._run_cmd(cmd)

    def erase_flash(self, port):
        """Apaga toda a flash do dispositivo.

        O chip é fixo como ``esp32``.

        Args:
            port: Porta serial (ex: COM3).

        Returns:
            Código de retorno do esptool.
        """
        cmd = [
            sys.executable, "-m", "esptool",
            "--chip", "esp32",
            "--port", port,
            "erase-flash",
        ]
        return self._run_cmd(cmd)

    def _run_cmd(self, cmd):
        """Executa comando e envia output linha a linha para o callback.

        Quando o executável está empacotado (frozen), delega para
        ``_run_inprocess`` para evitar reentrância no bootloader PyInstaller.
        Caso contrário, usa subprocesso normal.

        Args:
            cmd: Lista de argumentos tal como montada em ``flash`` e
                 ``erase_flash`` — começa com ``[sys.executable, '-m', 'esptool', ...]``.

        Returns:
            Código de retorno inteiro (0 = sucesso).
        """
        if getattr(sys, "frozen", False):
            # Executável PyInstaller: descarta os dois primeiros tokens
            # (sys.executable e '-m') e o terceiro ('esptool') para obter
            # somente os argumentos esptool.
            esptool_args = cmd[3:]
            return self._run_inprocess(esptool_args)
        return self._run_subprocess(cmd)

    def _run_subprocess(self, cmd):
        """Executa esptool via subprocesso, capturando output linha a linha.

        Cada linha é verificada contra padrões de erro conhecidos.  Linhas
        que correspondem a um padrão são substituídas pela mensagem traduzida.
        """
        # No Windows + GUI sem console, evita janela de cmd piscando.
        popen_kwargs = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "bufsize": 1,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            process = subprocess.Popen(cmd, **popen_kwargs)
            assert process.stdout is not None
            for line in process.stdout:
                stripped = line.rstrip()
                translated = self._translate_error(stripped)
                if translated is not None:
                    self._callback(translated)
                else:
                    self._callback(stripped)
            process.wait()
            return process.returncode
        except FileNotFoundError:
            self._callback("[Erro] esptool não encontrado. Instale com: pip install esptool")
            return 1
        except OSError as exc:
            self._callback(f"[Erro] Falha ao executar esptool: {exc}")
            return 1
        except Exception as exc:  # noqa: BLE001
            self._callback(f"[Erro inesperado] {exc}")
            return 1

    def _run_inprocess(self, esptool_args):
        """Executa esptool in-process via ``esptool.main()`` (modo frozen).

        Redireciona stdout para um buffer de string e entrega cada linha ao
        callback após a chamada concluir, verificando padrões de erro antes
        de repassar ao callback.  O retorno de ``esptool.main()`` é void;
        erros são sinalizados por exceções — capturadas aqui e convertidas em
        código de retorno 1.

        Args:
            esptool_args: Lista de argumentos esptool (sem 'sys.executable',
                          '-m' nem 'esptool').

        Returns:
            0 em sucesso, 1 em falha.
        """
        try:
            import esptool  # noqa: PLC0415 — import tardio intencional
        except ImportError:
            self._callback("[Erro] esptool não encontrado no executável empacotado.")
            return 1

        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                esptool.main(esptool_args)
            returncode = 0
        except SystemExit as exc:
            # esptool.main() chama sys.exit(1) em falhas — captura o código.
            returncode = exc.code if isinstance(exc.code, int) else 1
        except Exception as exc:  # noqa: BLE001
            self._callback(f"[Erro inesperado] {exc}")
            returncode = 1

        # Entrega o output acumulado linha a linha, traduzindo erros conhecidos.
        for line in buf.getvalue().splitlines():
            stripped = line.rstrip()
            translated = self._translate_error(stripped)
            if translated is not None:
                self._callback(translated)
            else:
                self._callback(stripped)

        return returncode
