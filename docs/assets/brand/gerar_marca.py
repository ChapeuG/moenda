"""Gera a identidade da Moenda (B1 + B4): duas engrenagens encaixadas e uma gota.

Uso: python gerar_marca.py <fonte Manrope variável> <pasta de saída>
"""
import math
import sys
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

FONTE, SAIDA = Path(sys.argv[1]), Path(sys.argv[2])
SAIDA.mkdir(parents=True, exist_ok=True)

FUNDO = "#0B1F24"
PRIMARIA = "#4ED8B5"
SECUNDARIA = "#239984"
NEUTRA = "#E1FFF7"

# Módulo comum: mesmo passo de dente nas duas engrenagens (9 e 6 dentes, raio 30 e 20),
# para o encaixe ser coerente. Dentes retangulares com cantos arredondados (B4).
LARG_DENTE = 10.5
ALT_DENTE = 6.5
CANTO = 2.0
FOLGA = 1.4


def f(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


def engrenagem(cx, cy, raio, dentes, fase, furo):
    meia = LARG_DENTE / 2
    d0 = math.sqrt(raio**2 - meia**2)
    topo = raio + ALT_DENTE
    partes = []
    for k in range(dentes):
        a = fase + k * 2 * math.pi / dentes
        u = (math.cos(a), math.sin(a))
        v = (-math.sin(a), math.cos(a))

        def p(r, t):
            return (cx + r * u[0] + t * v[0], cy + r * u[1] + t * v[1])

        p1 = p(d0, -meia)
        p2a, p2b = p(topo - CANTO, -meia), p(topo, -meia + CANTO)
        p3a, p3b = p(topo, meia - CANTO), p(topo - CANTO, meia)
        p4 = p(d0, meia)
        cmd = "M" if k == 0 else "A"
        if k == 0:
            partes.append(f"M{f(p1[0])} {f(p1[1])}")
        else:
            partes.append(f"A{f(raio)} {f(raio)} 0 0 1 {f(p1[0])} {f(p1[1])}")
        partes.append(f"L{f(p2a[0])} {f(p2a[1])}")
        partes.append(f"A{f(CANTO)} {f(CANTO)} 0 0 1 {f(p2b[0])} {f(p2b[1])}")
        partes.append(f"L{f(p3a[0])} {f(p3a[1])}")
        partes.append(f"A{f(CANTO)} {f(CANTO)} 0 0 1 {f(p3b[0])} {f(p3b[1])}")
        partes.append(f"L{f(p4[0])} {f(p4[1])}")
        del cmd
    a0 = fase
    u0 = (math.cos(a0), math.sin(a0))
    v0 = (-math.sin(a0), math.cos(a0))
    inicio = (cx + d0 * u0[0] - meia * v0[0], cy + d0 * u0[1] - meia * v0[1])
    partes.append(f"A{f(raio)} {f(raio)} 0 0 1 {f(inicio[0])} {f(inicio[1])}Z")
    h = furo
    partes.append(f"M{f(cx + h)} {f(cy)}a{f(h)} {f(h)} 0 1 0 {f(-2 * h)} 0a{f(h)} {f(h)} 0 1 0 {f(2 * h)} 0Z")
    return "".join(partes)


def gota(x, y_topo, escala=1.0):
    # Path da referência (eixo x=75, topo y=87), deslocado e escalado
    s = escala

    def P(px, py):
        return f"{f(x + (px - 75) * s)} {f(y_topo + (py - 87) * s)}"

    return (f"M{P(75, 87)}C{P(71, 96)} {P(65, 102)} {P(65, 108)}"
            f"A{f(10 * s)} {f(10 * s)} 0 0 0 {P(85, 108)}C{P(85, 102)} {P(79, 96)} {P(75, 87)}Z")


# ---- composição do símbolo -------------------------------------------------------------------
G1 = (53.0, 42.0, 30.0, 9)   # cx, cy, raio base, dentes
G2_RAIO, G2_DENTES = 20.0, 6
theta = math.atan2(34, 49)    # direção diagonal da referência
dist = G1[2] + ALT_DENTE + FOLGA + G2_RAIO
G2 = (G1[0] + dist * math.cos(theta), G1[1] + dist * math.sin(theta), G2_RAIO, G2_DENTES)

# Fase: a maior mostra um vão na direção da menor; a menor mostra um dente na direção da maior
fase1 = theta + math.pi / G1[3]
fase2 = theta + math.pi

# Gota: o mais à direita possível abaixo da zona de contato, com folga das duas engrenagens
def cabe(x, topo):
    pts = [(x, topo), (x - 6, topo + 13), (x + 6, topo + 13), (x - 10, topo + 21),
           (x + 10, topo + 21), (x, topo + 31)]
    for gx, gy, r, _ in (G1, G2):
        lim = r + ALT_DENTE + 3.5
        if any(math.hypot(px - gx, py - gy) < lim for px, py in pts):
            return False
    return True

contato_x = G1[0] + (G1[2] + ALT_DENTE * 0.5 + FOLGA * 0.5) * math.cos(theta)
GOTA_TOPO = 89.0
gx = contato_x
while not cabe(gx, GOTA_TOPO):
    gx -= 0.5

eng1 = engrenagem(G1[0], G1[1], G1[2], G1[3], fase1, G1[2] * 0.33)
eng2 = engrenagem(G2[0], G2[1], G2[2], G2[3], fase2, G2[2] * 0.33)
GOTA = gota(gx, GOTA_TOPO)

# Caixa do símbolo
xs_min = min(G1[0] - G1[2] - ALT_DENTE, gx - 10)
xs_max = G2[0] + G2[2] + ALT_DENTE
ys_min = G1[1] - G1[2] - ALT_DENTE
ys_max = max(G2[1] + G2[2] + ALT_DENTE, GOTA_TOPO + 31)
SYM_W, SYM_H = xs_max - xs_min, ys_max - ys_min


def simbolo(cor1, cor2, cor_gota, dx=0.0, dy=0.0, escala=1.0):
    t = f'transform="translate({f(dx)} {f(dy)}) scale({f(escala)}) translate({f(-xs_min)} {f(-ys_min)})"'
    return (f'<g {t}><path fill="{cor1}" fill-rule="evenodd" d="{eng1}"/>'
            f'<path fill="{cor2}" fill-rule="evenodd" d="{eng2}"/>'
            f'<path fill="{cor_gota}" d="{GOTA}"/></g>')


# ---- wordmark em contornos (Manrope 700) ------------------------------------------------------
fonte = instantiateVariableFont(TTFont(FONTE), {"wght": 700})
gs = fonte.getGlyphSet()
cmap = fonte.getBestCmap()
upm = fonte["head"].unitsPerEm
xh = fonte["OS/2"].sxHeight


def wordmark(texto="moenda"):
    caminhos, x = [], 0
    for ch in texto:
        nome = cmap[ord(ch)]
        pen = SVGPathPen(gs)
        gs[nome].draw(TransformPen(pen, (1, 0, 0, -1, x, 0)))
        caminhos.append(pen.getCommands())
        x += gs[nome].width
    return " ".join(caminhos), x


WM, WM_ADV = wordmark()
asc = max(fonte["OS/2"].sTypoAscender, 0)


def wm(cor, x, y_base, altura_x):
    s = altura_x / xh
    return f'<path fill="{cor}" transform="translate({f(x)} {f(y_base)}) scale({s:.5f})" d="{WM}"/>'


def svg(w, h, corpo, titulo):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {f(w)} {f(h)}" role="img" '
            f'aria-label="{titulo}"><title>{titulo}</title>{corpo}</svg>\n')


def salvar(nome, conteudo):
    (SAIDA / nome).write_text(conteudo, encoding="utf-8")


PAD = 4.0

# Ícone (fundo transparente)
iw, ih = SYM_W + 2 * PAD, SYM_H + 2 * PAD
salvar("moenda-symbol.svg", svg(iw, ih, simbolo(PRIMARIA, SECUNDARIA, NEUTRA, PAD, PAD), "Moenda"))
salvar("moenda-symbol-light.svg", svg(iw, ih, simbolo(PRIMARIA, SECUNDARIA, FUNDO, PAD, PAD), "Moenda"))
salvar("moenda-symbol-mono.svg", svg(iw, ih, simbolo(FUNDO, FUNDO, FUNDO, PAD, PAD), "Moenda"))

# Favicon: quadrado, símbolo centralizado
lado = max(SYM_W, SYM_H) + 2 * PAD
salvar("favicon.svg", svg(lado, lado, simbolo(PRIMARIA, SECUNDARIA, NEUTRA, (lado - SYM_W) / 2,
                                               (lado - SYM_H) / 2), "Moenda"))

# Horizontal: altura-x do wordmark = 44% da altura do símbolo, centrada no símbolo
altura_x = SYM_H * 0.44
esc = altura_x / xh
larg_wm = WM_ADV * esc
gap = SYM_H * 0.22
hw = PAD + SYM_W + gap + larg_wm + PAD
hh = SYM_H + 2 * PAD
base = PAD + SYM_H / 2 + altura_x / 2
for sufixo, cor_wm, cor_gota in (("dark", NEUTRA, NEUTRA), ("light", FUNDO, FUNDO)):
    corpo = simbolo(PRIMARIA, SECUNDARIA, cor_gota, PAD, PAD) + wm(cor_wm, PAD + SYM_W + gap, base, altura_x)
    salvar(f"moenda-logo-horizontal-{sufixo}.svg", svg(hw, hh, corpo, "Moenda"))
corpo = simbolo(FUNDO, FUNDO, FUNDO, PAD, PAD) + wm(FUNDO, PAD + SYM_W + gap, base, altura_x)
salvar("moenda-logo-mono.svg", svg(hw, hh, corpo, "Moenda"))

# Vertical: símbolo em cima, wordmark centralizado embaixo
alt_x_v = SYM_H * 0.22
esc_v = alt_x_v / xh
larg_v = WM_ADV * esc_v
asc_v = fonte["OS/2"].sCapHeight * esc_v
vw = max(SYM_W, larg_v) + 2 * PAD
gap_v = SYM_H * 0.16
base_v = PAD + SYM_H + gap_v + asc_v
vh = base_v + PAD + 2
for sufixo, cor_wm, cor_gota in (("dark", NEUTRA, NEUTRA), ("light", FUNDO, FUNDO)):
    corpo = (simbolo(PRIMARIA, SECUNDARIA, cor_gota, (vw - SYM_W) / 2, PAD)
             + wm(cor_wm, (vw - larg_v) / 2, base_v, alt_x_v))
    salvar(f"moenda-logo-vertical-{sufixo}.svg", svg(vw, vh, corpo, "Moenda"))

print(f"símbolo {SYM_W:.1f}x{SYM_H:.1f}; gota em x={gx:.1f} (contato x={contato_x:.1f}); "
      f"menor em ({G2[0]:.1f}, {G2[1]:.1f})")
