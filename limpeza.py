#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Execução da limpeza do Lily Cleaner.

Regras de segurança (o motivo de o app existir):
  * Arquivos: só se apaga o CONTEÚDO de uma lixeira conhecida ou uma pasta
    que esteja diretamente dentro de ~/.cache. Qualquer outro caminho é
    recusado, mesmo que venha de um item adulterado.
  * Pacotes: antes de remover, o apt simula a remoção (apt-get -s). Se a
    simulação mostrar que sairia junto algo essencial do sistema (ambiente
    gráfico, kernel, rede, o próprio apt...), a remoção é bloqueada.
  * Tudo que precisa de administrador vai num único script, rodado com
    pkexec: o sistema pede a senha uma vez só. Nomes de pacote, snap e
    flatpak são validados e escapados antes de entrar no script.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import varredura as v

# Pacotes que, se fossem removidos junto, deixariam o sistema sem interface,
# sem rede, sem atualização ou sem inicializar.
PROTEGIDO = re.compile(
    r"^(apt|dpkg|sudo|systemd|systemd-sysv|init|bash|coreutils|login|passwd|"
    r"linux-generic.*|linux-image-generic.*|linux-signed-generic.*|linux-firmware|"
    r"grub-.*|shim-signed|mint-meta-.*|mintsystem|mintupdate|mintinstall|mint-common|"
    r"ubuntu-desktop.*|ubuntu-minimal|ubuntu-standard|ubuntu-session|"
    r"cinnamon|cinnamon-core|cinnamon-session|cinnamon-desktop-environment|nemo|muffin|"
    r"gnome-shell|gnome-session|gdm3|lightdm|slick-greeter|sddm|plasma-desktop|plasma-workspace|"
    r"kubuntu-desktop|xubuntu-desktop|xfce4|xfce4-session|mate-desktop-environment.*|"
    r"xorg|xserver-xorg|xserver-xorg-core|xwayland|"
    r"network-manager|network-manager-gnome|wpasupplicant|netplan\.io|"
    r"pipewire|pipewire-pulse|wireplumber|pulseaudio|"
    r"policykit-1|pkexec|polkitd|dbus|dbus-daemon|dbus-x11|"
    r"flatpak|snapd|python3|python3-minimal|perl|perl-base|libc6|libc-bin)$"
)

CODIGO_SENHA_CANCELADA = (126, 127)


# ---------------------------------------------------------------------------
# Arquivos
# ---------------------------------------------------------------------------

class CaminhoRecusado(Exception):
    pass


def _apagar(caminho: Path) -> None:
    """Apaga arquivo, link ou pasta inteira, sem nunca seguir links."""
    if caminho.is_symlink() or not caminho.is_dir():
        caminho.unlink(missing_ok=True)
    else:
        shutil.rmtree(caminho, ignore_errors=True)
        if caminho.exists():
            # Sobrou algo (permissão): tenta liberar o que der.
            for raiz, pastas, arquivos in os.walk(caminho, topdown=False):
                for a in arquivos:
                    try:
                        os.chmod(raiz, 0o700)
                        os.unlink(os.path.join(raiz, a))
                    except OSError:
                        pass
            shutil.rmtree(caminho, ignore_errors=True)


def esvaziar_lixeira(pasta: str) -> None:
    alvo = Path(pasta)
    conhecidas = {str(p) for _, p in v.lixeiras()}
    if str(alvo) not in conhecidas:
        raise CaminhoRecusado(f"não é uma lixeira conhecida: {pasta}")
    for sub in ("files", "info", "expunged"):
        d = alvo / sub
        if d.is_symlink() or not d.is_dir():
            continue
        for e in list(d.iterdir()):
            _apagar(e)
    (alvo / "directorysizes").unlink(missing_ok=True)


def apagar_cache(caminho: str) -> None:
    raiz = v.pasta_cache().resolve()
    alvo = Path(caminho)
    if (alvo.name in ("", ".", "..") or alvo.parent.resolve() != raiz
            or not str(alvo.parent.resolve()).startswith(str(v.home().resolve()) + os.sep)):
        raise CaminhoRecusado(f"fora da pasta de cache: {caminho}")
    _apagar(alvo)


# ---------------------------------------------------------------------------
# Pacotes: simulação e trava de segurança
# ---------------------------------------------------------------------------

@dataclass
class Simulacao:
    removidos: list[str] = field(default_factory=list)   # tudo que o apt tiraria
    extras: list[str] = field(default_factory=list)      # o que não foi escolhido
    bloqueados: list[str] = field(default_factory=list)  # protegidos: impede tudo
    tamanho: int = 0


def comando_apt(itens: list[v.Item]) -> list[list[str]]:
    """Comandos apt-get (sem o 'apt-get -y') para os itens escolhidos."""
    orfaos = [i.alvo for i in itens if i.tipo == v.ORFAO and v.NOME_PACOTE.match(i.alvo)]
    progs = [i.alvo for i in itens if i.tipo == v.PROG_APT and v.NOME_PACOTE.match(i.alvo)]
    cmds = []
    if orfaos:
        cmds.append(["remove"] + orfaos)
    if progs:
        # --auto-remove: leva junto as dependências que só esses programas usavam.
        cmds.append(["remove", "--auto-remove"] + progs)
    return cmds


def simular(itens: list[v.Item], pacotes: dict[str, dict] | None = None) -> Simulacao:
    sim = Simulacao()
    cmds = comando_apt(itens)
    if not cmds:
        return sim
    pacotes = pacotes if pacotes is not None else v.pacotes_instalados()
    escolhidos = {i.alvo for i in itens if i.tipo in (v.ORFAO, v.PROG_APT)}
    vistos = []
    for cmd in cmds:
        for nome in v.simular_remocao(cmd):
            if nome not in vistos:
                vistos.append(nome)
    sim.removidos = vistos
    for nome in vistos:
        base = nome.split(":")[0]
        info = pacotes.get(nome) or pacotes.get(base) or {}
        sim.tamanho += info.get("tamanho", 0)
        if nome not in escolhidos and base not in escolhidos:
            sim.extras.append(nome)
        if (PROTEGIDO.match(base) or info.get("essencial")
                or info.get("prioridade") in ("required", "important")):
            sim.bloqueados.append(nome)
    return sim


# ---------------------------------------------------------------------------
# Script de administrador
# ---------------------------------------------------------------------------

@dataclass
class Etapa:
    descricao: str
    comando: str  # já escapado para sh


def etapas_root(itens: list[v.Item]) -> list[Etapa]:
    etapas: list[Etapa] = []
    q = shlex.quote
    tipos = {i.tipo for i in itens if i.precisa_root}

    for cmd in comando_apt([i for i in itens if i.precisa_root]):
        if cmd[1:2] == ["--auto-remove"]:
            desc = f"Removendo {len(cmd) - 2} programa(s)"
        else:
            desc = f"Removendo {len(cmd) - 1} pacote(s) órfão(s)"
        etapas.append(Etapa(desc, "apt-get -y " + " ".join(q(c) for c in cmd)))

    if v.CACHE_APT in tipos:
        etapas.append(Etapa("Apagando os instaladores baixados pelo apt", "apt-get clean"))
    if v.REGISTROS in tipos:
        etapas.append(Etapa("Apagando registros antigos do sistema",
                            "journalctl --vacuum-size=100M"))

    for i in itens:
        if not i.precisa_root:
            continue
        if i.tipo == v.SNAP_ANTIGO and v.NOME_SNAP.match(i.alvo) and str(i.extra.get("revisao", "")).isdigit():
            etapas.append(Etapa(f"Removendo versão antiga do {i.alvo}",
                                f"snap remove {q(i.alvo)} --revision={i.extra['revisao']}"))
        elif i.tipo == v.PROG_SNAP and v.NOME_SNAP.match(i.alvo):
            etapas.append(Etapa(f"Desinstalando {i.nome}", f"snap remove {q(i.alvo)}"))
        elif i.tipo == v.PROG_FLATPAK and v.ID_FLATPAK.match(i.alvo):
            etapas.append(Etapa(f"Desinstalando {i.nome}",
                                f"flatpak uninstall --system -y --noninteractive {q(i.alvo)}"))
        elif i.tipo == v.FLATPAK_SEM_USO:
            etapas.append(Etapa("Removendo runtimes do Flatpak sem uso",
                                "flatpak uninstall --system --unused -y --noninteractive"))
    return etapas


def montar_script(etapas: list[Etapa]) -> str:
    linhas = [
        "export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 LANG=C.UTF-8",
        "export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin",
    ]
    for n, e in enumerate(etapas):
        linhas.append(f"echo '@@inicio {n}'")
        linhas.append(f"{e.comando} </dev/null 2>&1")
        linhas.append(f"echo \"@@fim {n} $?\"")
    return "\n".join(linhas) + "\n"


# ---------------------------------------------------------------------------
# Execução
# ---------------------------------------------------------------------------

@dataclass
class Relatorio:
    feitos: list[str] = field(default_factory=list)
    falhas: list[str] = field(default_factory=list)
    senha_cancelada: bool = False
    saida_root: str = ""


def executar(itens: list[v.Item], progresso=lambda texto: None) -> Relatorio:
    rel = Relatorio()

    # 1. O que é do próprio usuário: não pede senha.
    for i in itens:
        if i.precisa_root:
            continue
        try:
            if i.tipo == v.LIXEIRA:
                progresso(f"Esvaziando: {i.nome}…")
                esvaziar_lixeira(i.alvo)
            elif i.tipo == v.CACHE:
                progresso(f"Apagando cache: {i.nome}…")
                for c in i.extra.get("caminhos") or [i.alvo]:
                    apagar_cache(c)
            elif i.tipo == v.FLATPAK_SEM_USO:
                progresso("Removendo runtimes do Flatpak sem uso…")
                _rodar_usuario(["flatpak", "uninstall", "--user", "--unused", "-y", "--noninteractive"])
            elif i.tipo == v.PROG_FLATPAK and v.ID_FLATPAK.match(i.alvo):
                progresso(f"Desinstalando {i.nome}…")
                _rodar_usuario(["flatpak", "uninstall", "--user", "-y", "--noninteractive", i.alvo])
            else:
                continue
            rel.feitos.append(i.nome)
        except (OSError, CaminhoRecusado, subprocess.SubprocessError) as erro:
            rel.falhas.append(f"{i.nome}: {erro}")

    # 2. O que é do sistema: uma senha só, para tudo.
    etapas = etapas_root(itens)
    if etapas:
        progresso("Esperando a senha de administrador…")
        _rodar_root(etapas, rel, progresso)
    return rel


def _rodar_usuario(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, env=v.ambiente_externo())
    if r.returncode != 0:
        raise subprocess.SubprocessError((r.stderr or r.stdout).strip().splitlines()[-1:] or "falhou")


def _rodar_root(etapas: list[Etapa], rel: Relatorio, progresso) -> None:
    if not shutil.which("pkexec"):
        rel.falhas.append("O pkexec não está instalado: não dá para pedir a senha de administrador.")
        return
    script = montar_script(etapas)
    try:
        proc = subprocess.Popen(["pkexec", "/bin/sh", "-c", script],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, env=v.ambiente_externo())
    except OSError as erro:
        rel.falhas.append(f"Não deu para pedir a senha: {erro}")
        return
    saida = []
    atual = None
    assert proc.stdout is not None
    for linha in proc.stdout:
        saida.append(linha)
        m = re.match(r"@@inicio (\d+)", linha)
        if m:
            atual = etapas[int(m.group(1))]
            progresso(atual.descricao + "…")
            continue
        m = re.match(r"@@fim (\d+) (\d+)", linha)
        if m:
            e = etapas[int(m.group(1))]
            if m.group(2) == "0":
                rel.feitos.append(e.descricao)
            else:
                ultimas = [l.strip() for l in saida[-6:-1] if l.strip() and not l.startswith("@@")]
                rel.falhas.append(f"{e.descricao}: {ultimas[-1] if ultimas else 'falhou'}")
    codigo = proc.wait()
    rel.saida_root = "".join(saida)
    if codigo in CODIGO_SENHA_CANCELADA and not any(l.startswith("@@") for l in saida):
        rel.senha_cancelada = True
