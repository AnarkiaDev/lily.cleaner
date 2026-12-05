#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Temas do Lily Cleaner: claro e escuro. Por padrão segue o sistema.
Uma única folha de estilo (MODELO_QSS) recebe as cores de cada paleta.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from string import Template

PALETAS = {
    "claro": {
        "fundo": "#f4f6f8",
        "superficie": "#ffffff",
        "superficie2": "#eef1f4",
        "borda": "#d9dee3",
        "texto": "#1b2328",
        "suave": "#5f6b74",
        "destaque": "#0e7c8c",
        "destaque_hover": "#0b6a78",
        "destaque_texto": "#ffffff",
        "destaque_fraco": "#d7eef1",
        "perigo": "#c23b3b",
        "perigo_fraco": "#fbe3e3",
        "sucesso": "#1f8a4c",
        "selecao": "#e3f2f4",
        "barra": "#dfe4e8",
    },
    "escuro": {
        "fundo": "#14191d",
        "superficie": "#1b2227",
        "superficie2": "#222b31",
        "borda": "#2e3940",
        "texto": "#e6ecef",
        "suave": "#94a2ab",
        "destaque": "#3cc6d8",
        "destaque_hover": "#62d3e2",
        "destaque_texto": "#06262b",
        "destaque_fraco": "#123a40",
        "perigo": "#ff7a7a",
        "perigo_fraco": "#3a1f22",
        "sucesso": "#5fd58e",
        "selecao": "#1d3439",
        "barra": "#2a343a",
    },
}

MODELO_QSS = Template("""
QMainWindow, QDialog, QMessageBox { background: $fundo; }
QWidget {
    color: $texto;
    font-family: "Inter", "Noto Sans", "DejaVu Sans", "Segoe UI", sans-serif;
    font-size: 13px;
}
QToolTip {
    background: $superficie;
    color: $texto;
    border: 1px solid $borda;
    padding: 6px 8px;
}
QLabel { background: transparent; }
QLabel#titulo { font-size: 20px; font-weight: 700; }
QLabel#subtitulo { color: $suave; }
QLabel#suave { color: $suave; }
QLabel#aviso {
    background: $destaque_fraco;
    border-radius: 8px;
    padding: 8px 12px;
}
QLabel#resultado {
    background: $destaque_fraco;
    border-radius: 8px;
    padding: 10px 14px;
    font-weight: 600;
}
QLabel#vazio {
    color: $suave;
    font-size: 15px;
}

QFrame#painelDisco {
    background: $superficie;
    border: 1px solid $borda;
    border-radius: 10px;
}
QLabel#discoNome { font-weight: 700; }
QLabel#discoNumeros { color: $suave; }
QLabel#discoDepois { color: $destaque; font-weight: 600; }

QProgressBar {
    background: $barra;
    border: none;
    border-radius: 5px;
    max-height: 10px;
    min-height: 10px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    background: $destaque;
    border-radius: 5px;
}

QTabWidget::pane {
    border: 1px solid $borda;
    border-radius: 10px;
    background: $superficie;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    color: $suave;
    padding: 9px 18px;
    margin-right: 4px;
    border: 1px solid transparent;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background: $superficie;
    color: $texto;
    border: 1px solid $borda;
    border-bottom-color: $superficie;
}
QTabBar::tab:hover:!selected { color: $texto; }

QWidget#painelLista { background: $superficie; border-radius: 10px; }
QStackedWidget { background: transparent; }

QCheckBox { spacing: 8px; background: transparent; }
QCheckBox#selecionarTudo { font-size: 14px; font-weight: 700; }
QCheckBox::indicator, QTreeView::indicator {
    width: 16px;
    height: 16px;
    border: 1.5px solid $suave;
    border-radius: 4px;
    background: $superficie;
}
QCheckBox::indicator:checked, QTreeView::indicator:checked {
    background: $destaque;
    border-color: $destaque;
    image: url($marca);
}
QCheckBox::indicator:indeterminate, QTreeView::indicator:indeterminate {
    background: $destaque_fraco;
    border-color: $destaque;
    image: url($meio);
}

QTreeWidget {
    background: $superficie;
    alternate-background-color: $superficie2;
    border: none;
    outline: 0;
}
QTreeWidget::item { padding: 5px 2px; border: none; }
QTreeWidget::item:selected { background: $selecao; color: $texto; }
QTreeWidget::item:hover { background: $selecao; }
QHeaderView::section {
    background: $superficie;
    color: $suave;
    border: none;
    border-bottom: 1px solid $borda;
    padding: 6px 4px;
    font-weight: 600;
}

QPushButton {
    background: $superficie2;
    color: $texto;
    border: 1px solid $borda;
    border-radius: 8px;
    padding: 7px 14px;
}
QPushButton:hover { border-color: $destaque; }
QPushButton:disabled { color: $suave; }
QPushButton#principal {
    background: $destaque;
    color: $destaque_texto;
    border: none;
    font-size: 15px;
    font-weight: 700;
    padding: 12px 26px;
    border-radius: 10px;
}
QPushButton#principal:hover { background: $destaque_hover; }
QPushButton#principal:disabled { background: $barra; color: $suave; }
QPushButton#perigo {
    background: $perigo;
    color: #ffffff;
    border: none;
    font-weight: 700;
}

QComboBox {
    background: $superficie2;
    border: 1px solid $borda;
    border-radius: 8px;
    padding: 6px 10px;
    min-width: 92px;
}
QComboBox QAbstractItemView {
    background: $superficie;
    border: 1px solid $borda;
    selection-background-color: $selecao;
    selection-color: $texto;
}

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $borda; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: $suave; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $borda; border-radius: 4px; min-width: 30px; }

QDialog { background: $fundo; }
QTextEdit, QPlainTextEdit {
    background: $superficie;
    border: 1px solid $borda;
    border-radius: 8px;
    padding: 6px;
}
""")


def paleta_qt(nome: str):
    """Paleta do Qt com as mesmas cores (para o que a folha de estilo não cobre)."""
    from PyQt6.QtGui import QColor, QPalette
    c = PALETAS[nome]
    p = QPalette()
    R = QPalette.ColorRole
    for papel, chave in ((R.Window, "fundo"), (R.Base, "superficie"), (R.AlternateBase, "superficie2"),
                         (R.Button, "superficie2"), (R.Text, "texto"), (R.WindowText, "texto"),
                         (R.ButtonText, "texto"), (R.ToolTipBase, "superficie"), (R.ToolTipText, "texto"),
                         (R.Highlight, "destaque"), (R.HighlightedText, "destaque_texto"),
                         (R.PlaceholderText, "suave"), (R.Mid, "borda"), (R.Dark, "borda")):
        p.setColor(papel, QColor(c[chave]))
    p.setColor(QPalette.ColorGroup.Disabled, R.Text, QColor(c["suave"]))
    p.setColor(QPalette.ColorGroup.Disabled, R.WindowText, QColor(c["suave"]))
    p.setColor(QPalette.ColorGroup.Disabled, R.ButtonText, QColor(c["suave"]))
    return p


def qss(nome: str, marca: str, meio: str) -> str:
    return MODELO_QSS.substitute(PALETAS[nome], marca=marca, meio=meio)


def _gsettings(esquema: str, chave: str) -> str:
    if not shutil.which("gsettings"):
        return ""
    env = dict(os.environ)
    env.pop("LD_LIBRARY_PATH", None)
    try:
        r = subprocess.run(["gsettings", "get", esquema, chave], capture_output=True,
                           text=True, timeout=3, env=env)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip().strip("'").lower()


def sistema_escuro(app=None) -> bool:
    """O sistema está no modo escuro? Pergunta ao Qt e, se ele não souber, ao GNOME/Cinnamon."""
    if app is not None:
        try:
            from PyQt6.QtCore import Qt
            esquema = app.styleHints().colorScheme()
            if esquema == Qt.ColorScheme.Dark:
                return True
            if esquema == Qt.ColorScheme.Light:
                return False
        except AttributeError:
            pass  # Qt antigo (< 6.5)
    if _gsettings("org.gnome.desktop.interface", "color-scheme") == "prefer-dark":
        return True
    if _gsettings("org.x.apps.portal", "color-scheme") == "prefer-dark":
        return True
    for esquema in ("org.cinnamon.desktop.interface", "org.gnome.desktop.interface"):
        if "dark" in _gsettings(esquema, "gtk-theme"):
            return True
    return "dark" in os.environ.get("GTK_THEME", "").lower()
