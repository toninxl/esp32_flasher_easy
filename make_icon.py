"""Gera os assets de ícone (logo.png + icon.ico) a partir da logo original.

Compõe a logo de rede da Easymine com um pequeno selo (badge) de seta de
download/atualização no canto inferior direito — símbolo que remete à ação
de atualizar o firmware do Gateway (ESP32).

Uso:
    python make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).parent
SRC = ROOT / "LogoInstale 1.png"          # logo original (fonte de verdade)
ASSETS = ROOT / "esp32_flasher" / "assets"
OUT_PNG = ASSETS / "logo.png"
OUT_ICO = ASSETS / "icon.ico"

# Supersampling para antialiasing — desenha em 4x e reduz no final.
S = 4
GREEN = (43, 156, 60, 255)   # verde do botão "Gravar Firmware"
WHITE = (255, 255, 255, 255)


def build() -> Image.Image:
    """Compõe a logo com o selo de atualização e devolve imagem 250x250 RGBA."""
    base = Image.open(SRC).convert("RGBA")
    w, h = base.size
    canvas = base.resize((w * S, h * S), Image.LANCZOS)
    draw = ImageDraw.Draw(canvas)

    # Geometria do selo (em coordenadas supersampled)
    cx = int(w * S * 0.69)
    cy = int(h * S * 0.69)
    r = int(w * S * 0.27)
    ring = int(w * S * 0.025)  # contorno branco para separar do fundo

    # Contorno branco + círculo verde
    draw.ellipse([cx - r - ring, cy - r - ring, cx + r + ring, cy + r + ring], fill=WHITE)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=GREEN)

    # Seta de download (branca): haste + cabeça + base ("bandeja")
    stem_hw = r * 0.13
    draw.rectangle(
        [cx - stem_hw, cy - r * 0.50, cx + stem_hw, cy + r * 0.02],
        fill=WHITE,
    )
    head_hw = r * 0.34
    draw.polygon(
        [
            (cx - head_hw, cy - r * 0.02),
            (cx + head_hw, cy - r * 0.02),
            (cx, cy + r * 0.45),
        ],
        fill=WHITE,
    )
    # Base/bandeja sob a seta
    draw.rectangle(
        [cx - r * 0.45, cy + r * 0.55, cx + r * 0.45, cy + r * 0.70],
        fill=WHITE,
    )

    return canvas.resize((w, h), Image.LANCZOS)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    img = build()
    img.save(OUT_PNG)
    img.save(
        OUT_ICO,
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"OK: {OUT_PNG.name} e {OUT_ICO.name} gerados em {ASSETS}")


if __name__ == "__main__":
    main()
