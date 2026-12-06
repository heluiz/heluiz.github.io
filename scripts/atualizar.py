#!/usr/bin/env python3
"""Busca os dados públicos de uma conta do GitHub e gera dados.json e planetario.svg.

Roda todo dia pela GitHub Action (.github/workflows/atualizar.yml). Também roda à mão:
    python scripts/atualizar.py
Com a variável GITHUB_TOKEN definida, as consultas usam o limite maior da API.
Só entram repositórios públicos.
"""
import base64
import datetime
import html
import json
import math
import os
import re
import urllib.error
import urllib.request
from xml.sax.saxutils import escape

USUARIO = os.environ.get("USUARIO_GITHUB", "heluiz")
SITE = os.environ.get("SITE_PLANETARIO", f"https://{USUARIO}.github.io")
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
FUSO = datetime.timezone(datetime.timedelta(hours=-3))  # Brasília, sem horário de verão

TIPOS = {"PushEvent": "push", "CreateEvent": "create", "PullRequestEvent": "pr", "ReleaseEvent": "release",
         "IssuesEvent": "issue", "PublicEvent": "public", "DeleteEvent": "delete", "WatchEvent": "star",
         "ForkEvent": "fork", "IssueCommentEvent": "comment", "PullRequestReviewEvent": "review",
         "PullRequestReviewCommentEvent": "review", "MemberEvent": "member", "GollumEvent": "wiki",
         "CommitCommentEvent": "comment"}


def pedir(url, aceitar="application/vnd.github+json", bruto=False, com_cabecalhos=False):
    cab = {"Accept": aceitar, "User-Agent": f"planetario-{USUARIO}", "X-GitHub-Api-Version": "2022-11-28"}
    if TOKEN and url.startswith(API):
        cab["Authorization"] = "Bearer " + TOKEN
    with urllib.request.urlopen(urllib.request.Request(url, headers=cab), timeout=40) as r:
        corpo, cabecalhos = r.read(), dict(r.headers)
    dado = corpo if bruto else json.loads(corpo.decode("utf-8"))
    return (dado, cabecalhos) if com_cabecalhos else dado


def paginas(url, maximo=5):
    itens = []
    for p in range(1, maximo + 1):
        lote = pedir(f"{url}{'&' if '?' in url else '?'}per_page=100&page={p}")
        itens += lote
        if len(lote) < 100:
            break
    return itens


def limpar_md(t):
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"(\*\*|__)(.+?)\1", r"\2", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def resumo_readme(md):
    titulo, paragrafos, atual, em_codigo = None, [], [], False
    for linha in md.splitlines():
        s = linha.strip()
        if s.startswith("```"):
            em_codigo = not em_codigo
            continue
        if em_codigo:
            continue
        quebra = (not s) or bool(re.fullmatch(r"([*_]).+\1", s)) \
            or s.startswith(("#", "![", "<img", "<p", "<div", "[![", "|", ">", "---", "===")) \
            or re.match(r"^([-*+]|\d+\.)\s", s)
        if quebra:
            if s.startswith("# ") and titulo is None:
                titulo = limpar_md(s[2:])
            if atual:
                paragrafos.append(" ".join(atual))
                atual = []
            if paragrafos:
                break
            continue
        atual.append(s)
    if atual and not paragrafos:
        paragrafos.append(" ".join(atual))
    texto = limpar_md(paragrafos[0]) if paragrafos else ""
    if len(texto) > 280:
        texto = texto[:280].rsplit(" ", 1)[0].rstrip(",;:—-") + "…"
    return titulo, texto


def ler_readme(nome):
    try:
        if TOKEN:
            md = pedir(f"{API}/repos/{USUARIO}/{nome}/readme", aceitar="application/vnd.github.raw", bruto=True)
        else:
            md = pedir(f"https://raw.githubusercontent.com/{USUARIO}/{nome}/HEAD/README.md", aceitar="text/plain", bruto=True)
        return resumo_readme(md.decode("utf-8", "replace"))
    except urllib.error.HTTPError:
        return None, ""


def contar_commits(nome):
    try:
        lista, cab = pedir(f"{API}/repos/{USUARIO}/{nome}/commits?per_page=1", com_cabecalhos=True)
    except urllib.error.HTTPError as e:
        return 0 if e.code == 409 else None  # 409: repositório vazio
    m = re.search(r'[?&]page=(\d+)>; rel="last"', cab.get("Link") or cab.get("link") or "")
    return int(m.group(1)) if m else len(lista)


def coletar():
    perfil = pedir(f"{API}/users/{USUARIO}")
    repos_api = paginas(f"{API}/users/{USUARIO}/repos?type=owner")
    repos_api = [r for r in repos_api if not r.get("private") and r["name"].lower() not in (f"{USUARIO}.github.io", USUARIO.lower())]
    eventos_api = paginas(f"{API}/users/{USUARIO}/events/public", maximo=3)
    av_url = perfil["avatar_url"] + ("&" if "?" in perfil["avatar_url"] else "?") + "s=192"
    av, av_cab = pedir(av_url, aceitar="image/*", bruto=True, com_cabecalhos=True)
    avatar = f"data:{(av_cab.get('Content-Type') or 'image/png').split(';')[0]};base64," + base64.b64encode(av).decode()

    repos = []
    for r in sorted(repos_api, key=lambda r: r["pushed_at"] or "", reverse=True):
        nome = r["name"]
        langs = pedir(f"{API}/repos/{USUARIO}/{nome}/languages")
        titulo, resumo = ler_readme(nome)
        item = {"nome": nome, "desc": r["description"] or "", "tamanho_kb": r["size"], "fork": r["fork"], "pai": None,
                "criado": r["created_at"], "push": r["pushed_at"] or r["created_at"], "homepage": r["homepage"] or "",
                "estrelas": r["stargazers_count"], "forks": r["forks_count"], "issues_abertas": r["open_issues_count"],
                "topicos": r.get("topics") or [], "licenca": (r.get("license") or {}).get("spdx_id"),
                "branch": r["default_branch"], "linguagens": sorted(([k, v] for k, v in langs.items()), key=lambda kv: -kv[1]),
                "readme_titulo": titulo, "readme_resumo": resumo, "commits": None, "prs_total": None, "prs": [], "releases": []}
        if r["fork"]:
            info = pedir(f"{API}/repos/{USUARIO}/{nome}")
            item["pai"] = (info.get("parent") or {}).get("full_name")
        else:
            item["commits"] = contar_commits(nome)
            pulls = paginas(f"{API}/repos/{USUARIO}/{nome}/pulls?state=all")
            item["prs"] = [{"n": p["number"], "titulo": p["title"], "estado": "merged" if p.get("merged_at") else p["state"],
                            "criado": p["created_at"], "fechado": p.get("merged_at") or p.get("closed_at")}
                           for p in sorted(pulls, key=lambda p: p["number"])]
            item["prs_total"] = len(item["prs"])
            rels = paginas(f"{API}/repos/{USUARIO}/{nome}/releases")
            item["releases"] = [{"tag": x["tag_name"], "nome": x["name"] or x["tag_name"], "data": x["published_at"] or x["created_at"]}
                                for x in rels if not x.get("draft")]
        repos.append(item)

    titulos = {(r["nome"], p["n"]): p["titulo"] for r in repos for p in r["prs"]}
    eventos = []
    for e in eventos_api:
        p = e.get("payload") or {}
        repo = e["repo"]["name"].split("/", 1)[-1]
        ev = {"t": e["created_at"], "tipo": TIPOS.get(e["type"], e["type"].replace("Event", "").lower()), "repo": repo}
        if e["type"] == "PushEvent":
            ev["ref"] = (p.get("ref") or "").replace("refs/heads/", "")
            ev["sha"] = (p.get("head") or "")[:7]
        elif e["type"] in ("CreateEvent", "DeleteEvent"):
            ev["ref_tipo"], ev["ref"] = p.get("ref_type"), p.get("ref")
        elif e["type"] == "PullRequestEvent":
            pr = p.get("pull_request") or {}
            n = p.get("number") or pr.get("number")
            ev.update(acao=p.get("action"), n=n, titulo=titulos.get((repo, n)) or pr.get("title"),
                      de=(pr.get("head") or {}).get("ref"), para=(pr.get("base") or {}).get("ref"))
        elif e["type"] == "ReleaseEvent":
            rel = p.get("release") or {}
            ev.update(acao=p.get("action"), tag=rel.get("tag_name"), titulo=rel.get("name"))
        elif e["type"] == "IssuesEvent":
            iss = p.get("issue") or {}
            ev.update(acao=p.get("action"), n=iss.get("number"), titulo=iss.get("title"))
        eventos.append({k: v for k, v in ev.items() if v not in (None, "")})

    return {"perfil": {"login": perfil["login"], "nome": perfil.get("name"), "bio": perfil.get("bio"), "criado": perfil["created_at"],
                       "url": perfil["html_url"], "repos_publicos": perfil["public_repos"], "seguidores": perfil["followers"],
                       "seguindo": perfil["following"], "avatar": avatar},
            "repos": repos, "eventos": eventos}


# ---------------------------------------------------------------- prévia em SVG

CORES = {"Python": "#3572A5", "TypeScript": "#3178c6", "JavaScript": "#f1e05a", "C#": "#178600", "PowerShell": "#012456",
         "HTML": "#e34c26", "CSS": "#663399", "Shell": "#89e051", "C": "#555555", "C++": "#f34b7d", "Jinja": "#a52a22",
         "Batchfile": "#C1F12E", "Dockerfile": "#384d54", "Mako": "#7e858d", "Java": "#b07219", "Swift": "#F05138",
         "Go": "#00ADD8", "Rust": "#dea584", "Kotlin": "#A97BFF", "Lua": "#000080", "Ruby": "#701516", "PHP": "#4F5D95",
         "Vue": "#41b883", "SCSS": "#c6538c", "Dart": "#00B4AB", "Jupyter Notebook": "#DA5B0B"}


def rgb(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]


def hexa(c):
    return "#" + "".join(f"{round(max(0, min(1, v)) * 255):02x}" for v in c)


def cor_ling(nome):
    c = rgb(CORES.get(nome, "#8b949e"))
    lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    if 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2] < 0.075:
        n = rgb("#a9b8cf")
        c = [a + (b - a) * 0.45 for a, b in zip(c, n)]
    return hexa(c)


def num(n, casas=0):
    s = f"{n:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def tam(b):
    return num(b / 1048576, 1) + " MB" if b >= 1048576 else num(b / 1024) + " KB"


def semente(texto):
    h = 2166136261
    for ch in texto:
        h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
    return h


def gerar_svg(d):
    proprios = sorted([r for r in d["repos"] if not r["fork"]], key=lambda r: r["push"], reverse=True)
    forks = [r for r in d["repos"] if r["fork"]]
    por_ling = {}
    for r in proprios:
        for n, b in r["linguagens"]:
            por_ling[n] = por_ling.get(n, 0) + b
    lings = sorted(por_ling.items(), key=lambda kv: -kv[1])
    total = sum(por_ling.values()) or 1
    dias = {datetime.datetime.fromisoformat(e["t"].replace("Z", "+00:00")).astimezone(FUSO).date() for e in d["eventos"]}
    gerado = datetime.datetime.fromisoformat(d["gerado"].replace("Z", "+00:00")).astimezone(FUSO)

    W, H, CX, CY, ACH = 1200, 430, 822, 238, 0.34
    # mesma geometria da página: raio pela raiz cúbica do código, órbitas encostadas pela extensão de cada planeta
    bytes_ = [sum(b for _, b in r["linguagens"]) for r in proprios]
    k = 26 / (max([b / 1024 for b in bytes_] + [1]) ** (1 / 3))
    corpos, orb_ant, ext_ant = [], 0, 0
    for i, r in enumerate(proprios):
        R = max(4.5, k * (max(bytes_[i], 512) / 1024) ** (1 / 3))
        n_rel = min(len(r["releases"]), 4)
        anel_out = R * (1.42 + 0.26 * n_rel) if n_rel else 0
        n_luas = min(r["prs_total"] or 0, 26)
        lua_in = max(R * 1.65, anel_out + 3.5)
        lua_out = lua_in + (min(15, 2 + n_luas * 0.6) if n_luas else 0)
        ext = max(R, anel_out, lua_out + 1.6 if n_luas else 0)
        orb = 26 + 22 + ext if i == 0 else orb_ant + ext_ant + ext + 11
        orb_ant, ext_ant = orb, ext
        corpos.append((r, R, orb, n_rel, bytes_[i]))
    raio_sis = orb_ant + ext_ant
    esc = 356 / raio_sis if raio_sis else 1

    agora = datetime.datetime.now(datetime.timezone.utc)
    defs, fundo, tras, frente, orbitas = [], [], [], [], []
    defs.append('<radialGradient id="ceu" cx="68%" cy="55%" r="70%"><stop offset="0" stop-color="#101a30"/><stop offset=".55" stop-color="#070b16"/><stop offset="1" stop-color="#04060c"/></radialGradient>')
    defs.append('<radialGradient id="sol" cx="42%" cy="40%" r="62%"><stop offset="0" stop-color="#fff7da"/><stop offset=".45" stop-color="#ffc65c"/><stop offset="1" stop-color="#d9601c"/></radialGradient>')
    defs.append('<radialGradient id="brilho"><stop offset="0" stop-color="#f6b84b" stop-opacity=".55"/><stop offset=".35" stop-color="#f6913b" stop-opacity=".18"/><stop offset="1" stop-color="#f6913b" stop-opacity="0"/></radialGradient>')
    defs.append('<radialGradient id="sombra" cx="35%" cy="32%" r="75%"><stop offset="0" stop-color="#fff" stop-opacity=".28"/><stop offset=".45" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".72"/></radialGradient>')
    defs.append(f'<clipPath id="atras"><rect x="0" y="0" width="{W}" height="{CY}"/></clipPath><clipPath id="adiante"><rect x="0" y="{CY}" width="{W}" height="{H - CY}"/></clipPath>')
    defs.append('<linearGradient id="cauda" x1="0" x2="1"><stop offset="0" stop-color="#9fd3ff" stop-opacity="0"/><stop offset="1" stop-color="#cfe9ff" stop-opacity=".85"/></linearGradient>')

    rnd = semente(USUARIO)
    def aleat():
        nonlocal rnd
        rnd = (rnd * 1103515245 + 12345) & 0x7FFFFFFF
        return rnd / 0x7FFFFFFF
    for j in range(170):
        x, y, rr, op = aleat() * W, aleat() * H, 0.35 + aleat() ** 3 * 1.1, 0.25 + aleat() * 0.65
        if j % 9 == 0:
            fundo.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{rr:.2f}" fill="#e9eef7" opacity="{op:.2f}"><animate attributeName="opacity" values="{op:.2f};{op * 0.25:.2f};{op:.2f}" dur="{3 + aleat() * 5:.1f}s" repeatCount="indefinite"/></circle>')
        else:
            fundo.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{rr:.2f}" fill="#e9eef7" opacity="{op:.2f}"/>')

    t0 = None
    for i, (r, R, orb, n_rel, b) in enumerate(corpos):
        rx, ry = orb * esc, orb * esc * ACH
        orbitas.append(f'<ellipse cx="{CX}" cy="{CY}" rx="{rx:.1f}" ry="{ry:.1f}" fill="none" stroke="#ece7da" stroke-opacity=".13"/>')
        # faixas: linguagem principal no equador, as outras em direção aos polos, com altura proporcional aos bytes
        langs = r["linguagens"][:5]
        resto = sum(v for _, v in r["linguagens"][5:])
        partes = [(cor_ling(n), v / (b or 1)) for n, v in langs] + ([("#8b949e", resto / (b or 1))] if resto else [])
        stops, acc = [], 0.0
        limites = []
        for cor, f in partes:
            limites.append((acc, acc + f, cor))
            acc += f
        for a0, a1, cor in reversed(limites):
            stops.append((0.5 - a1 / 2, 0.5 - a0 / 2, cor))
        for a0, a1, cor in limites:
            stops.append((0.5 + a0 / 2, 0.5 + a1 / 2, cor))
        grad = "".join(f'<stop offset="{max(0, s0):.4f}" stop-color="{c}"/><stop offset="{min(1, s1):.4f}" stop-color="{c}"/>' for s0, s1, c in stops)
        defs.append(f'<linearGradient id="f{i}" x1="0" y1="0" x2="0" y2="1">{grad}</linearGradient>')
        cor0 = cor_ling(r["linguagens"][0][0]) if r["linguagens"] else "#8b949e"
        rp = max(3.0, R * esc * 1.75)
        dias_push = (agora - datetime.datetime.fromisoformat(r["push"].replace("Z", "+00:00"))).total_seconds() / 86400
        ativ = max(0.0, min(1.0, 1 - dias_push / 21))
        corpo = []
        if ativ > 0:
            defs.append(f'<radialGradient id="h{i}"><stop offset="0" stop-color="{cor0}" stop-opacity="{0.45 * ativ + 0.1:.2f}"/><stop offset="1" stop-color="{cor0}" stop-opacity="0"/></radialGradient>')
            corpo.append(f'<circle r="{rp * 2.8:.1f}" fill="url(#h{i})"/>')
        if n_rel:
            for q in range(n_rel):
                corpo.append(f'<ellipse rx="{rp * (1.55 + q * 0.32):.1f}" ry="{rp * (0.42 + q * 0.09):.1f}" fill="none" stroke="#e8dcc0" stroke-opacity=".75" stroke-width="{max(1.0, rp * 0.16):.1f}" transform="rotate(-12)"/>')
        corpo.append(f'<circle r="{rp:.1f}" fill="url(#f{i})"/><circle r="{rp:.1f}" fill="url(#sombra)"/>')
        dur = 12 * (orb / corpos[0][2]) ** 1.5
        fase = ((i * 2.39996 + 0.5) % (2 * math.pi)) / (2 * math.pi)
        caminho = f"M{CX + rx:.1f},{CY} A{rx:.1f},{ry:.1f} 0 1,0 {CX - rx:.1f},{CY} A{rx:.1f},{ry:.1f} 0 1,0 {CX + rx:.1f},{CY}"
        mov = f'<animateMotion dur="{dur:.1f}s" begin="-{fase * dur:.1f}s" repeatCount="indefinite" path="{caminho}"/>'
        g = f'<g>{"".join(corpo)}{mov}</g>'
        tras.append(f'<g clip-path="url(#atras)">{g}</g>')
        frente.append(f'<g clip-path="url(#adiante)">{g}</g>')

    cometas = []
    for i, r in enumerate(forks):
        q, Q = 60 + i * 12, raio_sis + 24 + i * 40
        a, e = (q + Q) / 2, (Q - q) / (Q + q)
        bm, w = a * math.sqrt(1 - e * e), 2.3 + i
        pts, pos = [], []
        for s in range(97):
            E = s / 96 * 2 * math.pi
            x, y = a * (math.cos(E) - e), bm * math.sin(E)
            X, Y = x * math.cos(w) - y * math.sin(w), x * math.sin(w) + y * math.cos(w)
            pts.append((CX + X * esc, CY + Y * esc * ACH))
            pos.append(E - e * math.sin(E))
        comp = [0.0]
        for s in range(1, len(pts)):
            comp.append(comp[-1] + math.dist(pts[s], pts[s - 1]))
        caminho = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        kp = ";".join(f"{c / comp[-1]:.4f}" for c in comp)
        kt = ";".join(f"{m / (2 * math.pi):.4f}" for m in pos)
        orbitas.append(f'<path d="{caminho}" fill="none" stroke="#9fd3ff" stroke-opacity=".22" stroke-dasharray="2 5"/>')
        dur = 12 * (a / corpos[0][2]) ** 1.5 if corpos else 60
        cometas.append(f'<g><path d="M-46,-2.2 L0,-3.4 L0,3.4 L-46,2.2 Z" fill="url(#cauda)"/><circle r="3.6" fill="#e6f3ff"/>'
                       f'<animateMotion dur="{dur:.1f}s" begin="-{dur * 0.82:.1f}s" repeatCount="indefinite" rotate="auto" calcMode="linear" keyPoints="{kp}" keyTimes="{kt}" path="{caminho}"/></g>')

    sol = (f'<circle cx="{CX}" cy="{CY}" r="96" fill="url(#brilho)"><animate attributeName="r" values="92;104;92" dur="7s" repeatCount="indefinite"/></circle>'
           f'<circle cx="{CX}" cy="{CY}" r="{max(12, 26 * esc * 1.5):.1f}" fill="url(#sol)"/>')

    texto = []
    texto.append(f'<text x="48" y="96" font-family="Georgia, \'Times New Roman\', serif" font-size="46" font-weight="700" fill="#ece7da">{escape(d["perfil"]["login"])}</text>')
    texto.append('<text x="50" y="128" font-family="\'Segoe UI\', Helvetica, Arial, sans-serif" font-size="17" fill="#b6bbc6">Planetário dos repositórios no GitHub</text>')
    cifras = [(num(len(proprios)), "repositórios"), (num(len(d["eventos"])), "eventos em 90 dias"),
              (num(len(dias)), "dias com atividade"), (tam(total), "de código próprio")]
    for j, (v, rot) in enumerate(cifras):
        x, y = 50 + (j % 2) * 182, 182 + (j // 2) * 56
        texto.append(f'<text x="{x}" y="{y}" font-family="Georgia, \'Times New Roman\', serif" font-size="28" font-weight="700" fill="#ece7da">{escape(v)}</text>')
        texto.append(f'<text x="{x}" y="{y + 20}" font-family="\'Segoe UI\', Helvetica, Arial, sans-serif" font-size="13" fill="#8a91a1">{escape(rot)}</text>')
    barra_x, barra_w = 50, 340
    acc = 0.0
    for n, v in lings:
        f = v / total
        if f < 0.004:
            continue
        texto.append(f'<rect x="{barra_x + acc * barra_w:.1f}" y="286" width="{max(1.2, f * barra_w - 1.5):.1f}" height="8" rx="2" fill="{cor_ling(n)}"/>')
        acc += f
    for j, (n, v) in enumerate(lings[:4]):
        lx, ly = 50 + (j % 2) * 182, 320 + (j // 2) * 22
        texto.append(f'<circle cx="{lx + 4}" cy="{ly - 4.5}" r="4.5" fill="{cor_ling(n)}"/><text x="{lx + 16}" y="{ly}" font-family="\'Segoe UI\', Helvetica, Arial, sans-serif" font-size="14" fill="#b6bbc6">{escape(n)} <tspan fill="#8a91a1">{num(v / total * 100, 1)}%</tspan></text>')
    texto.append('<g><rect x="50" y="364" width="262" height="42" rx="21" fill="#f6b84b"/>'
                 '<text x="181" y="391" text-anchor="middle" font-family="\'Segoe UI\', Helvetica, Arial, sans-serif" font-size="16" font-weight="700" fill="#1a1205">Abrir o planetário em 3D →</text></g>')
    texto.append(f'<text x="{W - 28}" y="{H - 22}" text-anchor="end" font-family="\'Segoe UI\', Helvetica, Arial, sans-serif" font-size="13" fill="#6f7686">'
                 f'Distância do sol: último push. Tamanho: código. Faixas: linguagens. Anéis: releases. Atualizado em {gerado.day}/{gerado.month}/{gerado.year}.</text>')

    titulo = f"Planetário de {d['perfil']['login']}: {len(proprios)} repositórios em órbita"
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="{escape(titulo)}">'
            f'<title>{escape(titulo)}</title><defs>{"".join(defs)}</defs>'
            f'<rect width="{W}" height="{H}" rx="20" fill="url(#ceu)"/>{"".join(fundo)}{"".join(orbitas)}'
            f'{"".join(tras)}{sol}{"".join(frente)}{"".join(cometas)}{"".join(texto)}</svg>\n')


def main():
    destino = os.path.join(RAIZ, "dados.json")
    novo = coletar()
    gerado = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with open(destino, encoding="utf-8") as f:
            antigo = json.load(f)
        if {k: v for k, v in antigo.items() if k != "gerado"} == novo:
            gerado = antigo["gerado"]
    except (OSError, ValueError, KeyError):
        pass
    dados = {"gerado": gerado, **novo}
    with open(destino, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    with open(os.path.join(RAIZ, "planetario.svg"), "w", encoding="utf-8") as f:
        f.write(gerar_svg(dados))
    print(f"{len(dados['repos'])} repositórios, {len(dados['eventos'])} eventos, gerado em {gerado}")


if __name__ == "__main__":
    main()
