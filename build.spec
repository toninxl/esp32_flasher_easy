# -*- mode: python ; coding: utf-8 -*-
"""Configuração PyInstaller para gerar executável do Easymine Gateway Updater."""

import os
import importlib

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# Localizar pacote customtkinter para incluir como data
ctk_path = os.path.dirname(importlib.import_module("customtkinter").__file__)

# esptool 5.x guarda os "stub flashers" como arquivos de dados JSON em
# esptool/targets/stub_flasher/. Sem coletá-los, o .exe frozen falha com
# "Stub flasher JSON file for ESP32 not found". collect_data_files pega
# todos esses .json; collect_submodules garante os módulos dinâmicos.
esptool_datas = collect_data_files('esptool')
esptool_hiddenimports = collect_submodules('esptool')

a = Analysis(
    ['esp32_flasher/__main__.py'],
    pathex=[],
    binaries=[],
    datas=[
        (ctk_path, 'customtkinter'),
        # Assets (logo/ícone) extraídos para sys._MEIPASS/assets em runtime
        ('esp32_flasher/assets', 'assets'),
    ] + esptool_datas,
    hiddenimports=[
        'serial',
        'serial.tools',
        'serial.tools.list_ports',
        'serial.tools.list_ports_common',
        'serial.tools.list_ports_windows',
        'serial.tools.list_ports_linux',
        'serial.tools.list_ports_osx',
        'customtkinter',
    ] + esptool_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Easymine_Gateway_Updater',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon='esp32_flasher/assets/icon.ico',
)
