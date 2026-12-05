#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Varredura do Lily Cleaner: descobre o que pode ser limpo e quais programas
foram instalados pelo usuário. Este módulo SÓ LÊ: nada aqui apaga ou
altera o sistema (quem faz isso é o limpeza.py).

Fontes usadas:
  * Lixeira: ~/.local/share/Trash e .Trash-<uid> dos discos montados em
    /media, /mnt e /run/media.
  * Cache: cada pasta de ~/.cache (padrão XDG: tudo ali pode ser recriado).
  * APT (Ubuntu, Mint, Debian): pacotes órfãos (apt-get -s autoremove),
    cache de .deb, histórico de instalações (/var/log/apt/history.log*) e a
    lista de pacotes que vieram com o sistema
    (/var/log/installer/initial-status.gz).
  * Snap: API local do snapd (/run/snapd.socket).
  * Flatpak: o próprio comando flatpak.
  * Registros do sistema: journalctl --disk-usage.
"""

from __future__ import annotations

import gzip
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Modelo
# ---------------------------------------------------------------------------

# Tipos de item da aba Limpeza
LIXEIRA = "lixeira"
CACHE = "cache"
ORFAO = "orfao"
CACHE_APT = "cache_apt"
REGISTROS = "registros"
SNAP_ANTIGO = "snap_antigo"
FLATPAK_SEM_USO = "flatpak_sem_uso"

# Tipos de item da aba Programas
PROG_APT = "prog_apt"
PROG_FLATPAK = "prog_flatpak"
PROG_SNAP = "prog_snap"


@dataclass
class Item:
    tipo: str
    nome: str
    detalhe: str
    tamanho: int                     # bytes que devem ser liberados
    grupo: str
    alvo: str = ""                   # caminho, pacote, id... (depende do tipo)
    marcado: bool = True             # vem marcado por padrão?
    precisa_root: bool = False
    local: str = "/"                 # caminho usado para saber em qual disco fica
    dica: str = ""                   # texto do tooltip
    extra: dict = field(default_factory=dict)
    # Só para programas
    ultimo_uso: float | None = None  # timestamp; None = desconhecido
    nunca_usado: bool = False
    instalado_em: float | None = None
    origem: str = ""


@dataclass
class Disco:
    ponto: str        # ponto de montagem
    nome: str         # nome amigável
    total: int
    livre: int
    dispositivo: int  # st_dev


@dataclass
class Resultado:
    limpeza: list[Item]
    programas: list[Item]
    discos: list[Disco]
    avisos: list[str]
    tem_apt: bool


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def ambiente_externo() -> dict:
    """Ambiente para rodar programas do sistema.

    Empacotado (PyInstaller/AppImage), o LD_LIBRARY_PATH aponta para as
    bibliotecas embutidas no app; programas do sistema como apt-get e
    flatpak não podem herdar isso, senão carregam a biblioteca errada.
    """
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if original:
            env["LD_LIBRARY_PATH"] = original
        else:
            env.pop("LD_LIBRARY_PATH", None)
    # Mensagens em inglês (para ler a saída), mas mantendo acentos.
    env["LC_ALL"] = "C.UTF-8"
    env["LANG"] = "C.UTF-8"
    return env


# Programas que não responderam a tempo na última varredura (viram aviso).
SEM_RESPOSTA: set[str] = set()


def rodar(cmd: list[str], entrada: str | None = None, limite: float = 25) -> str:
    """Roda um comando e devolve a saída (vazia se falhar, demorar ou não existir).

    O limite existe porque apt, flatpak e snap ficam esperando quando uma
    atualização automática está rodando: melhor avisar do que travar.
    """
    if not shutil.which(cmd[0]):
        return ""
    try:
        r = subprocess.run(cmd, input=entrada, capture_output=True, text=True,
                           timeout=limite, env=ambiente_externo())
    except subprocess.TimeoutExpired:
        SEM_RESPOSTA.add(cmd[0])
        return ""
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout + ("\n" + r.stderr if r.stderr else "")


def tamanho_de(caminho: Path) -> int:
    """Espaço em disco ocupado (como o du), sem seguir links."""
    total = 0
    try:
        st = caminho.lstat()
    except OSError:
        return 0
    total += st.st_blocks * 512
    if not caminho.is_dir() or caminho.is_symlink():
        return total
    pilha = [str(caminho)]
    while pilha:
        atual = pilha.pop()
        try:
            with os.scandir(atual) as it:
                for e in it:
                    try:
                        s = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    total += s.st_blocks * 512
                    if e.is_dir(follow_symlinks=False):
                        pilha.append(e.path)
        except OSError:
            continue
    return total


def contar_itens(pasta: Path) -> int:
    try:
        return sum(1 for _ in os.scandir(pasta))
    except OSError:
        return 0


def formatar_tamanho(n: float, preciso: bool = False) -> str:
    """1536 -> '1,5 KB' (padrão brasileiro, base 1000 como o Linux mostra).

    preciso=True mantém uma casa decimal mesmo acima de 100 (para o disco:
    '195,3 GB' -> '198,0 GB' mostra a diferença; '195 GB' -> '198 GB' esconde).
    """
    unidades = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    n = float(n)
    while n >= 1000 and i < len(unidades) - 1:
        n /= 1000
        i += 1
    if i == 0:
        return f"{int(n)} B"
    casas = 1 if preciso or n < 100 else 0
    return f"{n:.{casas}f} {unidades[i]}".replace(".", ",")


def tempo_relativo(ts: float | None, agora: float | None = None) -> str:
    if ts is None:
        return "—"
    agora = agora or time.time()
    dias = int((agora - ts) // 86400)
    if dias <= 0:
        return "hoje"
    if dias == 1:
        return "ontem"
    if dias < 30:
        return f"há {dias} dias"
    meses = dias // 30
    if meses < 12:
        return "há 1 mês" if meses == 1 else f"há {meses} meses"
    anos = dias // 365
    return "há 1 ano" if anos <= 1 else f"há {anos} anos"


def data_curta(ts: float | None) -> str:
    return time.strftime("%d/%m/%Y", time.localtime(ts)) if ts else "—"


def home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def pasta_cache() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or home() / ".cache")


def pasta_dados_xdg() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or home() / ".local" / "share")


# ---------------------------------------------------------------------------
# Discos
# ---------------------------------------------------------------------------

def discos(locais: list[str]) -> list[Disco]:
    """Um Disco para cada sistema de arquivos onde há algo a limpar."""
    vistos: dict[int, Disco] = {}
    for local in ["/", str(home())] + locais:
        p = Path(local)
        while not p.exists() and p != p.parent:
            p = p.parent
        try:
            dev = p.stat().st_dev
            uso = shutil.disk_usage(p)
        except OSError:
            continue
        if dev in vistos:
            continue
        ponto = ponto_de_montagem(p)
        if ponto == "/":
            nome = "Disco do sistema"
        elif ponto == str(home()) or str(home()).startswith(ponto + "/"):
            nome = "Pasta pessoal"
        else:
            nome = Path(ponto).name or ponto
        vistos[dev] = Disco(ponto, nome, uso.total, uso.free, dev)
    return list(vistos.values())


def ponto_de_montagem(p: Path) -> str:
    p = p.resolve()
    while not os.path.ismount(p) and p != p.parent:
        p = p.parent
    return str(p)


def dispositivo_de(local: str) -> int | None:
    p = Path(local)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return p.stat().st_dev
    except OSError:
        return None


# ---------------------------------------------------------------------------
# Lixeira
# ---------------------------------------------------------------------------

def lixeiras() -> list[tuple[str, Path]]:
    """(nome, pasta) de cada lixeira do usuário que existe."""
    achadas = [("Lixeira da pasta pessoal", pasta_dados_xdg() / "Trash")]
    uid = os.getuid()
    try:
        montagens = Path("/proc/mounts").read_text().splitlines()
    except OSError:
        montagens = []
    for linha in montagens:
        partes = linha.split()
        if len(partes) < 2:
            continue
        ponto = partes[1].replace("\\040", " ")
        if not ponto.startswith(("/media/", "/mnt/", "/run/media/")):
            continue
        for candidata in (Path(ponto) / f".Trash-{uid}", Path(ponto) / ".Trash" / str(uid)):
            if candidata.is_dir():
                achadas.append((f"Lixeira do disco {Path(ponto).name}", candidata))
    return [(n, p) for n, p in achadas if p.is_dir()]


def varrer_lixeira() -> list[Item]:
    itens = []
    for nome, pasta in lixeiras():
        tamanho = sum(tamanho_de(pasta / sub) for sub in ("files", "info", "expunged"))
        qtd = contar_itens(pasta / "files")
        if qtd == 0 and tamanho < 64 * 1024:
            continue
        itens.append(Item(
            tipo=LIXEIRA, nome=nome,
            detalhe=f"{qtd} {'item' if qtd == 1 else 'itens'} · {abreviar(pasta)}",
            tamanho=tamanho, grupo="Lixeira", alvo=str(pasta), local=str(pasta),
            dica="Arquivos que você já mandou para a lixeira. Depois de esvaziar, não dá para recuperar.",
        ))
    return itens


def abreviar(p: Path | str) -> str:
    s = str(p)
    h = str(home())
    return "~" + s[len(h):] if s == h or s.startswith(h + "/") else s


# ---------------------------------------------------------------------------
# Cache dos apps (~/.cache)
# ---------------------------------------------------------------------------

NOMES_CACHE = {
    "thumbnails": "Miniaturas de imagens e vídeos",
    "mozilla": "Firefox",
    "google-chrome": "Google Chrome",
    "chromium": "Chromium",
    "BraveSoftware": "Brave",
    "vivaldi": "Vivaldi",
    "opera": "Opera",
    "microsoft-edge": "Microsoft Edge",
    "thunderbird": "Thunderbird",
    "spotify": "Spotify",
    "pip": "pip (Python)",
    "pipx": "pipx (Python)",
    "pypoetry": "Poetry (Python)",
    "yarn": "Yarn",
    "node-gyp": "node-gyp",
    "go-build": "Go",
    "mesa_shader_cache": "Shaders da placa de vídeo",
    "mesa_shader_cache_db": "Shaders da placa de vídeo (banco)",
    "nvidia": "NVIDIA",
    "fontconfig": "Fontes",
    "gstreamer-1.0": "GStreamer (vídeo e áudio)",
    "tracker3": "Indexador de arquivos",
    "flatpak": "Flatpak",
    "JetBrains": "JetBrains (IDEs)",
    "vlc": "VLC",
    "mpv": "mpv",
    "rhythmbox": "Rhythmbox",
    "strawberry": "Strawberry",
    "evolution": "Evolution",
    "mintinstall": "Central de programas do Mint",
    "gnome-software": "GNOME Programas",
    "ibus": "Teclado (IBus)",
    "gtk-3.0": "GTK 3",
    "gtk-4.0": "GTK 4",
    "qtshadercache-x86_64-little_endian-lp64": "Shaders do Qt",
    "Microsoft": "Microsoft",
    "discord": "Discord",
    "steam": "Steam",
    "wine": "Wine",
    "winetricks": "Winetricks",
    "ms-playwright": "Navegadores do Playwright",
    "ms-playwright-go": "Navegadores do Playwright (Go)",
    "huggingface": "Modelos do Hugging Face",
    "torch": "PyTorch",
}

# Caches que dão trabalho (ou muitos GB) para baixar de novo:
# aparecem na lista, mas não vêm marcados.
CACHE_PESADO = re.compile(r"^(ms-playwright.*|huggingface|torch|lm-studio|ollama|"
                          r"whisper|JetBrains|Eclipse|electron|cypress|bazel|"
                          r"go-build|vscode-cpptools)$", re.I)

LIMITE_CACHE_PEQUENO = 1_000_000  # abaixo de 1 MB vai para "outros"


def varrer_cache() -> list[Item]:
    raiz = pasta_cache()
    if not raiz.is_dir():
        return []
    itens: list[Item] = []
    pequenos: list[str] = []
    tamanho_pequenos = 0
    try:
        entradas = sorted(os.scandir(raiz), key=lambda e: e.name.lower())
    except OSError:
        return []
    for e in entradas:
        caminho = Path(e.path)
        tam = tamanho_de(caminho)
        if tam < LIMITE_CACHE_PEQUENO:
            if tam > 0:
                pequenos.append(e.name)
                tamanho_pequenos += tam
            continue
        pesado = bool(CACHE_PESADO.match(e.name))
        nome = NOMES_CACHE.get(e.name, e.name)
        dica = "Arquivos temporários que o programa recria quando precisa."
        if pesado:
            dica = ("Não vem marcado: são coisas grandes que o programa teria "
                    "que baixar de novo (navegadores de teste, modelos, índices).")
        itens.append(Item(
            tipo=CACHE, nome=nome,
            detalhe=abreviar(caminho) + (" · baixa de novo quando precisar" if pesado else ""),
            tamanho=tam, grupo="Cache dos programas", alvo=str(caminho),
            marcado=not pesado, local=str(caminho), dica=dica,
        ))
    if pequenos:
        itens.append(Item(
            tipo=CACHE, nome=f"Outros caches pequenos ({len(pequenos)})",
            detalhe="menos de 1 MB cada", tamanho=tamanho_pequenos,
            grupo="Cache dos programas", alvo="",
            extra={"caminhos": [str(raiz / n) for n in pequenos]},
            local=str(raiz), dica=", ".join(pequenos),
        ))
    itens.sort(key=lambda i: -i.tamanho)
    return itens


# ---------------------------------------------------------------------------
# APT
# ---------------------------------------------------------------------------

NOME_PACOTE = re.compile(r"^[a-z0-9][a-z0-9+.\-]*(:[a-z0-9\-]+)?$")


def tem_apt() -> bool:
    return bool(shutil.which("apt-get") and shutil.which("dpkg-query"))


def arquitetura_nativa() -> str:
    return rodar(["dpkg", "--print-architecture"]).strip().splitlines()[0] if shutil.which("dpkg") else ""


def pacotes_instalados() -> dict[str, dict]:
    """nome -> {tamanho (bytes), resumo, prioridade, essencial}"""
    saida = rodar(["dpkg-query", "-W", "-f",
                   "${db:Status-Abbrev}\t${binary:Package}\t${Installed-Size}\t"
                   "${Priority}\t${Essential}\t${binary:Summary}\n"])
    pacotes = {}
    for linha in saida.splitlines():
        partes = linha.split("\t")
        if len(partes) < 6 or not partes[0].startswith("ii"):
            continue
        _, nome, tam, prio, essencial, resumo = partes[:6]
        pacotes[nome] = {
            "tamanho": int(tam) * 1024 if tam.isdigit() else 0,
            "resumo": resumo.strip(),
            "prioridade": prio.strip(),
            "essencial": essencial.strip() == "yes",
        }
    return pacotes


def simular_remocao(comando: list[str]) -> list[str]:
    """Pacotes que o apt-get removeria (modo simulação, -s: não altera nada)."""
    saida = rodar(["apt-get", "-s"] + comando, limite=60)
    return [m.group(1) for m in re.finditer(r"^Remv (\S+)", saida, re.M)]


def varrer_orfaos(pacotes: dict[str, dict]) -> list[Item]:
    itens = []
    for nome in simular_remocao(["autoremove"]):
        info = pacotes.get(nome) or pacotes.get(nome.split(":")[0]) or {}
        itens.append(Item(
            tipo=ORFAO, nome=nome, detalhe=info.get("resumo", ""),
            tamanho=info.get("tamanho", 0), grupo="Pacotes órfãos",
            alvo=nome, precisa_root=True, local="/usr",
            dica="Instalado só como dependência de algo que já foi removido. "
                 "Nenhum programa usa mais.",
        ))
    itens.sort(key=lambda i: -i.tamanho)
    return itens


def varrer_cache_apt() -> list[Item]:
    pasta = Path("/var/cache/apt/archives")
    if not pasta.is_dir():
        return []
    tam = 0
    qtd = 0
    for p in list(pasta.glob("*.deb")) + list(pasta.glob("partial/*")):
        try:
            tam += p.stat().st_blocks * 512
            qtd += 1
        except OSError:
            pass
    if tam < 1_000_000:
        return []
    return [Item(
        tipo=CACHE_APT, nome="Instaladores baixados pelo apt",
        detalhe=f"{qtd} arquivos .deb · /var/cache/apt/archives",
        tamanho=tam, grupo="Sistema", precisa_root=True, local=str(pasta),
        dica="Cópias dos pacotes já instalados. O apt baixa de novo se precisar.",
    )]


# ---------------------------------------------------------------------------
# Registros do sistema (journal)
# ---------------------------------------------------------------------------

MANTER_REGISTROS = 100 * 1000 * 1000  # 100 MB


def _para_bytes(numero: str, unidade: str) -> int:
    mult = {"B": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}
    return int(float(numero) * mult.get(unidade.upper()[:1], 1))


def varrer_registros() -> list[Item]:
    saida = rodar(["journalctl", "--disk-usage"])
    m = re.search(r"take up ([\d.]+)\s*([BKMGT])", saida)
    if not m:
        return []
    uso = _para_bytes(m.group(1), m.group(2))
    sobra = uso - MANTER_REGISTROS
    if sobra < 50 * 1000 * 1000:
        return []
    return [Item(
        tipo=REGISTROS, nome="Registros antigos do sistema (logs)",
        detalhe=f"ocupam {formatar_tamanho(uso)} · mantém os 100 MB mais recentes",
        tamanho=sobra, grupo="Sistema", precisa_root=True, local="/var/log/journal",
        dica="Histórico do que o sistema fez. Os registros recentes ficam; só os antigos saem. "
             "O espaço liberado é aproximado.",
    )]


# ---------------------------------------------------------------------------
# Snap
# ---------------------------------------------------------------------------

class _ConexaoUnix(http.client.HTTPConnection):
    def __init__(self, caminho: str):
        super().__init__("localhost", timeout=15)
        self._caminho = caminho

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(15)
        s.connect(self._caminho)
        self.sock = s


def snaps() -> list[dict] | None:
    """Snaps instalados (todas as revisões). None se o snapd não respondeu."""
    sock = "/run/snapd.socket"
    if not os.path.exists(sock):
        return []
    for _ in range(2):  # o snapd às vezes demora para acordar
        try:
            c = _ConexaoUnix(sock)
            c.request("GET", "/v2/snaps?select=all")
            dados = json.loads(c.getresponse().read())
            c.close()
        except (OSError, ValueError, http.client.HTTPException):
            continue  # inclui o tempo esgotado (socket.timeout é OSError)
        resultado = dados.get("result")
        if isinstance(resultado, list):
            return resultado
    return None


NOME_SNAP = re.compile(r"^[a-z0-9][a-z0-9\-]*$")


def varrer_snaps_antigos(lista: list[dict]) -> list[Item]:
    itens = []
    for s in lista:
        if s.get("status") == "active":
            continue
        nome, rev = str(s.get("name", "")), str(s.get("revision", ""))
        if not NOME_SNAP.match(nome) or not rev.isdigit():
            continue
        itens.append(Item(
            tipo=SNAP_ANTIGO, nome=f"{nome} (versão antiga)",
            detalhe=f"revisão {rev} · a versão em uso continua instalada",
            tamanho=int(s.get("installed-size") or 0), grupo="Versões antigas do Snap",
            alvo=nome, extra={"revisao": rev}, precisa_root=True,
            local="/var/lib/snapd/snaps",
            dica="O Snap guarda a versão anterior de cada programa para poder voltar "
                 "atrás numa atualização. Apagar só remove essa cópia antiga.",
        ))
    itens.sort(key=lambda i: -i.tamanho)
    return itens


# Snaps que são "peças" usadas por outros (não são programas para abrir).
SNAP_PLATAFORMA = re.compile(r"^(core\d*|bare|snapd|gnome-\d.*|kf\d.*|kde-.*|mesa-.*|gtk-common-themes|"
                             r".*-support-.*|wine-platform.*|ffmpeg-\d.*|gpu-.*|qt\d+-.*|"
                             r"gaming-graphics-.*|cups)$")


def _ultima_mexida(pasta: Path, profundidade: int = 2) -> float | None:
    """Maior mtime entre a pasta e as subpastas (até a profundidade dada)."""
    if not pasta.is_dir():
        return None
    maior = 0.0
    nivel = [pasta]
    for _ in range(profundidade + 1):
        proximo = []
        for p in nivel:
            try:
                maior = max(maior, p.stat().st_mtime)
                with os.scandir(p) as it:
                    for e in it:
                        if e.is_dir(follow_symlinks=False):
                            proximo.append(Path(e.path))
                        else:
                            try:
                                maior = max(maior, e.stat(follow_symlinks=False).st_mtime)
                            except OSError:
                                pass
            except OSError:
                continue
        nivel = proximo
    return maior or None


def _data_iso(texto: str | None) -> float | None:
    if not texto:
        return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})", texto)
    if not m:
        return None
    return time.mktime(time.strptime(m.group(0), "%Y-%m-%dT%H:%M:%S"))


def varrer_programas_snap(lista: list[dict]) -> list[Item]:
    itens = []
    for s in lista:
        nome = str(s.get("name", ""))
        if (s.get("status") != "active" or s.get("type") != "app" or not s.get("apps")
                or SNAP_PLATAFORMA.match(nome) or not NOME_SNAP.match(nome)):
            continue
        uso = _ultima_mexida(home() / "snap" / nome)
        itens.append(Item(
            tipo=PROG_SNAP, nome=s.get("title") or nome, detalhe=s.get("summary", ""),
            tamanho=int(s.get("installed-size") or 0), grupo="Snap", alvo=nome,
            marcado=False, precisa_root=True, local="/var/lib/snapd/snaps",
            ultimo_uso=uso, nunca_usado=uso is None,
            instalado_em=_data_iso(s.get("install-date")), origem="Snap",
            dica=f"snap: {nome}",
        ))
    return itens


# ---------------------------------------------------------------------------
# Flatpak
# ---------------------------------------------------------------------------

ID_FLATPAK = re.compile(r"^[A-Za-z0-9_\-]+(\.[A-Za-z0-9_\-]+)+$")


def _tamanho_flatpak(texto: str) -> int:
    m = re.match(r"([\d.,]+)[^\dkMGTB]*([kMGT]?B)", texto.strip())
    if not m:
        return 0
    n = float(m.group(1).replace(",", "."))
    return int(n * {"B": 1, "kB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}[m.group(2)])


def varrer_programas_flatpak() -> list[Item]:
    if not shutil.which("flatpak"):
        return []
    saida = rodar(["flatpak", "list", "--app", "--columns=application,name,installation,size,description"])
    itens = []
    for linha in saida.splitlines():
        partes = linha.split("\t")
        if len(partes) < 4 or not ID_FLATPAK.match(partes[0]):
            continue
        app, nome, instalacao, tam = partes[:4]
        descricao = partes[4] if len(partes) > 4 else ""
        if instalacao not in ("system", "user"):
            continue
        uso = _ultima_mexida(home() / ".var" / "app" / app)
        base = (Path("/var/lib/flatpak") if instalacao == "system"
                else pasta_dados_xdg() / "flatpak") / "app" / app
        try:
            instalado = base.stat().st_mtime
        except OSError:
            instalado = None
        itens.append(Item(
            tipo=PROG_FLATPAK, nome=nome or app, detalhe=descricao,
            tamanho=_tamanho_flatpak(tam), grupo="Flatpak", alvo=app,
            extra={"instalacao": instalacao}, marcado=False,
            precisa_root=instalacao == "system", local=str(base),
            ultimo_uso=uso, nunca_usado=uso is None, instalado_em=instalado,
            origem="Flatpak", dica=f"flatpak: {app}",
        ))
    return itens


def varrer_flatpak_sem_uso() -> list[Item]:
    """Runtimes que nenhum app usa mais. O flatpak lista e a gente responde 'n'."""
    if not shutil.which("flatpak"):
        return []
    itens = []
    for instalacao in ("system", "user"):
        saida = rodar(["flatpak", "uninstall", f"--{instalacao}", "--unused"], entrada="n\n")
        refs = re.findall(r"^\s*\d+\.\s+(\S+)\s+(\S+)", saida, re.M)
        refs = [r for r in refs if ID_FLATPAK.match(r[0])]
        if not refs:
            continue
        tamanhos = {}
        lista = rodar(["flatpak", "list", f"--{instalacao}", "--runtime",
                       "--columns=application,branch,size"])
        for linha in lista.splitlines():
            p = linha.split("\t")
            if len(p) >= 3:
                tamanhos[(p[0], p[1])] = _tamanho_flatpak(p[2])
        total = sum(tamanhos.get(r, 0) for r in refs)
        nomes = ", ".join(r[0] for r in refs)
        itens.append(Item(
            tipo=FLATPAK_SEM_USO, nome=f"Runtimes do Flatpak sem uso ({len(refs)})",
            detalhe="nenhum app instalado usa mais", tamanho=total,
            grupo="Sistema", extra={"instalacao": instalacao, "refs": refs},
            precisa_root=instalacao == "system",
            local="/var/lib/flatpak" if instalacao == "system" else str(pasta_dados_xdg() / "flatpak"),
            dica=nomes,
        ))
    return itens


# ---------------------------------------------------------------------------
# Programas instalados pelo apt
# ---------------------------------------------------------------------------

# Pacotes que nunca aparecem na lista de programas: sistema, kernel,
# bibliotecas, drivers. Remover isso é o jeito clássico de quebrar o Linux.
PACOTE_DE_SISTEMA = re.compile(
    r"^(lib.*|linux-.*|.*-dev|.*-dbg|.*-data|.*-common|.*-doc|firmware-.*|.*-firmware.*|"
    r"python3?-.*|node-.*|ruby-.*|perl-.*|php-.*|golang-.*|qml-module-.*|qt\d.*-.*|gir1\.2-.*|"
    r"fonts-.*|.*-drivers?|va-driver.*|mesa-.*|xserver-.*|xorg.*|x11-.*|"
    r"mint.*|cinnamon.*|ubuntu-.*|gnome-shell.*|kde-plasma.*|plasma-.*|"
    r"apt|apt-.*|dpkg|snapd|flatpak|software-properties-.*|systemd.*|grub.*|shim.*|"
    r"network-manager.*|pulseaudio.*|pipewire.*|wireplumber|bluez.*|cups.*|"
    r"sudo|polkit.*|policykit.*|dbus.*|openssh-.*|steam-libs.*|steam-devices|"
    r"kded\d|kio|kpackagetool\d|.*-meta|.*-desktop|.*-plugins?)$"
)


def pacotes_iniciais() -> set[str]:
    """Pacotes que vieram com a instalação do sistema (Ubuntu, Mint...)."""
    caminho = Path("/var/log/installer/initial-status.gz")
    try:
        texto = gzip.decompress(caminho.read_bytes()).decode("utf-8", "replace")
    except (OSError, EOFError, gzip.BadGzipFile):
        return set()
    iniciais = set()
    for bloco in texto.split("\n\n"):
        nome = re.search(r"^Package: (\S+)", bloco, re.M)
        if nome and re.search(r"^Status: install ok installed", bloco, re.M):
            iniciais.add(nome.group(1))
    return iniciais


def historico_apt(nativa: str) -> dict[str, dict]:
    """pacote -> {data, via} da última instalação pedida pelo usuário.

    No history.log, dependências aparecem com "automatic"; o que sobra foi
    pedido de propósito (no terminal ou na central de programas).
    """
    pasta = Path("/var/log/apt")
    def ordem(p: Path) -> int:  # history.log.5.gz é o mais antigo
        m = re.search(r"history\.log\.(\d+)", p.name)
        return int(m.group(1)) if m else 0
    # Do mais antigo para o mais novo: a instalação mais recente prevalece.
    arquivos = sorted(pasta.glob("history.log*"), key=ordem, reverse=True)
    resultado: dict[str, dict] = {}
    for arq in arquivos:
        try:
            dados = arq.read_bytes()
            if arq.suffix == ".gz":
                dados = gzip.decompress(dados)
        except (OSError, EOFError, gzip.BadGzipFile):
            continue
        for bloco in dados.decode("utf-8", "replace").split("\n\n"):
            install = re.search(r"^Install: (.*)$", bloco, re.M)
            if not install:
                continue
            data = re.search(r"^Start-Date: (\S+)\s+(\S+)", bloco, re.M)
            ts = None
            if data:
                try:
                    ts = time.mktime(time.strptime(f"{data.group(1)} {data.group(2)}", "%Y-%m-%d %H:%M:%S"))
                except ValueError:
                    ts = None
            cmd = re.search(r"^Commandline: (.*)$", bloco, re.M)
            cmd = cmd.group(1) if cmd else ""
            if re.match(r"^(\S*/)?(apt|apt-get|aptitude|nala)\s", cmd):
                via = "Terminal"
            elif cmd:
                via = "Central de programas"
            else:
                via = "Outro"
            for m in re.finditer(r"([^\s,()]+) \(([^)]*)\)", install.group(1)):
                nome, info = m.group(1), m.group(2)
                if "automatic" in info:
                    continue
                if nome.endswith(":" + nativa):
                    nome = nome[: -len(nativa) - 1]
                resultado[nome] = {"data": ts, "via": via}
    return resultado


def _arquivos_do_pacote(nome: str, nativa: str) -> list[str]:
    base = Path("/var/lib/dpkg/info")
    for candidato in (f"{nome}.list", f"{nome}:{nativa}.list"):
        try:
            return (base / candidato).read_text(errors="replace").splitlines()
        except OSError:
            continue
    return []


def _executaveis(arquivos: list[str]) -> list[str]:
    exes = []
    for a in arquivos:
        if "/bin/" in a or a.startswith(("/usr/games/", "/usr/sbin/", "/sbin/")):
            if os.path.isfile(a) and os.access(a, os.X_OK):
                exes.append(a)
    for d in arquivos:
        if d.startswith("/usr/share/applications/") and d.endswith(".desktop"):
            try:
                texto = Path(d).read_text(errors="replace")
            except OSError:
                continue
            m = re.search(r"^Exec=(\S+)", texto, re.M)
            if m:
                exe = m.group(1).strip('"')
                caminho = exe if exe.startswith("/") else shutil.which(exe)
                if caminho and os.path.isfile(caminho):
                    exes.append(caminho)
    return exes


def _tem_atime() -> bool:
    """Com noatime o sistema não guarda quando um arquivo foi aberto."""
    try:
        for linha in Path("/proc/mounts").read_text().splitlines():
            p = linha.split()
            if len(p) >= 4 and p[1] == "/":
                return "noatime" not in p[3].split(",")
    except OSError:
        pass
    return True


def varrer_programas_apt(pacotes: dict[str, dict]) -> list[Item]:
    nativa = arquitetura_nativa()
    manuais = set(rodar(["apt-mark", "showmanual"]).split())
    iniciais = pacotes_iniciais()
    historico = historico_apt(nativa)
    if iniciais:
        candidatos = (manuais - iniciais) | (set(historico) & manuais)
    else:
        candidatos = set(historico) & manuais
    atime_ok = _tem_atime()
    itens = []
    for nome in sorted(candidatos):
        info = pacotes.get(nome)
        if not info or not NOME_PACOTE.match(nome):
            continue
        if ":" in nome or PACOTE_DE_SISTEMA.match(nome):
            continue
        if info["essencial"] or info["prioridade"] in ("required", "important"):
            continue
        exes = _executaveis(_arquivos_do_pacote(nome, nativa))
        if not exes:
            continue  # sem nada para abrir: é peça de outro programa
        hist = historico.get(nome, {})
        instalado = hist.get("data")
        if instalado is None:
            for candidato in (f"{nome}.list", f"{nome}:{nativa}.list"):
                try:
                    instalado = (Path("/var/lib/dpkg/info") / candidato).stat().st_mtime
                    break
                except OSError:
                    continue
        uso = None
        nunca = False
        if atime_ok:
            tempos = []
            for e in exes:
                try:
                    tempos.append(os.stat(e).st_atime)
                except OSError:
                    pass
            if tempos:
                uso = max(tempos)
                # Ao instalar, o atime vira a hora da instalação. Se ele ainda
                # está colado nela, o programa não foi aberto depois disso
                # (o Linux só atualiza o atime uma vez por dia: relatime).
                if instalado and uso <= instalado + 86400:
                    nunca = True
        via = hist.get("via", "Outro")
        itens.append(Item(
            tipo=PROG_APT, nome=nome, detalhe=info["resumo"],
            tamanho=info["tamanho"], grupo="Pacotes do sistema (apt)", alvo=nome,
            marcado=False, precisa_root=True, local="/usr",
            ultimo_uso=uso, nunca_usado=nunca, instalado_em=instalado,
            origem=via if via != "Outro" else "apt",
            dica=f"{nome}: {info['resumo']}",
        ))
    return itens


# ---------------------------------------------------------------------------
# Tudo junto
# ---------------------------------------------------------------------------

def ordenar_programas(itens: list[Item]) -> list[Item]:
    """Menos usados primeiro: nunca abertos, depois o uso mais antigo."""
    def chave(i: Item):
        if i.nunca_usado:
            return (0, i.instalado_em or 0)
        if i.ultimo_uso is None:
            return (1, 0)
        return (2, i.ultimo_uso)
    return sorted(itens, key=chave)


def varrer(progresso=lambda texto: None) -> Resultado:
    avisos: list[str] = []
    SEM_RESPOSTA.clear()
    limpeza: list[Item] = []
    programas: list[Item] = []
    apt = tem_apt()

    progresso("Olhando a lixeira…")
    limpeza += varrer_lixeira()
    progresso("Medindo o cache dos programas…")
    limpeza += varrer_cache()

    pacotes = {}
    if apt:
        progresso("Procurando pacotes órfãos…")
        pacotes = pacotes_instalados()
        limpeza += varrer_orfaos(pacotes)
        limpeza += varrer_cache_apt()
    else:
        avisos.append("Pacotes do sistema: por enquanto só Ubuntu, Linux Mint e Debian.")

    progresso("Olhando os registros do sistema…")
    limpeza += varrer_registros()

    progresso("Conferindo Snap e Flatpak…")
    lista_snaps = snaps()
    if lista_snaps is None:
        avisos.append("O Snap não respondeu: os programas e as versões antigas do Snap ficaram de fora. "
                      "Clique em “Analisar de novo”.")
        lista_snaps = []
    limpeza += varrer_snaps_antigos(lista_snaps)
    limpeza += varrer_flatpak_sem_uso()

    progresso("Listando os programas instalados…")
    if apt:
        programas += varrer_programas_apt(pacotes)
    programas += varrer_programas_flatpak()
    programas += varrer_programas_snap(lista_snaps)
    programas = ordenar_programas(programas)

    if SEM_RESPOSTA:
        avisos.append(f"Não responderam a tempo: {', '.join(sorted(SEM_RESPOSTA))}. Talvez uma "
                      "atualização esteja rodando; parte da lista pode estar faltando. "
                      "Tente “Analisar de novo” daqui a pouco.")
    if not _tem_atime():
        avisos.append("Seu disco está com 'noatime': não dá para saber quando cada programa foi aberto.")

    locais = [i.local for i in limpeza + programas]
    return Resultado(limpeza, programas, discos(locais), avisos, apt)


def imprimir() -> None:
    """Mostra no terminal o que a análise encontrou. Não apaga nada."""
    inicio = time.time()
    r = varrer(lambda t: print("·", t))
    print(f"\n{len(r.limpeza)} itens de limpeza, {len(r.programas)} programas "
          f"({time.time() - inicio:.1f}s)\n")
    for i in r.limpeza:
        print(f"[{'x' if i.marcado else ' '}] {i.grupo:28} {formatar_tamanho(i.tamanho):>9}  {i.nome} — {i.detalhe}")
    print()
    for i in r.programas:
        uso = "nunca" if i.nunca_usado else tempo_relativo(i.ultimo_uso)
        print(f"{i.origem:22} {formatar_tamanho(i.tamanho):>9}  {uso:>12}  {data_curta(i.instalado_em)}  {i.nome}")
    for d in r.discos:
        print(f"{d.nome}: {formatar_tamanho(d.livre)} livres de {formatar_tamanho(d.total)} ({d.ponto})")
    for a in r.avisos:
        print("AVISO:", a)


if __name__ == "__main__":
    imprimir()
