# Lily Cleaner

Limpa o Linux sem medo de quebrar nada. Faz parte da família [Lily](https://lily-ecosystem.pages.dev).

## O que ele faz

**Aba Limpeza**
- Esvazia a lixeira (a da pasta pessoal e a dos discos externos)
- Apaga o cache dos programas (`~/.cache`), pasta por pasta
- Remove pacotes órfãos (dependências que nenhum programa usa mais)
- Apaga os instaladores `.deb` que o apt guardou
- Apaga registros antigos do sistema (mantém os 100 MB mais recentes)
- Remove as versões antigas que o Snap guarda de cada programa
- Remove runtimes do Flatpak que nenhum app usa

**Aba Programas**
- Lista o que **você** instalou (pelo terminal, pela central de programas, Flatpak ou Snap)
- Mostra há quanto tempo cada um não é aberto, do menos usado para o mais usado
- Você escolhe o que desinstalar

## Sem medo de quebrar

- Nada é apagado sem confirmação, e a confirmação mostra exatamente o que sai.
- Antes de remover qualquer pacote, o apt **simula** a remoção. Se algo essencial do
  sistema fosse sair junto (ambiente gráfico, rede, kernel, o próprio apt…), o Lily Cleaner
  não deixa continuar.
- Kernel, bibliotecas, drivers e pacotes do sistema nem aparecem na lista de programas.
- Arquivos só são apagados dentro da lixeira e de `~/.cache`. Qualquer outro caminho é recusado.
- A senha de administrador é pedida **uma vez**, pela janela padrão do sistema (pkexec).
- O painel do disco mostra o espaço livre **antes e depois**.

## Requisitos

- Linux. Pacotes do sistema: Ubuntu, Linux Mint, Debian e derivados (apt).
  Lixeira, cache, Flatpak e Snap funcionam em qualquer distribuição.

## Baixar

[Lily-Cleaner-x86_64.AppImage](https://github.com/AnarkiaDev/lily.cleaner/releases/latest/download/Lily-Cleaner-x86_64.AppImage)

```bash
chmod +x Lily-Cleaner-x86_64.AppImage
./Lily-Cleaner-x86_64.AppImage
```

Preferências (tema e tamanho da janela) ficam em `~/.config/lily/cleaner`.

## Rodar pelo código

```bash
pip install PyQt6
python3 main.py
```

`python3 varredura.py` mostra no terminal o que seria encontrado, sem apagar nada.

## Gerar o AppImage

```bash
VERSION=1.0.0 ./build_appimage.sh
```

Feito por [Anarkia](https://github.com/AnarkiaDev).
