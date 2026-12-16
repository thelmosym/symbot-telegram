<h1 align="center">
  <img src="docs/imagens/symbot-capa.png" alt="SYMBOT, automação de fóruns e mensagens do Telegram no Windows" width="100%">
</h1>

<p align="center">
  Reproduza a estrutura de fóruns do Telegram e encaminhe mensagens e álbuns autorizados com progresso salvo por conta.
</p>

<p align="center">
  <a href="https://github.com/thelmosym/symbot-telegram/releases/latest">
    <img src="https://img.shields.io/badge/Baixar%20SYMBOT.exe-Windows%20x64-154AB5?style=for-the-badge&amp;logo=github&amp;logoColor=white" alt="Baixar SYMBOT.exe para Windows de 64 bits">
  </a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&amp;logo=python&amp;logoColor=white" alt="Python 3.11">
  <img src="https://img.shields.io/badge/Telegram-Telethon-229ED9?style=flat-square&amp;logo=telegram&amp;logoColor=white" alt="Telegram via Telethon">
  <img src="https://img.shields.io/badge/SQLite-local-003B57?style=flat-square&amp;logo=sqlite&amp;logoColor=white" alt="SQLite local">
</p>

<p align="center">
  <a href="#primeiros-passos">Primeiros passos</a> ·
  <a href="#tecnologias">Tecnologias</a> ·
  <a href="SYMBOT.md">Manual de uso</a>
</p>

## Interface

![Nova janela do SYMBOT com progresso de encaminhamento, painéis de atividade e erros e contato MacSym BOTS no rodapé](docs/imagens/symbot-em-uso.png)

*Encaminhamento simulado na nova interface do SYMBOT.*

## Recursos

- **Origem e destino** — selecione os tópicos que deseja reproduzir ou encaminhe publicações de um canal ou grupo para um tópico de fórum.
- **Troca de conta** — entre por telefone ou QR code, inclusive em contas com verificação em duas etapas, e alterne entre as sessões salvas pelo cabeçalho.
- **Pausa e retomada** — acompanhe as mensagens enviadas e o último ID processado. O progresso fica salvo para a próxima rodada.
- **Conferência do trabalho** — consulte erros recentes com os IDs de origem quando disponíveis e abra o relatório CSV com os resultados do encaminhamento.

## Primeiros passos

1. Baixe o `SYMBOT.exe` para Windows de 64 bits. O arquivo inclui Python e Tcl/Tk. [Página de download](https://github.com/thelmosym/symbot-telegram/releases/latest)
2. Abra o executável. Se já usa o SYMBOT, coloque-o ao lado da pasta `dados` existente para carregar as contas e os trabalhos salvos.
3. Na primeira configuração, obtenha o API ID e o API Hash em **API development tools** e informe os valores no aplicativo. [Portal de aplicativos do Telegram](https://my.telegram.org/apps)
4. Entre com sua conta e abra **Novo trabalho**. Escolha a origem e o fórum de destino. A conta conectada precisa ter acesso à origem e permissão para gerenciar tópicos no destino.

Para abrir a partir do código-fonte, use `INICIAR-JANELA.bat` para a janela ou `INICIAR.bat` para o terminal. Ambos preparam o ambiente Python local.

> [!IMPORTANT]
> Mantenha a pasta `dados` em um local privado. Ela guarda as sessões do Telegram, as credenciais da aplicação, o progresso e os relatórios. O SYMBOT respeita as restrições de encaminhamento do Telegram.

## Tecnologias

| Tecnologia | Papel no SYMBOT |
| --- | --- |
| Python e `asyncio` | Código do aplicativo e operações assíncronas. O executável publicado inclui Python 3.11.9. |
| Tkinter, Tcl/Tk e `threading` | Interface para Windows com processamento em segundo plano. |
| Telethon 1.45.0 | Autenticação e operações na API do Telegram. |
| qrcode 8.0 | Geração do QR code para login. |
| SQLite e `csv` | Persistência local por conta e exportação dos relatórios. |
| PyInstaller 6.22.3 | Empacotamento do `SYMBOT.exe` para Windows de 64 bits. |
| `unittest` e `unittest.mock` | Testes do fluxo com clientes simulados e arquivos temporários. |

## Testes e documentação

Com a pasta `.venv` preparada, execute os testes no PowerShell a partir da raiz do projeto.

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -v
```

O manual detalha a configuração, a troca de conta e a retomada de trabalhos. [Manual do SYMBOT](SYMBOT.md)
