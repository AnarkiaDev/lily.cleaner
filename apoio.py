"""
Apoio ao Lily.

O Lily é grátis, sem anúncio e sem conta. Este módulo é igual em todos os
apps de computador da família e faz só duas coisas:

- abrir_apoio(): abre a página de apoio (Pix e GitHub Sponsors) no navegador.
  A chave Pix fica só no site, então trocar a chave não exige versão nova
  dos apps;
- hora_de_lembrar(dados): diz se chegou a hora do lembrete ÚNICO. Ele aparece
  uma vez, depois de DIAS_ATE_LEMBRAR dias desde o primeiro uso, e nunca
  mais. `dados` é o dicionário de configuração do próprio app; a função só
  mexe nas chaves "apoio_*" e quem chama é que salva.
"""

import time

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices

URL_APOIO = "https://lily-ecosystem.pages.dev/apoiar"
DIAS_ATE_LEMBRAR = 14


def abrir_apoio() -> None:
    """Abre a página de apoio no navegador padrão."""
    QDesktopServices.openUrl(QUrl(URL_APOIO))


def hora_de_lembrar(dados: dict) -> bool:
    """Registra o primeiro uso e responde se o lembrete único deve aparecer.

    Na primeira vez só anota a data. Depois de DIAS_ATE_LEMBRAR dias responde
    True uma única vez (e marca "apoio_lembrado"); a partir daí, sempre False.
    """
    if dados.get("apoio_lembrado"):
        return False

    agora = time.time()
    primeiro = dados.get("apoio_primeiro_uso")
    if not isinstance(primeiro, (int, float)) or primeiro <= 0 or primeiro > agora:
        dados["apoio_primeiro_uso"] = agora
        return False

    if agora - primeiro < DIAS_ATE_LEMBRAR * 86400:
        return False

    dados["apoio_lembrado"] = True
    return True
