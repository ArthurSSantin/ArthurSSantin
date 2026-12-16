#!/usr/bin/env python3
"""Gera os cards SVG do perfil, todos feitos de quadradinhos de contribuição.

Uso: python generate.py
Dados: API pública do GitHub. Se uma chamada falhar, usa o último valor salvo
em data/cache.json; se não houver valor salvo, o card mostra "-".
"""
import datetime
import json
import os
import subprocess
import textwrap
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

USER = "ArthurSSantin"
ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
CACHE = ROOT / "data" / "cache.json"
PHOTO = ASSETS / "photo.png"

W = 960          # largura de todos os cards
MARGIN = 24
RX = 2           # canto dos quadradinhos

THEMES = {
    "dark": {
        "bg": "#0d1117", "border": "#30363d", "empty": "#161b22",
        "levels": ["#0e4429", "#006d32", "#26a641", "#39d353"],
        "text": "#e6edf3", "muted": "#8b949e",
    },
    "light": {
        "bg": "#ffffff", "border": "#d0d7de", "empty": "#ebedf0",
        "levels": ["#9be9a8", "#40c463", "#30a14e", "#216e39"],
        "text": "#1f2328", "muted": "#59636e",
    },
}

FONT = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"

# Fonte 5x7 em quadradinhos
GLYPHS = {
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "#####"],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "0": [".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": ["####.", "....#", "....#", ".###.", "....#", "....#", "####."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": [".###.", "#....", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."],
    "-": [".....", ".....", ".....", ".###.", ".....", ".....", "....."],
    " ": ["...", "...", "...", "...", "...", "...", "..."],
}


# ---------------------------------------------------------------- dados

def token():
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        return tok
    try:  # uso local: aproveita o login do gh, se houver
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def http_json(url, body=None, tok=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "profile-cards")
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch_user(tok):
    u = http_json(f"https://api.github.com/users/{USER}", tok=tok)
    return {k: u[k] for k in ("public_repos", "followers", "following", "avatar_url")}


def fetch_repos(tok):
    repos, page = [], 1
    while True:
        batch = http_json(f"https://api.github.com/users/{USER}/repos"
                          f"?per_page=100&type=owner&sort=full_name&page={page}", tok=tok)
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    return [{
        "name": r["name"], "description": r["description"], "language": r["language"],
        "stars": r["stargazers_count"], "forks": r["forks_count"],
        "fork": r["fork"], "url": r["html_url"],
    } for r in repos]


def fetch_contributions(tok):
    if not tok:
        raise RuntimeError("sem token: contribuições só saem pela API GraphQL")
    q = """query($login:String!){ user(login:$login){ contributionsCollection{
             totalCommitContributions
             contributionCalendar{ totalContributions
               weeks{ contributionDays{ date contributionCount contributionLevel } } } } } }"""
    data = http_json("https://api.github.com/graphql",
                     {"query": q, "variables": {"login": USER}}, tok)
    if "errors" in data:
        raise RuntimeError(data["errors"])
    cc = data["data"]["user"]["contributionsCollection"]
    cal = cc["contributionCalendar"]
    return {
        "total": cal["totalContributions"],
        "commits": cc["totalCommitContributions"],
        "weeks": [[[d["date"], d["contributionCount"], LEVELS.index(d["contributionLevel"])]
                   for d in w["contributionDays"]] for w in cal["weeks"]],
    }


LEVELS = ["NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"]


def fetch_languages(tok, repos):
    if repos is None:
        raise RuntimeError("lista de repositórios indisponível")
    total = {}
    for r in repos:
        if r["fork"]:
            continue
        langs = http_json(f"https://api.github.com/repos/{USER}/{r['name']}/languages", tok=tok)
        for lang, size in langs.items():
            total[lang] = total.get(lang, 0) + size
    return total


def load_data():
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    tok = token()
    data = {}
    for key, fn in (("user", fetch_user), ("repos", fetch_repos),
                    ("contributions", fetch_contributions),
                    ("languages", lambda t: fetch_languages(t, data.get("repos")))):
        try:
            data[key] = fn(tok)
        except Exception as exc:  # noqa: BLE001 - qualquer falha cai no cache
            print(f"aviso: {key} indisponível ({exc}); usando cache")
            data[key] = cache.get(key)
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                     encoding="utf-8")
    return data


# ---------------------------------------------------------------- svg

STYLE = f"""
.c{{animation:pop .5s cubic-bezier(.2,.9,.3,1.3) both;transform-box:fill-box;transform-origin:center}}
.t{{animation:fade .9s ease-out both}}
@keyframes pop{{from{{opacity:0;transform:scale(.2)}}to{{opacity:1;transform:scale(1)}}}}
@keyframes fade{{from{{opacity:0}}to{{opacity:1}}}}
@media (prefers-reduced-motion:reduce){{.c,.t{{animation:none}}}}
text{{font-family:{FONT}}}
"""


def svg(width, height, theme, body, title):
    t = THEMES[theme]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">\n'
            f'<title>{escape(title)}</title>\n<style>{STYLE}</style>\n'
            f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" '
            f'fill="{t["bg"]}" stroke="{t["border"]}"/>\n'
            + "\n".join(body) + "\n</svg>\n")


def rect(x, y, size, fill, delay=None):
    anim = f' class="c" style="animation-delay:{delay:.2f}s"' if delay is not None else ""
    return (f'<rect x="{x:g}" y="{y:g}" width="{size}" height="{size}" rx="{RX}" '
            f'fill="{fill}"{anim}/>')


def text(x, y, s, size, fill, delay=0.0, weight="normal", anchor="start"):
    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
            f'text-anchor="{anchor}" fill="{fill}" class="t" '
            f'style="animation-delay:{delay:.2f}s">{escape(s)}</text>')


def texture(x, y):
    """Variação determinística de tom, como no gráfico de contribuições."""
    return 3 if (x * 7 + y * 13) % 5 else 2


def text_bitmap(s):
    """Converte texto na fonte 5x7: lista de (coluna, linha) acesas e a largura."""
    on, col = [], 0
    for i, ch in enumerate(s):
        g = GLYPHS[ch]
        for r, row in enumerate(g):
            on += [(col + c, r) for c, px in enumerate(row) if px == "#"]
        col += len(g[0]) + (1 if i < len(s) - 1 else 0)
    return on, col


def grid(x0, y0, cols, rows, pitch, size, theme, lit, delay_fn):
    """Grade de quadradinhos vazios + os acesos por cima. lit: {(c, r): nível 1..4}."""
    t = THEMES[theme]
    out = [rect(x0 + c * pitch, y0 + r * pitch, size, t["empty"])
           for r in range(rows) for c in range(cols)]
    for (c, r), lvl in sorted(lit.items(), key=lambda kv: delay_fn(*kv[0])):
        out.append(rect(x0 + c * pitch, y0 + r * pitch, size,
                        t["levels"][lvl - 1], delay_fn(c, r)))
    return out


def card_title(label, theme, delay=0.0):
    t = THEMES[theme]
    out = [rect(MARGIN + i * 11, 22, 9, t["levels"][i + 1], delay + i * 0.08) for i in range(3)]
    out.append(text(MARGIN + 42, 31, label, 18, t["muted"], delay))
    return out


# ---------------------------------------------------------------- header

# Recorte e silhueta da foto, em fração do tamanho da imagem. Ajustados para a
# foto atual (avatar do GitHub); se trocar a foto, ajuste estes números.
PHOTO_CROP = (0.117, 0.156, 0.883, 0.922)
PHOTO_HEAD = (0.227, 0.234, 0.617, 0.684)               # elipse da cabeça
PHOTO_BODY = [(0.332, 0.625), (0.547, 0.625), (0.840, 0.723),
              (0.938, 1.0), (0.078, 1.0), (0.156, 0.742)]  # ombros


def photo_levels(n, theme):
    """Foto em n x n quadradinhos: 0 = fundo (vazio), 1..4 = tons de verde."""
    if not PHOTO.exists():
        return None
    from PIL import Image, ImageDraw
    gray = Image.open(PHOTO).convert("L")
    w, h = gray.size
    mask = Image.new("L", gray.size, 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse([v * s for v, s in zip(PHOTO_HEAD, (w, h, w, h))], fill=255)
    draw.polygon([(x * w, y * h) for x, y in PHOTO_BODY], fill=255)
    box = tuple(int(v * s) for v, s in zip(PHOTO_CROP, (w, h, w, h)))

    # contraste calculado só dentro da silhueta, sem o fundo
    inside = sorted(p for p, m in zip(gray.crop(box).tobytes(), mask.crop(box).tobytes()) if m)
    lo, hi = inside[len(inside) // 50], inside[-len(inside) // 50 - 1]
    small = gray.crop(box).resize((n, n), Image.LANCZOS)
    small_mask = mask.crop(box).resize((n, n), Image.BILINEAR)

    out = {}
    for r in range(n):
        for c in range(n):
            if small_mask.getpixel((c, r)) < 128:
                out[(c, r)] = 0
                continue
            v = min(1.0, max(0.0, (small.getpixel((c, r)) - lo) / max(1, hi - lo)))
            if theme == "light":  # no tema claro o verde mais forte é o mais escuro
                v = 1 - v
            out[(c, r)] = 1 + min(3, int(v * 4))
    return out


def ensure_photo(user):
    if PHOTO.exists() or not user:
        return
    try:
        with urllib.request.urlopen(user["avatar_url"] + "&s=256", timeout=30) as r:
            PHOTO.write_bytes(r.read())
    except Exception as exc:  # noqa: BLE001
        print(f"aviso: não baixei a foto ({exc}); usando placeholder")


def header(theme):
    t = THEMES[theme]
    pitch, size, n = 7, 5, 30          # foto: 30x30 quadradinhos
    px = n * pitch - (pitch - size)
    h = MARGIN * 2 + px
    body = []

    levels = photo_levels(n, theme)
    if levels is None:  # placeholder: moldura simples
        levels = {(c, r): 2 for r in range(n) for c in range(n)
                  if c in (0, n - 1) or r in (0, n - 1)}
    lit = {k: v for k, v in levels.items() if v > 0}
    body += grid(MARGIN, MARGIN, n, n, pitch, size, theme, lit,
                 lambda c, r: 0.2 + (c + r) * 0.035)

    name, width = text_bitmap("ARTHUR SANTIN")
    pitch, size = 9, 7                 # nome: letras 5x7 em quadradinhos
    nx, ny = MARGIN + px + 22, MARGIN + 12
    lit = {(c + 1, r + 1): texture(c, r) for c, r in name}
    body += grid(nx, ny, width + 2, 9, pitch, size, theme, lit,
                 lambda c, r: 0.3 + c * 0.03 + r * 0.01)

    after = 0.3 + width * 0.03 + 0.2
    body.append(text(nx, ny + 9 * pitch + 50,
                     "Engenharia de Software · UNISATC · Criciúma, SC", 21, t["text"], after))
    body.append(text(nx, ny + 9 * pitch + 88,
                     "$ estudante · 4ª fase", 18, t["muted"], after + 0.3))
    return svg(W, h, theme, body, "Arthur Santin: Engenharia de Software, UNISATC, Criciúma, SC")


# ---------------------------------------------------------------- stats

def fmt(n):
    if n is None:
        return "-"
    return f"{n // 1000}K" if n >= 10000 else str(n)


def stats(theme, data):
    t = THEMES[theme]
    user, repos, contrib = data.get("user"), data.get("repos"), data.get("contributions")
    own = [r for r in repos if not r["fork"]] if repos is not None else None
    items = [
        ("repositórios", user["public_repos"] if user else None),
        ("seguidores", user["followers"] if user else None),
        ("seguindo", user["following"] if user else None),
        ("stars", sum(r["stars"] for r in own) if own is not None else None),
        ("forks", sum(r["forks"] for r in own) if own is not None else None),
        ("contribuições (12 meses)", contrib["total"] if contrib else None),
    ]
    pitch, size, cols, rows = 10, 8, 25, 9
    tile_w, tile_h = cols * pitch - (pitch - size), rows * pitch - (pitch - size)
    gap_x = (W - 2 * MARGIN - 3 * tile_w) / 2
    top, row_h = 60, tile_h + 52
    body = card_title("stats", theme)
    alt = []
    for i, (label, value) in enumerate(items):
        x = MARGIN + (i % 3) * (tile_w + gap_x)
        y = top + (i // 3) * row_h
        s = fmt(value)
        on, _ = text_bitmap(s)
        lit = {(c + 1, r + 1): texture(c + i, r) for c, r in on}
        base = 0.3 + i * 0.25
        body += grid(x, y, cols, rows, pitch, size, theme, lit,
                     lambda c, r, b=base: b + c * 0.03 + r * 0.01)
        body.append(text(x, y + tile_h + 30, label, 19, t["muted"], base + 0.4))
        alt.append(f"{label}: {s}")
    h = top + 2 * row_h + 4
    return svg(W, h, theme, body, "Stats do GitHub: " + ", ".join(alt))


# ---------------------------------------------------------------- sobre

ABOUT = [
    "estudo Engenharia de Software na UNISATC (4ª fase)",
    "mantenho um PWA de controle de estoque em produção, com testes E2E no CI",
    "modelo regra de negócio direto no PostgreSQL (functions, triggers, views)",
    "faço um jogo de pesca 2D em Godot 4 nas horas vagas",
    "construo ferramentas pro dia a dia: lembretes pra oficina, controle de música no Windows",
    "aberto a estágio e projetos colaborativos",
]


def about(theme):
    t = THEMES[theme]
    size, line_h, pitch, cell = 19, 32, 8, 6
    tx = MARGIN + 34
    max_chars = int((W - tx - MARGIN) / (size * 0.6))
    body = card_title("git log --graph --oneline", theme)
    y, row = 72, 0
    gx = MARGIN + 8
    for i, entry in enumerate(ABOUT):
        lines = textwrap.wrap(entry, max_chars)
        delay = 0.3 + i * 0.3
        for j, line in enumerate(lines):
            body.append(text(tx, y + j * line_h, line, size, t["text"], delay + 0.1))
        rows = len(lines) * 4
        for k in range(rows if i < len(ABOUT) - 1 else 1):
            cy = y - 12 + k * pitch
            node = k == 0
            body.append(rect(gx - (2 if node else 0), cy - (2 if node else 0), cell + (4 if node else 0),
                             t["levels"][3 if node else 0], delay + k * 0.02))
        y += len(lines) * line_h + 8
    return svg(W, y - 4, theme, body, "Sobre mim: " + "; ".join(ABOUT))


# ---------------------------------------------------------------- stack

STACK = {
    "linguagens": ["JavaScript", "TypeScript", "Python", "SQL", "HTML", "CSS"],
    "frameworks e ferramentas": ["React", "Next.js", "Node.js", "Supabase", "PostgreSQL",
                                 "Git", "GitHub Actions", "Vercel"],
}


def stack(theme):
    t = THEMES[theme]
    per_row, col_w = 4, (W - 2 * MARGIN) / 4
    body = card_title("stack", theme)
    y, n = 74, 0
    for group, items in STACK.items():
        body.append(text(MARGIN, y, group, 17, t["muted"], 0.2 + n * 0.08))
        y += 34
        for i, item in enumerate(items):
            x = MARGIN + (i % per_row) * col_w
            yy = y + (i // per_row) * 38
            d = 0.3 + n * 0.08
            body += [rect(x + k * 11, yy - 14, 9, t["levels"][k + 1], d + k * 0.05) for k in range(3)]
            body.append(text(x + 42, yy, item, 20, t["text"], d + 0.1))
            n += 1
        y += ((len(items) - 1) // per_row + 1) * 38 + 18
    every = [i for items in STACK.values() for i in items]
    return svg(W, y - 10, theme, body, "Stack: " + ", ".join(every))


# ---------------------------------------------------------------- linguagens

def pct(v):
    return f"{v:.1f}".replace(".", ",") + "%"


def languages(theme, langs):
    t = THEMES[theme]
    body = card_title("linguagens nos repositórios públicos (por bytes de código)", theme)
    if not langs:
        body.append(text(MARGIN, 80, "-", 20, t["muted"]))
        return svg(W, 104, theme, body, "Linguagens: sem dados")
    total = sum(langs.values())
    ranked = sorted(langs.items(), key=lambda kv: (-kv[1], kv[0]))
    rows = [(name, size * 100 / total) for name, size in ranked[:6]]
    rest = sum(size for _, size in ranked[6:])
    if rest:
        rows.append(("outras", rest * 100 / total))
    track, pitch, size = 50, 12, 10
    bx = MARGIN + 150
    y = 66
    for i, (name, p) in enumerate(rows):
        filled = max(1, round(p * track / 100))
        d = 0.3 + i * 0.15
        body.append(text(MARGIN, y + 15, name, 18, t["text"], d))
        lit = {(c, 0): 4 if c % 4 else 3 for c in range(filled)}
        body += grid(bx, y + 1, track, 1, pitch, size, theme, lit,
                     lambda c, r, b=d: b + c * 0.02)
        body.append(text(W - MARGIN, y + 15, pct(p), 18, t["muted"], d + 0.3, anchor="end"))
        y += 34
    return svg(W, y + 10, theme, body,
               "Linguagens: " + ", ".join(f"{n} {pct(p)}" for n, p in rows))


# ---------------------------------------------------------------- contribuições

MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def streaks(days):
    counts = [c for _, c, _ in days]
    longest = run = 0
    for c in counts:
        run = run + 1 if c else 0
        longest = max(longest, run)
    current = 0
    tail = counts[:-1] if counts and counts[-1] == 0 else counts  # hoje ainda pode estar vazio
    for c in reversed(tail):
        if not c:
            break
        current += 1
    return current, longest


def contributions(theme, contrib):
    t = THEMES[theme]
    body = card_title("contribuições nos últimos 12 meses", theme)
    if not contrib:
        body.append(text(MARGIN, 80, "-", 20, t["muted"]))
        return svg(W, 104, theme, body, "Contribuições: sem dados")
    weeks = contrib["weeks"]
    x0, y0 = MARGIN + 30, 84
    pitch = min(17, (W - x0 - MARGIN + 3) // len(weeks))
    size = pitch - 3
    last_label = -9
    for wi, week in enumerate(weeks):
        month = int(week[0][0][5:7])
        prev = int(weeks[wi - 1][0][0][5:7]) if wi else None
        if month != prev and wi - last_label >= 3 and wi < len(weeks) - 2:
            body.append(text(x0 + wi * pitch, y0 - 10, MONTHS[month - 1], 14, t["muted"], 0.2))
            last_label = wi
    for r, label in ((1, "seg"), (3, "qua"), (5, "sex")):
        body.append(text(MARGIN - 2, y0 + r * pitch + size - 2, label, 12, t["muted"], 0.2))
    lit, lvl = {}, {}
    for wi, week in enumerate(weeks):
        for date, _, level in week:
            r = datetime.date.fromisoformat(date).isoweekday() % 7   # domingo = 0
            lvl[(wi, r)] = level
            if level:
                lit[(wi, r)] = level
    t_empty = [rect(x0 + c * pitch, y0 + r * pitch, size, t["empty"]) for (c, r) in sorted(lvl)]
    body += t_empty
    for (c, r), level in sorted(lit.items()):
        body.append(rect(x0 + c * pitch, y0 + r * pitch, size, t["levels"][level - 1],
                         0.3 + c * 0.03 + r * 0.01))

    days = [d for w in weeks for d in w]
    current, longest = streaks(days)
    yb = y0 + 7 * pitch + 34
    end = 0.3 + len(weeks) * 0.03
    facts = [f"{contrib['total']} contribuições", f"sequência atual: {current} dias",
             f"maior sequência: {longest} dias"]
    body.append(text(MARGIN, yb, "   ·   ".join(facts), 18, t["text"], end))
    lx = W - MARGIN - 5 * 15 - 52
    body.append(text(lx - 8, yb, "menos", 14, t["muted"], end, anchor="end"))
    for k in range(5):
        body.append(rect(lx + k * 15, yb - 12, 12, t["empty"] if k == 0 else t["levels"][k - 1], end + k * 0.05))
    body.append(text(lx + 5 * 15 + 4, yb, "mais", 14, t["muted"], end))
    return svg(W, yb + 24, theme, body, "Contribuições: " + ", ".join(facts))


# ---------------------------------------------------------------- projetos

FEATURED = [  # repo, título, frase (textos do README que o Arthur já tinha)
    ("controle-de-estoque", "Controle de Estoque de Pneus", "PWA multiempresa em produção"),
    ("A-Ultima-Fisgada", "A Última Fisgada", "jogo de pesca 2D sobre um neto, um avô e um açude"),
    ("Trabalho_BDD2", "Sistema CRM — Varejo", "a regra de negócio mora no banco"),
]


def featured(repos):
    by_name = {r["name"]: r for r in repos or []}
    return [(by_name[name], title, tagline) for name, title, tagline in FEATURED if name in by_name]


def project(theme, repo, title, tagline):
    t = THEMES[theme]
    h = 128
    seed = sum(ord(ch) * (i + 1) for i, ch in enumerate(repo["name"]))
    lit = {}
    for r in range(5):                      # ícone simétrico em quadradinhos
        for c in range(3):
            v = (seed >> (r * 3 + c)) & 3
            if v:
                lit[(c, r)] = lit[(4 - c, r)] = v + 1
    body = grid(MARGIN, 26, 5, 5, 16, 13, theme, lit, lambda c, r: 0.1 + (c + r) * 0.05)
    tx = MARGIN + 104
    body.append(text(tx, 46, title, 25, t["text"], 0.3, weight="bold"))
    body.append(text(tx, 78, tagline, 18, t["muted"], 0.45))
    meta = f"{USER}/{repo['name']}"
    body.append(text(tx, 108, meta, 15, t["muted"], 0.6))
    right = W - MARGIN
    if repo["language"]:
        body.append(rect(right - 150, 96, 12, t["levels"][3], 0.6))
        body.append(text(right - 132, 108, repo["language"], 16, t["text"], 0.6))
    body.append(text(right, 46, f"★ {repo['stars']}", 18, t["muted"], 0.6, anchor="end"))
    alt = f"Projeto {title}: {tagline}. Linguagem: {repo['language'] or '-'}. Stars: {repo['stars']}"
    return svg(W, h, theme, body, alt)


# ---------------------------------------------------------------- README

RAW = f"https://raw.githubusercontent.com/{USER}/{USER}/main/assets"
LINKEDIN = "https://www.linkedin.com/in/arthur-serafim-santin-792900358"
INSTAGRAM = "https://www.instagram.com/arthurssantin"


def picture(name, alt, href=None):
    pic = (f'<picture>\n'
           f'  <source media="(prefers-color-scheme: dark)" srcset="{RAW}/{name}-dark.svg">\n'
           f'  <source media="(prefers-color-scheme: light)" srcset="{RAW}/{name}-light.svg">\n'
           f'  <img alt="{escape(alt, {chr(34): "&quot;"})}" src="{RAW}/{name}-dark.svg" width="100%">\n'
           f'</picture>')
    return f'<a href="{href}">\n{pic}\n</a>' if href else pic


def readme(projects):
    parts = [
        picture("header", "Arthur Santin, Engenharia de Software na UNISATC, Criciúma, SC"),
        '<p align="center">\n'
        f'  <a href="{LINKEDIN}"><img src="https://img.shields.io/badge/LinkedIn-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white" alt="LinkedIn"></a>\n'
        f'  <a href="{INSTAGRAM}"><img src="https://img.shields.io/badge/Instagram-E4405F?style=for-the-badge&logo=instagram&logoColor=white" alt="Instagram"></a>\n'
        '</p>',
        picture("about", "Sobre mim: " + "; ".join(ABOUT)),
        picture("stats", "Números do meu perfil no GitHub"),
        picture("stack", "Stack: " + ", ".join(i for v in STACK.values() for i in v)),
        picture("languages", "Linguagens dos meus repositórios públicos"),
        picture("contributions", "Gráfico das minhas contribuições nos últimos 12 meses"),
    ]
    for repo, title, tagline in projects:
        parts.append(picture(f"project-{repo['name']}", f"{title}: {tagline}", repo["url"]))
    parts.append('<p align="center">\n'
                 f'  Quer conversar sobre estágio ou sobre algum desses projetos? '
                 f'<a href="{LINKEDIN}">Me chama no LinkedIn</a>.<br>\n'
                 '  <sub>Cards gerados por <code>generate.py</code> e atualizados todo dia pelo GitHub Actions.</sub>\n'
                 '</p>')
    return "\n\n".join(parts) + "\n"


# ---------------------------------------------------------------- main

def main():
    data = load_data()
    ASSETS.mkdir(exist_ok=True)
    ensure_photo(data.get("user"))
    projects = featured(data.get("repos"))
    cards = {
        "header": header,
        "about": about,
        "stats": lambda th: stats(th, data),
        "stack": stack,
        "languages": lambda th: languages(th, data.get("languages")),
        "contributions": lambda th: contributions(th, data.get("contributions")),
    }
    for repo, title, tagline in projects:
        cards[f"project-{repo['name']}"] = (
            lambda th, r=repo, ti=title, tg=tagline: project(th, r, ti, tg))
    for name, fn in cards.items():
        for theme in THEMES:
            path = ASSETS / f"{name}-{theme}.svg"
            path.write_text(fn(theme), encoding="utf-8", newline="\n")
            print("gerado", path.relative_to(ROOT))
    (ROOT / "README.md").write_text(readme(projects), encoding="utf-8", newline="\n")
    print("gerado README.md")


if __name__ == "__main__":
    main()
