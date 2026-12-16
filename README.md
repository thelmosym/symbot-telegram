# SYMBOT

O SYMBOT é um aplicativo para Windows que usa sua conta do Telegram para reproduzir a estrutura de fóruns e encaminhar mensagens e álbuns autorizados. Ele permite selecionar os tópicos que deseja migrar ou enviar as publicações de um canal para um tópico de fórum.

## Funcionalidades

- Login por telefone ou QR code, com verificação em duas etapas quando solicitada pelo Telegram.
- Troca de conta pelo cabeçalho, com sessão e progresso próprios para cada conta.
- Criação de fóruns e tópicos de destino, ou seleção de um fórum existente.
- Pausa e retomada dos trabalhos com progresso salvo em SQLite.
- Quadro de erros recentes com os IDs das mensagens de origem quando disponíveis e relatório CSV com o resultado do trabalho.

## Executar no Windows

Baixe `SYMBOT.exe` e abra o arquivo com dois cliques em um Windows de 64 bits. Se você já usa o SYMBOT, coloque o executável na pasta ao lado de `dados` para carregar as contas e os trabalhos existentes. [Baixar em Releases](https://github.com/thelmosym/symbot-telegram/releases/latest)

Para executar a partir do código-fonte, abra `INICIAR-JANELA.bat` para a interface gráfica ou `INICIAR.bat` para o terminal. Os dois inicializadores preparam o ambiente Python local.

Na primeira configuração, o SYMBOT solicita o API ID e o API Hash da sua aplicação do Telegram. Você encontra esses valores em **API development tools**. [Portal de aplicativos do Telegram](https://my.telegram.org/apps)

## Dados e testes

As sessões, o progresso e os relatórios ficam na pasta local `dados`. Guarde essa pasta em local privado. A conta usada no trabalho precisa ter acesso à origem e permissão para gerenciar os tópicos no fórum de destino. O encaminhamento respeita as proteções aplicadas pelo Telegram.

Com o ambiente `.venv` já preparado, execute os testes no PowerShell. Eles usam clientes simulados e arquivos temporários.

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -v
```

O manual detalha a configuração, a seleção de tópicos e a retomada de trabalhos. [Manual do SYMBOT](SYMBOT.md)
