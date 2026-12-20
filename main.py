#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Lily Cleaner: limpa o Linux sem medo de quebrar nada.

Aba "Limpeza": lixeira, cache dos programas, pacotes órfãos, versões antigas
do Snap, registros antigos do sistema...
Aba "Programas": o que você instalou, do menos usado para o mais usado,
para decidir se quer desinstalar.

Nada é apagado sem confirmação. Pacotes passam por uma simulação do apt
antes; se algo essencial do sistema fosse sair junto, o app não deixa.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QSize, Qt, QThread, pyqtSignal
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QStackedWidget, QTabWidget, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

import limpeza
from apoio import URL_APOIO
import temas
import varredura as v

VERSAO = "1.0.0"
PASTA = Path(__file__).resolve().parent
PASTA_RECURSOS = Path(getattr(sys, "_MEIPASS", PASTA))


def _pasta_config() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "lily" / "cleaner"


CAMINHO_PREFERENCIAS = _pasta_config() / "preferencias.json"


def ler_preferencias() -> dict:
    try:
        dados = json.loads(CAMINHO_PREFERENCIAS.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def salvar_preferencias(prefs: dict) -> None:
    try:
        CAMINHO_PREFERENCIAS.parent.mkdir(parents=True, exist_ok=True)
        CAMINHO_PREFERENCIAS.write_text(json.dumps(prefs, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def carregar_icone() -> QIcon:
    for nome in ("lily_cleaner.png", "lily_cleaner.svg"):
        p = PASTA_RECURSOS / "icones" / nome
        if p.exists():
            return QIcon(str(p))
    return QIcon()


# ---------------------------------------------------------------------------
# Trabalho em segundo plano (a janela não trava enquanto analisa ou limpa)
# ---------------------------------------------------------------------------

class Trabalho(QThread):
    progresso = pyqtSignal(str)
    pronto = pyqtSignal(object)

    def __init__(self, funcao, *args):
        super().__init__()
        self._funcao = funcao
        self._args = args

    def run(self):
        try:
            resultado = self._funcao(*self._args, self.progresso.emit)
        except Exception as erro:  # noqa: BLE001 - mostrado ao usuário
            resultado = erro
        self.pronto.emit(resultado)


def _simular(itens, progresso):
    progresso("Conferindo com o apt o que sairia junto…")
    return limpeza.simular(itens)


# ---------------------------------------------------------------------------
# Itens da lista
# ---------------------------------------------------------------------------

PAPEL_ITEM = Qt.ItemDataRole.UserRole
PAPEL_ORDEM = Qt.ItemDataRole.UserRole + 1


class Linha(QTreeWidgetItem):
    """Linha que ordena pelo valor real (bytes, datas), não pelo texto."""

    def __lt__(self, outra):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(col, PAPEL_ORDEM), outra.data(col, PAPEL_ORDEM)
        if a is not None and b is not None:
            return a < b
        return self.text(col).lower() < outra.text(col).lower()


class PainelLista(QWidget):
    """Uma aba: 'Selecionar tudo', a lista com caixinhas e o botão grande."""

    selecao_mudou = pyqtSignal()
    acao = pyqtSignal(list)

    def __init__(self, modo: str):
        super().__init__()
        self.modo = modo
        self.setObjectName("painelLista")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._mudando = False
        self.itens: list[v.Item] = []

        self.selecionar_tudo = QCheckBox("Selecionar tudo")
        self.selecionar_tudo.setObjectName("selecionarTudo")
        self.selecionar_tudo.setTristate(True)
        self.selecionar_tudo.clicked.connect(self._alternar_tudo)
        self.resumo = QLabel()
        self.resumo.setObjectName("suave")

        topo = QHBoxLayout()
        topo.setContentsMargins(14, 12, 14, 6)
        topo.addWidget(self.selecionar_tudo)
        topo.addStretch(1)
        topo.addWidget(self.resumo)

        self.arvore = QTreeWidget()
        self.arvore.setAlternatingRowColors(True)
        self.arvore.setUniformRowHeights(True)
        self.arvore.setRootIsDecorated(modo == "limpeza")
        self.arvore.setIconSize(QSize(1, 1))
        if modo == "limpeza":
            colunas = ["Item", "Detalhe", "Tamanho"]
        else:
            colunas = ["Programa", "Descrição", "Último uso", "Instalado em", "Como foi instalado", "Tamanho"]
        self.arvore.setHeaderLabels(colunas)
        cab = self.arvore.header()
        cab.setStretchLastSection(False)
        cab.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        cab.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        cab.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.arvore.itemChanged.connect(self._item_mudou)
        if modo == "programas":
            self.arvore.setSortingEnabled(True)

        self.vazio = QLabel()
        self.vazio.setObjectName("vazio")
        self.vazio.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.vazio.setWordWrap(True)

        self.pilha = QStackedWidget()
        self.pilha.addWidget(self.arvore)
        self.pilha.addWidget(self.vazio)

        self.status = QLabel()
        self.status.setObjectName("suave")
        self.status.setWordWrap(True)
        self.botao = QPushButton()
        self.botao.setObjectName("principal")
        self.botao.setCursor(Qt.CursorShape.PointingHandCursor)
        self.botao.clicked.connect(lambda: self.acao.emit(self.marcados()))

        rodape = QHBoxLayout()
        rodape.setContentsMargins(14, 10, 14, 14)
        rodape.addWidget(self.status, 1)
        rodape.addWidget(self.botao)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(topo)
        layout.addWidget(self.pilha, 1)
        layout.addLayout(rodape)
        self.mostrar_mensagem("Analisando o sistema…")

    # -- conteúdo --------------------------------------------------------

    def mostrar_mensagem(self, texto: str):
        self.vazio.setText(texto)
        self.pilha.setCurrentWidget(self.vazio)
        self.selecionar_tudo.setEnabled(False)
        self.botao.setEnabled(False)
        self._atualizar_textos()

    def preencher(self, itens: list[v.Item]):
        self._mudando = True
        self.itens = itens
        self.arvore.setSortingEnabled(False)
        self.arvore.clear()
        if self.modo == "limpeza":
            grupos: dict[str, QTreeWidgetItem] = {}
            for item in itens:
                pai = grupos.get(item.grupo)
                if pai is None:
                    pai = QTreeWidgetItem(self.arvore, [item.grupo, "", ""])
                    f = pai.font(0)
                    f.setBold(True)
                    for c in range(3):
                        pai.setFont(c, f)
                    pai.setFlags(pai.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                    pai.setFirstColumnSpanned(False)
                    grupos[item.grupo] = pai
                linha = Linha(pai, [item.nome, item.detalhe, v.formatar_tamanho(item.tamanho)])
                self._configurar_linha(linha, item, coluna_tamanho=2)
            for pai in grupos.values():
                total = sum(pai.child(i).data(0, PAPEL_ITEM).tamanho for i in range(pai.childCount()))
                pai.setText(2, v.formatar_tamanho(total))
                pai.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                pai.setExpanded(True)
        else:
            agora = time.time()
            for item in itens:
                if item.nunca_usado:
                    uso = "sem uso desde a instalação"
                    ordem_uso = -1.0
                elif item.ultimo_uso is None:
                    uso = "—"
                    ordem_uso = 0.0
                else:
                    uso = v.tempo_relativo(item.ultimo_uso, agora)
                    ordem_uso = item.ultimo_uso
                linha = Linha(self.arvore, [item.nome, item.detalhe, uso,
                                            v.data_curta(item.instalado_em), item.origem,
                                            v.formatar_tamanho(item.tamanho)])
                linha.setData(2, PAPEL_ORDEM, ordem_uso)
                linha.setData(3, PAPEL_ORDEM, item.instalado_em or 0.0)
                linha.setToolTip(2, "Quando o programa foi aberto pela última vez (precisão de um dia).")
                if item.tipo == v.PROG_APT:
                    linha.setToolTip(5, "Tamanho do pacote. Na confirmação aparece o total, contando "
                                        "as dependências que saem junto.")
                self._configurar_linha(linha, item, coluna_tamanho=5)
            self.arvore.setSortingEnabled(True)
            self.arvore.sortByColumn(2, Qt.SortOrder.AscendingOrder)

        self._ajustar_colunas()
        self._mudando = False
        if itens:
            self.pilha.setCurrentWidget(self.arvore)
            self.selecionar_tudo.setEnabled(True)
        else:
            self.vazio.setText("Tudo limpo por aqui. ✓" if self.modo == "limpeza"
                               else "Nenhum programa instalado por você foi encontrado.")
            self.pilha.setCurrentWidget(self.vazio)
            self.selecionar_tudo.setEnabled(False)
        self._atualizar_textos()

    def _configurar_linha(self, linha: QTreeWidgetItem, item: v.Item, coluna_tamanho: int):
        linha.setData(0, PAPEL_ITEM, item)
        linha.setFlags(linha.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        linha.setCheckState(0, Qt.CheckState.Checked if item.marcado else Qt.CheckState.Unchecked)
        linha.setData(coluna_tamanho, PAPEL_ORDEM, item.tamanho)
        linha.setTextAlignment(coluna_tamanho, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if item.dica:
            for c in range(self.arvore.columnCount()):
                if not linha.toolTip(c):
                    linha.setToolTip(c, item.dica)

    def _ajustar_colunas(self):
        cab = self.arvore.header()
        for c in range(self.arvore.columnCount()):
            if c == 1:
                continue
            self.arvore.resizeColumnToContents(c)
            largura = cab.sectionSize(c) + 18
            cab.resizeSection(c, min(largura, 300 if c == 0 else 220))

    # -- seleção ---------------------------------------------------------

    def linhas(self) -> list[QTreeWidgetItem]:
        resultado = []
        for i in range(self.arvore.topLevelItemCount()):
            topo = self.arvore.topLevelItem(i)
            if topo.childCount():
                resultado += [topo.child(j) for j in range(topo.childCount())]
            elif topo.data(0, PAPEL_ITEM) is not None:
                resultado.append(topo)
        return resultado

    def marcados(self) -> list[v.Item]:
        return [l.data(0, PAPEL_ITEM) for l in self.linhas()
                if l.checkState(0) == Qt.CheckState.Checked]

    def _alternar_tudo(self):
        linhas = self.linhas()
        todos = all(l.checkState(0) == Qt.CheckState.Checked for l in linhas)
        estado = Qt.CheckState.Unchecked if todos else Qt.CheckState.Checked
        self._mudando = True
        for l in linhas:
            l.setCheckState(0, estado)
        self._mudando = False
        self._atualizar_textos()

    def _item_mudou(self, *_):
        if not self._mudando:
            self._atualizar_textos()

    def _atualizar_textos(self):
        linhas = self.linhas() if self.pilha.currentWidget() is self.arvore else []
        marcados = self.marcados() if linhas else []
        total = sum(i.tamanho for i in marcados)

        self.selecionar_tudo.blockSignals(True)
        if not linhas or not marcados:
            self.selecionar_tudo.setCheckState(Qt.CheckState.Unchecked)
        elif len(marcados) == len(linhas):
            self.selecionar_tudo.setCheckState(Qt.CheckState.Checked)
        else:
            self.selecionar_tudo.setCheckState(Qt.CheckState.PartiallyChecked)
        self.selecionar_tudo.blockSignals(False)

        if self.modo == "limpeza":
            self.resumo.setText(f"{len(marcados)} de {len(linhas)} itens · {v.formatar_tamanho(total)}"
                                if linhas else "")
            self.botao.setText(f"Limpar {v.formatar_tamanho(total)} agora" if marcados else "Limpar agora")
        else:
            self.resumo.setText(f"{len(marcados)} de {len(linhas)} programas" if linhas else "")
            if marcados:
                n = len(marcados)
                self.botao.setText(f"Desinstalar {n} programa{'s' if n > 1 else ''} · {v.formatar_tamanho(total)}")
            else:
                self.botao.setText("Desinstalar selecionados")
        self.botao.setEnabled(bool(marcados))
        self.selecao_mudou.emit()


# ---------------------------------------------------------------------------
# Painel de disco: "antes e depois"
# ---------------------------------------------------------------------------

class PainelDisco(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("painelDisco")
        self.grade = QGridLayout(self)
        self.grade.setContentsMargins(16, 12, 16, 12)
        self.grade.setHorizontalSpacing(14)
        self.grade.setVerticalSpacing(8)
        self.grade.setColumnStretch(1, 1)
        self.linhas: dict[int, tuple] = {}

    def mostrar(self, discos: list[v.Disco], ganhos: dict[int, int]):
        # Reaproveita as linhas existentes: nada de recriar widgets a cada clique.
        atuais = {d.dispositivo for d in discos}
        for dev in list(self.linhas):
            if dev not in atuais:
                for w in self.linhas.pop(dev):
                    self.grade.removeWidget(w)
                    w.deleteLater()
        for d in discos:
            if d.dispositivo not in self.linhas:
                nome, barra, numeros, depois = QLabel(), QProgressBar(), QLabel(), QLabel()
                nome.setObjectName("discoNome")
                barra.setRange(0, 1000)
                barra.setTextVisible(False)
                numeros.setObjectName("discoNumeros")
                depois.setObjectName("discoDepois")
                depois.setMinimumWidth(250)
                linha = len(self.linhas)
                for coluna, w in enumerate((nome, barra, numeros, depois)):
                    self.grade.addWidget(w, linha, coluna)
                self.linhas[d.dispositivo] = (nome, barra, numeros, depois)
            nome, barra, numeros, depois = self.linhas[d.dispositivo]
            nome.setText(f"{d.nome}  <span style='font-weight:400'>({d.ponto})</span>")
            barra.setValue(int(1000 * (d.total - d.livre) / d.total) if d.total else 0)
            numeros.setText(f"{v.formatar_tamanho(d.livre, True)} livres de {v.formatar_tamanho(d.total)}")
            ganho = ganhos.get(d.dispositivo, 0)
            depois.setText(f"→ {v.formatar_tamanho(d.livre + ganho, True)} livres depois (+{v.formatar_tamanho(ganho)})"
                          if ganho > 0 else "")


# ---------------------------------------------------------------------------
# Confirmação
# ---------------------------------------------------------------------------

class Confirmacao(QDialog):
    def __init__(self, pai, itens: list[v.Item], sim: limpeza.Simulacao | None, modo: str):
        super().__init__(pai)
        self.setWindowTitle("Confirmar")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        total = sum(i.tamanho for i in itens)
        if sim and sim.removidos:
            # O apt sabe o tamanho real (com as dependências que saem junto).
            nao_apt = sum(i.tamanho for i in itens if i.tipo not in (v.ORFAO, v.PROG_APT))
            total = nao_apt + sim.tamanho

        bloqueado = bool(sim and sim.bloqueados)
        titulo = QLabel("Não é seguro continuar" if bloqueado else
                        ("Limpar estes itens?" if modo == "limpeza" else "Desinstalar estes programas?"))
        titulo.setObjectName("titulo")
        layout.addWidget(titulo)

        linhas = [f"• {i.nome}  ({v.formatar_tamanho(i.tamanho)})" for i in itens]
        if sim and sim.extras:
            linhas.append("")
            linhas.append("Junto, o apt também removeria:")
            linhas += [f"  – {n}" for n in sim.extras]
        caixa = QPlainTextEdit("\n".join(linhas))
        caixa.setReadOnly(True)
        caixa.setMinimumHeight(min(80 + 18 * len(linhas), 300))
        layout.addWidget(caixa)

        avisos = []
        if bloqueado:
            avisos.append("<b>Isso removeria partes essenciais do sistema:</b> "
                          + ", ".join(sim.bloqueados)
                          + ".<br>Por segurança, o Lily Cleaner não faz essa remoção. "
                            "Desmarque o que puxa esses pacotes e tente de novo.")
        else:
            avisos.append(f"Espaço liberado: <b>{v.formatar_tamanho(total)}</b>.")
            if any(i.tipo == v.LIXEIRA for i in itens):
                avisos.append("Os arquivos da lixeira não poderão ser recuperados.")
            if any(i.precisa_root for i in itens):
                avisos.append("O sistema vai pedir a sua senha uma vez.")
        texto = QLabel("<br>".join(avisos))
        texto.setWordWrap(True)
        texto.setObjectName("aviso")
        layout.addWidget(texto)

        botoes = QHBoxLayout()
        botoes.addStretch(1)
        cancelar = QPushButton("Fechar" if bloqueado else "Cancelar")
        cancelar.clicked.connect(self.reject)
        botoes.addWidget(cancelar)
        if not bloqueado:
            ok = QPushButton("Limpar agora" if modo == "limpeza" else "Desinstalar")
            ok.setObjectName("principal")
            ok.clicked.connect(self.accept)
            botoes.addWidget(ok)
            cancelar.setDefault(True)
        layout.addLayout(botoes)


# ---------------------------------------------------------------------------
# Janela principal
# ---------------------------------------------------------------------------

class Janela(QMainWindow):
    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.prefs = ler_preferencias()
        self.trabalho: Trabalho | None = None
        self.resultado: v.Resultado | None = None
        self.livre_antes: dict[int, int] | None = None
        self.relatorio: limpeza.Relatorio | None = None
        self._dispositivos: dict[str, int | None] = {}
        self._pasta_imagens = tempfile.TemporaryDirectory(prefix="lily-cleaner-")

        self.setWindowTitle("Lily Cleaner")
        self.setWindowIcon(carregar_icone())
        self.resize(*self.prefs.get("tamanho", [1000, 700]))
        self.setMinimumSize(760, 520)

        # Cabeçalho
        logo = QLabel()
        logo.setPixmap(carregar_icone().pixmap(40, 40))
        titulo = QLabel("Lily Cleaner")
        titulo.setObjectName("titulo")
        subtitulo = QLabel("Limpe o sistema sem medo de quebrar nada")
        subtitulo.setObjectName("subtitulo")
        textos = QVBoxLayout()
        textos.setSpacing(0)
        textos.addWidget(titulo)
        textos.addWidget(subtitulo)

        self.tema = QComboBox()
        self.tema.addItem("Tema do sistema", "sistema")
        self.tema.addItem("Claro", "claro")
        self.tema.addItem("Escuro", "escuro")
        self.tema.setCurrentIndex(max(0, self.tema.findData(self.prefs.get("tema", "sistema"))))
        self.tema.currentIndexChanged.connect(self._trocar_tema)
        self.reanalisar = QPushButton("Analisar de novo")
        self.reanalisar.clicked.connect(self.analisar)

        cabecalho = QHBoxLayout()
        cabecalho.setSpacing(12)
        cabecalho.addWidget(logo)
        cabecalho.addLayout(textos)
        cabecalho.addStretch(1)
        cabecalho.addWidget(self.tema)
        cabecalho.addWidget(self.reanalisar)

        self.disco = PainelDisco()
        self.banner = QLabel()
        self.banner.setObjectName("resultado")
        self.banner.setWordWrap(True)
        self.banner.setOpenExternalLinks(True)  # o link de apoio abre no navegador
        self.banner.hide()
        self.avisos = QLabel()
        self.avisos.setObjectName("aviso")
        self.avisos.setWordWrap(True)
        self.avisos.hide()

        self.limpeza = PainelLista("limpeza")
        self.programas = PainelLista("programas")
        self.abas = QTabWidget()
        self.abas.addTab(self.limpeza, "Limpeza")
        self.abas.addTab(self.programas, "Programas")
        self.abas.currentChanged.connect(self._atualizar_disco)
        for painel in (self.limpeza, self.programas):
            painel.selecao_mudou.connect(self._atualizar_disco)
            painel.acao.connect(self._pedir_confirmacao)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addLayout(cabecalho)
        layout.addWidget(self.disco)
        layout.addWidget(self.banner)
        layout.addWidget(self.avisos)
        layout.addWidget(self.abas, 1)
        self.setCentralWidget(central)

        self.aplicar_tema()
        self.analisar()

    # -- tema ------------------------------------------------------------

    def _nome_tema(self) -> str:
        escolha = self.tema.currentData()
        if escolha in ("claro", "escuro"):
            return escolha
        return "escuro" if temas.sistema_escuro(self.app) else "claro"

    def _imagens_caixinha(self, nome: str) -> tuple[str, str]:
        """Desenha o ✓ e o – das caixinhas (PNG, para não depender do QtSvg)."""
        cor = QColor(temas.PALETAS[nome]["destaque_texto"])
        meio_cor = QColor(temas.PALETAS[nome]["destaque"])
        pasta = Path(self._pasta_imagens.name)
        caminhos = []
        for tipo, c in (("marca", cor), ("meio", meio_cor)):
            pix = QPixmap(32, 32)
            pix.fill(Qt.GlobalColor.transparent)
            p = QPainter(pix)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            caneta = QPen(c, 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(caneta)
            if tipo == "marca":
                p.drawPolyline(QPolygonF([QPointF(8, 17), QPointF(14, 23), QPointF(25, 10)]))
            else:
                p.drawLine(9, 16, 23, 16)
            p.end()
            arquivo = pasta / f"{tipo}-{nome}.png"
            pix.save(str(arquivo))
            caminhos.append(arquivo.as_posix())
        return caminhos[0], caminhos[1]

    def aplicar_tema(self):
        nome = self._nome_tema()
        marca, meio = self._imagens_caixinha(nome)
        self.app.setPalette(temas.paleta_qt(nome))
        self.app.setStyleSheet(temas.qss(nome, marca, meio))

    def _trocar_tema(self):
        self.prefs["tema"] = self.tema.currentData()
        salvar_preferencias(self.prefs)
        self.aplicar_tema()

    # -- análise ---------------------------------------------------------

    def _ocupado(self, sim: bool):
        self.reanalisar.setEnabled(not sim)
        for painel in (self.limpeza, self.programas):
            painel.arvore.setEnabled(not sim)
            painel.selecionar_tudo.setEnabled(not sim and bool(painel.linhas()))
            if sim:
                painel.botao.setEnabled(False)
            else:
                painel._atualizar_textos()

    def analisar(self):
        if self.trabalho and self.trabalho.isRunning():
            return
        self.limpeza.mostrar_mensagem("Analisando o sistema…")
        self.programas.mostrar_mensagem("Analisando o sistema…")
        self._ocupado(True)
        self.trabalho = Trabalho(lambda progresso: v.varrer(progresso))
        self.trabalho.progresso.connect(lambda t: (self.limpeza.mostrar_mensagem(t),
                                                   self.programas.mostrar_mensagem(t)))
        self.trabalho.pronto.connect(self._analise_pronta)
        self.trabalho.start()

    def _analise_pronta(self, resultado):
        self._ocupado(False)
        if isinstance(resultado, Exception):
            self.limpeza.mostrar_mensagem(f"Não deu para analisar o sistema:\n{resultado}")
            self.programas.mostrar_mensagem("")
            return
        self.resultado = resultado
        self._dispositivos.clear()
        self.limpeza.preencher(resultado.limpeza)
        self.programas.preencher(resultado.programas)

        avisos = list(resultado.avisos)
        if os.geteuid() == 0:
            avisos.insert(0, "O app está aberto como administrador: a lixeira e o cache mostrados são os do "
                             "administrador, não os seus. Abra normalmente, sem sudo.")
        self.avisos.setText("<br>".join(avisos))
        self.avisos.setVisible(bool(avisos))

        if self.livre_antes is not None:
            self._mostrar_resultado(resultado.discos)
        self._atualizar_disco()

    def _dispositivo(self, local: str) -> int | None:
        if local not in self._dispositivos:
            self._dispositivos[local] = v.dispositivo_de(local)
        return self._dispositivos[local]

    def _atualizar_disco(self, *_):
        if not self.resultado:
            return
        painel = self.abas.currentWidget()
        ganhos: dict[int, int] = {}
        for item in painel.marcados() if painel.pilha.currentWidget() is painel.arvore else []:
            dev = self._dispositivo(item.local)
            if dev is not None:
                ganhos[dev] = ganhos.get(dev, 0) + item.tamanho
        self.disco.mostrar(self.resultado.discos, ganhos)

    # -- limpeza ---------------------------------------------------------

    def _pedir_confirmacao(self, itens: list[v.Item]):
        if not itens or (self.trabalho and self.trabalho.isRunning()):
            return
        modo = self.abas.currentWidget().modo
        if any(i.tipo in (v.ORFAO, v.PROG_APT) for i in itens):
            self._ocupado(True)
            self.abas.currentWidget().status.setText("Conferindo com o apt o que sairia junto…")
            self.trabalho = Trabalho(_simular, itens)
            self.trabalho.pronto.connect(lambda sim: self._confirmar(itens, sim, modo))
            self.trabalho.start()
        else:
            self._confirmar(itens, None, modo)

    def _confirmar(self, itens, sim, modo):
        self._ocupado(False)
        self.abas.currentWidget().status.setText("")
        if isinstance(sim, Exception):
            QMessageBox.warning(self, "Lily Cleaner", f"Não deu para conferir com o apt:\n{sim}")
            return
        if Confirmacao(self, itens, sim, modo).exec() != QDialog.DialogCode.Accepted:
            return
        self.livre_antes = {d.dispositivo: d.livre for d in v.discos([i.local for i in itens])}
        self.banner.hide()
        self._ocupado(True)
        painel = self.abas.currentWidget()
        self.trabalho = Trabalho(limpeza.executar, itens)
        self.trabalho.progresso.connect(painel.status.setText)
        self.trabalho.pronto.connect(self._limpeza_pronta)
        self.trabalho.start()

    def _limpeza_pronta(self, relatorio):
        for painel in (self.limpeza, self.programas):
            painel.status.setText("")
        if isinstance(relatorio, Exception):
            relatorio_erro = limpeza.Relatorio(falhas=[str(relatorio)])
            relatorio = relatorio_erro
        self.relatorio = relatorio
        self._ocupado(False)
        self.analisar()  # mede de novo: o "depois" é real, não estimado

    def _mostrar_resultado(self, discos: list[v.Disco]):
        rel = self.relatorio or limpeza.Relatorio()
        partes = []
        liberado = 0
        for d in discos:
            antes = self.livre_antes.get(d.dispositivo)
            if antes is None:
                continue
            ganho = d.livre - antes
            liberado += max(0, ganho)
            partes.append(f"{d.nome}: {v.formatar_tamanho(antes, True)} → <b>{v.formatar_tamanho(d.livre, True)}</b> livres")
        self.livre_antes = None

        if rel.senha_cancelada and not rel.feitos:
            texto = "A senha não foi confirmada, então nada do sistema foi alterado."
        else:
            texto = f"Pronto! Liberou <b>{v.formatar_tamanho(liberado)}</b>.&nbsp;&nbsp;" + " · ".join(partes)
            if rel.senha_cancelada:
                texto += "<br>A senha não foi confirmada: os itens do sistema ficaram como estavam."
        if liberado > 0:
            # Melhor hora pra pedir um café: a pessoa acabou de ver o app funcionar.
            texto += f'<br>Ajudou? <a href="{URL_APOIO}">☕ Me paga um café</a>'
        if rel.falhas:
            texto += "<br>Não deu para fazer: " + "; ".join(rel.falhas[:4])
            if len(rel.falhas) > 4:
                texto += f" (e mais {len(rel.falhas) - 4})"
        self.banner.setText(texto)
        self.banner.show()
        self.relatorio = None

    # -- janela ----------------------------------------------------------

    def closeEvent(self, evento):
        if self.trabalho and self.trabalho.isRunning():
            QMessageBox.information(self, "Lily Cleaner", "Espere terminar antes de fechar.")
            evento.ignore()
            return
        self.prefs["tamanho"] = [self.width(), self.height()]
        salvar_preferencias(self.prefs)
        self._pasta_imagens.cleanup()
        super().closeEvent(evento)


def main():
    if not sys.platform.startswith("linux"):
        print("O Lily Cleaner é só para Linux.")
        return 1
    if "--listar" in sys.argv:
        v.imprimir()  # só mostra no terminal, não apaga nada
        return 0
    if "--versao" in sys.argv:
        print(f"Lily Cleaner {VERSAO}")
        return 0
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Lily Cleaner")
    app.setDesktopFileName("lily.cleaner")
    app.setWindowIcon(carregar_icone())
    janela = Janela(app)
    janela.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
