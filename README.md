# Easymine Gateway Updater

Aplicacao para atualizar o firmware do **Easymine Gateway** (ESP32), voltada a usuarios sem conhecimento tecnico. Versao simplificada do [ESP32 Flasher](https://github.com/toninxl/esp32_flasher), com interface grafica minimalista e importacao de firmware via ZIP.

## Funcionalidades

- **Importacao de firmware via ZIP** — selecione um .zip com os binarios e a ferramenta identifica automaticamente cada .bin
- **Chip fixo ESP32** — sem necessidade de configuracao de chip ou enderecos de memoria
- **Erros traduzidos** — mensagens de erro do esptool traduzidas para portugues com dicas de solucao, exibidas em vermelho
- **Limpeza automatica da flash** antes de cada gravacao
- **Monitor serial integrado** — abre automaticamente apos gravacao bem-sucedida
- **Deteccao automatica** de portas seriais
- **Persistencia de configuracoes** em JSON local

## Requisitos

- Python 3.8+
- Driver USB-Serial do dispositivo (CP210x, CH340, ou USB nativo)

## Instalacao

```bash
pip install -r requirements.txt
```

## Uso

```bash
python -m esp32_flasher
```

### Fluxo de gravacao

1. Selecione a **porta serial**
2. Clique em **"Importar Firmware"** e selecione o arquivo `.zip` com os binarios
   - A ferramenta extrai e identifica: `bootloader.bin`, `partitions.bin`, `boot_app0.bin` (opcional), `firmware.bin`
3. Clique em **"Gravar Firmware"**
4. O monitor serial abre automaticamente apos o flash

### Enderecos de flash (fixos para ESP32)

| Arquivo    | Endereco |
| ---------- | -------- |
| Bootloader | 0x1000   |
| Partitions | 0x8000   |
| boot_app0  | 0xe000   |
| Firmware   | 0x10000  |

## Build do Executavel

```bash
pip install pyinstaller
pyinstaller build.spec
```

O executavel e gerado em `dist/Easymine_Gateway_Updater.exe`.

## Estrutura do Projeto

```
esp32_flasher/
├── __init__.py          # Pacote
├── __main__.py          # Entry point
├── gui.py               # Interface CustomTkinter (versao simplificada)
├── flasher.py           # Wrapper do esptool (chip fixo ESP32)
└── serial_monitor.py    # Monitor serial (pyserial + thread)
```

## Licenca

MIT
