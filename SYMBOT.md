# SYMBOT

O SYMBOT usa a sua conta do Telegram, via Telethon, para criar fóruns, reproduzir seus tópicos e encaminhar mensagens e álbuns autorizados. No Windows, abra `SYMBOT.exe` com dois cliques para usar a interface gráfica. O executável inclui o ambiente Python e o Tcl/Tk.

`INICIAR-JANELA.bat` também abre a interface gráfica, e `INICIAR.bat` abre o terminal. Os três inicializadores usam as contas, a configuração e o progresso gravados na pasta `dados` ao lado do programa. Abra uma instância por vez.

## Primeira execução

1. Abra `SYMBOT.exe`. Se usar um dos arquivos `.bat`, o inicializador prepara o ambiente `.venv` e verifica as dependências.
2. Se solicitado, obtenha o API ID e o API Hash na seção **API development tools** de [my.telegram.org](https://my.telegram.org). O API Hash fica mascarado na janela e oculto no terminal.
3. Escolha telefone ou QR code. Para ler o QR, abra **Configurações → Dispositivos → Conectar dispositivo** no Telegram do celular. Quando o QR expirar, escolha a opção novamente para gerar outro. Se a conta usar verificação em duas etapas, o SYMBOT solicitará a senha.
4. Uma sessão já ligada à mesma conta é reutilizada nas próximas execuções.

## Trocar conta do Telegram

1. Na tela **Trabalhos**, clique em **Trocar conta** no cabeçalho, ao lado do nome da conta conectada. No terminal, escolha a opção `3`.
2. Na primeira troca, escolha **Adicionar conta** na janela ou digite `A` no terminal. Entre com o outro usuário por telefone ou QR code. Para voltar a uma conta salva, selecione o nome na janela ou digite o número da conta no terminal.
3. Confira no cabeçalho da janela ou na mensagem do terminal qual conta está conectada antes de selecionar a origem e o destino.

O SYMBOT abre a última conta conectada com sucesso. Se a sessão expirar, entre novamente com a mesma conta para recuperar os seus trabalhos. Cada conta tem sua própria lista de trabalhos, progresso e relatórios.

## Criar ou continuar um trabalho

- **Novo trabalho** abre o seletor de origem. Na janela, busque pelo nome ou @usuário, selecione a conversa e clique em **Continuar**. No terminal, digite parte do nome, um @usuário ou o número da lista. Use `*` para limpar a busca e Enter para voltar.
- **Fórum de origem** permite criar a estrutura, criar e encaminhar para um fórum novo ou encaminhar para um fórum existente. Para usar um fórum existente sem vínculos salvos, escolha um cujos tópicos ainda estejam vazios, além do Geral.
- **Canal ou grupo sem tópicos** permite criar um tópico no fórum de destino ou escolher um tópico aberto. O novo tópico sugere o nome do canal e só é criado após a confirmação. O mesmo tópico é reutilizado nas próximas rodadas.
- **Continuar trabalho** lista os pares de origem e destino, o estado e o progresso. Uma estrutura recém-criada pode ser aberta nessa opção para encaminhar mensagens depois.
- **Revisão** mostra os tópicos, a operação e a visibilidade do destino. Na janela, clique nos tópicos para marcar ou desmarcar. Na confirmação, confira a seleção e a autoria. Para um destino público, digite `PUBLICO` antes de autorizar. No terminal, use `V` para revisar e siga o texto de confirmação exibido.
- **Pausa e novas rodadas** ficam disponíveis durante o encaminhamento. Na janela, clique em **Pausar**. No terminal, pressione `P`. O robô pausa no próximo ponto seguro e uma chamada ou espera em andamento pode precisar terminar antes. **Buscar novas mensagens** usa a configuração já confirmada. Se fechar durante uma operação, o robô pode solicitar a conferência do destino na retomada.
- **Erros recentes** mostra falhas da sessão atual. Para falhas e bloqueios no encaminhamento, o quadro exibe o motivo e os IDs das mensagens de origem.
- **Relatório** fica na pasta da conta, em um arquivo `relatorio_*.csv`, e inclui links para mensagens cujo ID de destino foi confirmado. A janela libera **Abrir último relatório** após gravar o CSV, inclusive ao pausar. O botão também fica disponível ao selecionar um trabalho salvo com CSV existente. Se houver uma pendência, a tela de conferência oferece links de destino quando disponíveis. Use uma conta com acesso à conversa para abrir esses links.

## Estado e limites

- A conta original usa `dados/progresso.sqlite3` e `dados/telegram.session`. Contas adicionadas têm arquivos próprios em `dados/contas/<id-da-conta>/`. O progresso SQLite guarda trabalhos, vínculos, confirmações e operações pendentes. A conta original importa o último trabalho da versão anterior, quando disponível.
- Se a conexão cair após criar o primeiro tópico, a retomada oferece a conferência da pendência antes de exigir um destino vazio.
- `dados/config.json` contém as credenciais da aplicação usadas em todos os logins. Mantenha a pasta `dados` privada e faça backup dela após sair do programa.
- O envio usa o encaminhamento nativo do Telegram, respeita bloqueios e aguarda os limites retornados pelo servidor. Uma origem protegida pode oferecer criação de estrutura quando possui tópicos. Encaminhamentos usam apenas materiais autorizados.
- Alterar os tópicos de um trabalho afeta as próximas mensagens. O histórico já processado continua registrado. Se uma entrega ficar ambígua, compare origem e destino antes de confirmar ou repetir.

## Arquivos e verificação

- `janela.py` contém a interface Tkinter e usa o mesmo fluxo de trabalho do terminal.
- `robo.py` contém o terminal, a autenticação e a integração com Telegram.
- `core.py` contém o armazenamento SQLite e as regras de seleção e progresso.
- `api_check.py` valida localmente a interface do Telethon.
- Os testes automatizados usam clientes simulados e arquivos temporários. Para rodá-los em uma cópia de desenvolvimento, use `.venv\Scripts\python.exe -X utf8 -B -m unittest discover -v`.

Referências do Telegram sobre [login por QR code](https://core.telegram.org/api/qr-login), [links de mensagens](https://core.telegram.org/api/links) e [encaminhamento nativo](https://core.telegram.org/method/messages.forwardMessages).
