"""SYMBOT — migração autorizada de fóruns Telegram por encaminhamento nativo."""
import asyncio
import csv
import datetime as dt
import getpass
import inspect
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import webbrowser
import re
import unicodedata
from types import SimpleNamespace
from contextlib import asynccontextmanager, contextmanager, nullcontext

from telethon import TelegramClient, functions, types, errors, utils
from core import Accounts, State, has_content, normalize_br_phone, parse_selection, random_id, save_json, suggested_topics, topic_of

ROOT = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve().parent
DATA = ROOT / 'dados'
log = logging.getLogger('SYMBOT')
interface = None
DELAY = 2.0
INTERVAL = 60
SETTLE = 30
LOGIN_REQUIRED = object()


def setup_logging():
    handlers = [RotatingFileHandler(DATA / 'robo.log', maxBytes=5_000_000, backupCount=3,
                                    encoding='utf-8', delay=True)]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(message)s', handlers=handlers)
    logging.getLogger('telethon').setLevel(logging.WARNING)


def notice(message, *, error=False):
    if interface:
        interface.publish('error' if error else 'notice', message)
    else:
        print(message)


def forum_request(name, peer, **kw):
    # Camadas do Telegram antigas usam channels; recentes usam messages.
    for ns in (functions.messages, functions.channels):
        cls = getattr(ns, name, None)
        if cls is not None:
            params = inspect.signature(cls).parameters
            return cls(**{('peer' if 'peer' in params else 'channel'):peer}, **kw)
    raise RuntimeError(f'Biblioteca sem suporte a {name}. Atualize o Telethon.')


async def call(client, request):
    while True:
        try:
            return await client(request)
        except errors.FloodWaitError as e:
            log.warning('Limite Telegram: aguardando %ss.', e.seconds+2)
            await asyncio.sleep(e.seconds+2)
        except errors.SlowModeWaitError as e:
            log.warning('Modo lento: aguardando %ss.', e.seconds+2)
            await asyncio.sleep(e.seconds+2)


def ask_choice(prompt, valid, default=None, *, title=None, labels=None, note='', back=None):
    if interface:
        options = [(key, label) for key, label in (labels or {}).items() if key in valid]
        return interface.request('buttons', title or prompt, options=options, default=default,
                                 note=note, back=back)
    while True:
        answer = input(prompt).strip().lower()
        if not answer and default is not None:
            return default
        if answer in valid:
            return answer
        print('Escolha uma das opções indicadas.')


def ask_text(prompt, title, *, note='', default=None, secret=False, cancel=False, error=''):
    if interface:
        return interface.request('text', title, note=note, default=default, secret=secret,
                                 cancel=cancel, error=error)
    if secret:
        return getpass.getpass(prompt)
    return input(prompt)


def ask_phone():
    error = ''
    while True:
        value = ask_text('Seu telefone (DDD + número ou +55): ', 'Número de telefone',
                         note='Use DDD e número. Para um número internacional, inclua o código do país com +.',
                         cancel=True, error=error)
        if value is None:
            return None
        try:
            phone = normalize_br_phone(value)
            if not interface:
                print('Número com código internacional preparado.')
            return phone
        except ValueError as e:
            error = str(e)
            if not interface:
                print(error)


def select_policy(topics, previous=None):
    order=sorted(topics)
    selected=set(previous['selected']) & set(order) if previous is not None else set(suggested_topics(topics))
    while True:
        print('\nTÓPICOS — escolha somente os que têm conteúdo:')
        for n,tid in enumerate(order,1):
            print(f'{n:3} | [{"X" if tid in selected else " "}] {topics[tid].title}')
        print(f'{len(selected)} de {len(order)} selecionados. [X] copia | [ ] ignora')
        print('Enter = confirmar | TODOS | NENHUM | 2,4,6-9 = selecionar apenas esses')
        print('Exemplo: -1,3 = retirar os números 1 e 3 da seleção atual.')
        raw=input('Sua escolha: ').strip()
        if not raw:
            if selected: break
            print('Selecione pelo menos um tópico. Ctrl+C para sair.'); continue
        try: selected=parse_selection(raw,order,selected)
        except ValueError as e: print(e)
    hide_default='s' if previous is None or previous.get('hide_author',True) else 'n'
    hide=ask_choice(f'Ocultar "Encaminhado de" e nome do autor? [ {hide_default.upper()} ]: ',{'s','n'},hide_default)=='s'
    print('1 | Todos os conteúdos dos tópicos escolhidos (inclui textos sem link)')
    print('2 | Apenas mídia ou links (pode ignorar textos importantes)')
    default='2' if previous and previous.get('media_only') else '1'
    media=ask_choice(f'Filtro de conteúdo [{default}]: ',{'1','2'},default)=='2'
    return {'selected':sorted(selected),'hide_author':hide,'media_only':media}


def config():
    p = DATA/'config.json'
    if p.exists():
        d = json.loads(p.read_text(encoding='utf-8'))
        return int(d['api_id']), d['api_hash']
    if not interface:
        print('\nPASSO 1 DE 3 — CONFIGURAÇÃO (somente na primeira vez)')
        print('1. Entre em https://my.telegram.org com seu telefone.')
        print('2. Abra API development tools e crie uma aplicação, se necessário.')
        print('   Nome: SYMBOT | Short name: symbot | Plataforma: Desktop')
        print('3. Copie o api_id (número) e o api_hash (32 caracteres).')
    if ask_choice('Abrir o site agora? [S/n]: ', {'s','n'}, 's', title='Configurar credenciais do Telegram',
                  labels={'s': 'Abrir my.telegram.org', 'n': 'Já tenho as credenciais'},
                  note='Em API development tools, copie o API ID e o API Hash da sua aplicação Desktop.') == 's':
        webbrowser.open('https://my.telegram.org')
    error = ''
    while True:
        value = ask_text('Cole o API ID: ', 'API ID', note='Informe o número da aplicação.', error=error).strip()
        if re.fullmatch(r'[0-9]{1,10}', value) and 0 < int(value) < 2**31:
            break
        error = 'Informe um API ID válido, com o número positivo exibido pelo Telegram.'
        if not interface:
            print(error)
    error = ''
    while True:
        if not interface:
            print('Cole com Ctrl+V (ou Shift+Insert) e aperte Enter. A linha fica vazia.')
        api_hash = ask_text('Cole o API Hash (não aparece na tela): ', 'API Hash',
                            note='Cole os 32 caracteres exibidos na página da aplicação.',
                            secret=True, error=error).strip()
        if re.fullmatch(r'[0-9a-fA-F]{32}', api_hash):
            break
        error = 'O API Hash deve ter 32 caracteres hexadecimais.'
        if not interface:
            print(error)
    save_json(p, {'api_id':int(value), 'api_hash':api_hash})
    return int(value),api_hash


@contextmanager
def single_instance():
    # Impede duas instâncias de escrever na mesma sessão ou progresso.
    DATA.mkdir(exist_ok=True)
    f = (DATA/'robo.lock').open('a+b')
    f.seek(0,2)
    if f.tell()==0: f.write(b'0'); f.flush()
    f.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise RuntimeError('O robô já está aberto. Feche a outra janela.')
    try: yield
    finally: f.close()


async def list_topics(client, peer):
    topics = {}
    offset = (dt.datetime.fromtimestamp(0,dt.timezone.utc),0,0)
    seen = set()
    while True:
        result = await call(client, forum_request('GetForumTopicsRequest',peer,offset_date=offset[0],offset_id=offset[1],offset_topic=offset[2],limit=100))
        page = result.topics
        if not page:
            if len(topics)<result.count: raise RuntimeError('Lista de tópicos incompleta; tente novamente.')
            break
        for t in page:
            if hasattr(t,'title'): topics[t.id] = t
        if len(topics)>=result.count: break
        last = page[-1]
        if not hasattr(last,'top_message'):
            raise RuntimeError('Paginação de tópicos incompleta (tópico excluído no cursor).')
        if getattr(result,'order_by_create_date',False):
            date = last.date
        else:
            top = next((m for m in result.messages if m.id==last.top_message),None)
            if top is None:
                top = await client.get_messages(peer,ids=last.top_message)
            if top is None or not getattr(top,'date',None):
                if len(topics)>=result.count: break
                raise RuntimeError('Não foi possível paginar os tópicos com segurança.')
            date = top.date
        offset = (date,last.top_message,last.id)
        if len(topics)>=result.count: break
        if offset in seen: raise RuntimeError('Paginação repetida. Reinicie a consulta.')
        seen.add(offset)
        await asyncio.sleep(.4)
    if 1 not in topics:
        general=await call(client,forum_request('GetForumTopicsByIDRequest',peer,topics=[1]))
        for t in general.topics:
            if t.id==1 and hasattr(t,'title'): topics[1]=t
        if 1 not in topics: raise RuntimeError('Não foi possível identificar o tópico Geral.')
    return topics


def search_key(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value.casefold())
                   if not unicodedata.combining(c))


def public_chat(entity):
    return bool(getattr(entity, 'username', None) or
                any(getattr(u, 'active', False) for u in getattr(entity, 'usernames', None) or []))


def chat_link(peer_id, message_id, topic_id=None):
    if not message_id or peer_id >= 0:
        return ''
    channel_id, peer_type = utils.resolve_id(peer_id)
    if peer_type is not types.PeerChannel:
        return ''
    path = f'{topic_id}/{message_id}' if topic_id and topic_id not in (1, message_id) else str(message_id)
    return f'https://t.me/c/{channel_id}/{path}'


async def choose_chat(client, source=True, excluded=None):
    if interface:
        notice('Carregando conversas de origem…' if source else 'Carregando fóruns de destino…')
    else:
        print('Carregando conversas do Telegram...')
    chats = []
    async for dialog in client.iter_dialogs():
        entity = dialog.entity
        if utils.get_peer_id(entity) == excluded:
            continue
        if source and isinstance(entity, (types.Chat, types.Channel)):
            if not getattr(entity, 'left', False) and not getattr(entity, 'deactivated', False):
                chats.append(entity)
        elif not source and isinstance(entity, types.Channel) and getattr(entity, 'forum', False):
            if entity.creator or getattr(getattr(entity, 'admin_rights', None), 'manage_topics', False):
                chats.append(entity)
    if interface:
        options = []
        for index, entity in enumerate(chats):
            kind = ('Fórum' if getattr(entity, 'forum', False) else
                    'Canal' if getattr(entity, 'broadcast', False) else 'Grupo')
            if getattr(entity, 'noforwards', False):
                kind += ' · Encaminhamento bloqueado'
            if public_chat(entity):
                kind += ' · Público'
            handles = dict.fromkeys([getattr(entity, 'username', None)] + [u.username for u in
                getattr(entity, 'usernames', None) or [] if getattr(u, 'active', False)])
            aliases = ' '.join(f'@{handle}' for handle in handles if handle)
            label = f'{entity.title}  |  {kind}' + (f'  ·  {aliases}' if aliases else '')
            options.append((index, label))
        selection = interface.request(
            'list', 'Escolher origem' if source else 'Escolher grupo de destino', options=options,
            note='Selecione o canal, grupo ou fórum de origem.' if source else
                 'Selecione um fórum onde você pode gerenciar tópicos.',
            search_label='Buscar por nome ou @usuário', empty='Nenhuma conversa disponível.')
        return chats[selection] if selection is not None else None
    visible = chats
    while True:
        print('\nORIGEM' if source else '\nDESTINO')
        for number, entity in enumerate(visible, 1):
            labels = ['com tópicos' if getattr(entity, 'forum', False) else
                      'canal' if getattr(entity, 'broadcast', False) else 'grupo sem tópicos']
            if getattr(entity, 'noforwards', False):
                labels.append('encaminhamento bloqueado')
            if public_chat(entity):
                labels.append('público')
            handle = getattr(entity, 'username', None)
            print(f'{number:3} | {entity.title}{f" (@{handle})" if handle else ""} | {", ".join(labels)}')
        if not visible:
            print('Nenhuma conversa encontrada.')
        answer = input('Número, nome, @usuário, * para listar todos ou Enter para voltar: ').strip()
        if not answer:
            return None
        if answer == '*':
            visible = chats
        elif answer.isdecimal():
            number = int(answer)
            if 1 <= number <= len(visible):
                return visible[number - 1]
            print('Número fora da lista.')
        else:
            query = search_key(answer.lstrip('@'))
            visible = [entity for entity in chats if query in search_key(entity.title) or
                       query in search_key(getattr(entity, 'username', None) or '') or
                       any(query in search_key(u.username) for u in getattr(entity, 'usernames', None) or []
                           if getattr(u, 'active', False))]


async def create_group(client,title):
    result=await call(client,functions.channels.CreateChannelRequest(title=title,about='Central de conteúdos autorizados.',megagroup=True,forum=True))
    group=next((c for c in result.chats if isinstance(c,types.Channel) and c.megagroup),None)
    if group is None: raise RuntimeError('Grupo criado sem identificação retornada. Confira no Telegram antes de repetir.')
    log.info('Grupo privado criado: %s (%s)',group.title,utils.get_peer_id(group))
    return group


async def new_topic(client,src,dst,peer,t):
    kwargs={'title':t.title,'random_id':random_id('topic',src,dst,t.id)}
    if getattr(t,'icon_color',None): kwargs['icon_color']=t.icon_color
    if getattr(t,'icon_emoji_id',None): kwargs['icon_emoji_id']=t.icon_emoji_id
    try:
        result=await call(client,forum_request('CreateForumTopicRequest',peer,**kwargs))
    except errors.RPCError as e:
        if 'icon_emoji_id' not in kwargs or type(e).__name__ not in {'EmojiInvalidError','DocumentInvalidError','PremiumAccountRequiredError','TopicIconEmojiInvalidError'}: raise
        log.warning('Emoji personalizado não permitido em %s; usando ícone padrão.',t.title)
        kwargs.pop('icon_emoji_id')
        result=await call(client,forum_request('CreateForumTopicRequest',peer,**kwargs))
    for u in getattr(result,'updates',[]):
        if isinstance(u,types.UpdateMessageID) and u.random_id==kwargs['random_id']: return u.id
    for u in getattr(result,'updates',[]):
        m=getattr(u,'message',None)
        if isinstance(getattr(m,'action',None),types.MessageActionTopicCreate) and m.action.title == t.title:
            return m.id
    raise RuntimeError('Tópico possivelmente criado, mas ID não confirmado. Confira o destino antes de reiniciar.')


async def resolve_pending(client,state,source,dest):
    src,dst=map(utils.get_peer_id,(source,dest))
    item=state.pending(src,dst)
    if not item: return
    kind,p=item
    print('\nATENÇÃO: houve uma interrupção durante uma operação no Telegram.')
    print('Confira o grupo de destino no Telegram antes de continuar.')
    if kind=='topic':
        target=await list_topics(client,dest)
        candidates={i:t for i,t in target.items() if i not in p['before'] and t.title==p['title']}
        print(f"Tópico pendente: {p['title']}")
        for i,t in candidates.items(): print(f'  ID {i}: {t.title}')
        if interface:
            options = [(str(i), f'Usar {t.title} · tópico {i}') for i, t in candidates.items()]
            if not candidates:
                options.append(('REPETIR', 'Criar novamente'))
            links = [(f'Abrir tópico {i}', link) for i in candidates if (link := chat_link(dst, i))]
            answer = interface.request(
                'list', 'Conferir tópico pendente', options=options,
                note=f'Confira “{p["title"]}” em {dest.title} no Telegram antes de escolher.',
                links=links, resume_running=True) or ''
        else:
            answer = input('Digite o ID do tópico criado, REPETIR se não existe, ou Enter para parar: ').strip()
        if answer.isdigit() and int(answer) in candidates:
            state.map(src,dst,p['topic'],int(answer),p['title'],complete=True); return
        if answer.upper()=='REPETIR' and not candidates:
            state.clear(src,dst); return
    elif kind=='forward':
        print(f"Mensagens de origem: {p['ids']} | tópico de destino: {p['dest_topic']}")
        links = []
        for source_id in p['ids']:
            target_id = p.get('confirmed', {}).get(str(source_id))
            link = chat_link(dst, target_id, p['dest_topic'])
            if link:
                print(f'Origem {source_id} | Abrir no Telegram: {link}')
                links.append((f'Abrir entrega da origem {source_id}', link))
        topic_link = chat_link(dst, p['dest_topic']) if p['dest_topic'] != 1 else ''
        if topic_link:
            print(f'Abrir tópico de destino: {topic_link}')
            links.insert(0, ('Abrir tópico de destino', topic_link))
        print('Abra o tópico de destino, confira TODAS as mensagens e o álbum completo.')
        if interface:
            options = [('TODAS', 'Todas chegaram')]
            if not p.get('confirmed'):
                options.append(('REPETIR', 'Nenhuma chegou · repetir'))
            options.append(('', 'Parar e conferir depois'))
            ids = ', '.join(str(source_id) for source_id in p['ids'])
            answer = interface.request(
                'buttons', 'Conferir mensagens no Telegram', options=options, links=links, back='',
                resume_running=True,
                note=f'Confira em {dest.title} se todas as mensagens de origem chegaram, incluindo o álbum completo. '
                     'Se chegou apenas parte, volte ao início para continuar a conferência depois.',
                facts=[('Mensagens de origem', ids), ('Tópico de destino', str(p['dest_topic']))])
        else:
            answer = input('Digite TODAS se todas chegaram, REPETIR se nenhuma chegou, ou Enter para parar: ').strip().upper()
        if answer=='TODAS':
            state.finish(src,dst,p['ids'],'conferido_manual',p['topic'],'Conferido pelo operador',confirmed=p.get('confirmed'),complete=True); return
        if answer=='REPETIR' and not p.get('confirmed'):
            state.clear(src,dst); return
        print('Se apenas parte chegou, corrija manualmente as mensagens faltantes no destino antes de confirmar TODAS.')
    raise RuntimeError('Operação pendente não resolvida; nenhum novo encaminhamento feito.')


async def reconcile(client,state,source,dest,policy=None,pause_requested=None):
    src,dst=map(utils.get_peer_id,(source,dest))
    orig=await list_topics(client,source)
    target=await list_topics(client,dest)
    mapping=state.mapping(src,dst)
    selected=set(orig) if policy is None else set(policy['selected'])
    for source_id,dest_id in mapping.items():
        if source_id not in selected: continue
        if dest_id not in target: raise RuntimeError(f'Tópico de destino {dest_id} não encontrado. Nenhum remapeamento automático será feito.')
    if 1 in selected and 1 not in mapping:
        state.map(src,dst,1,1,orig[1].title)
        mapping[1]=1
        if orig[1].title!=target[1].title:
            log.warning('Tópico geral mantém o nome do destino (%s). Renomeie manualmente se desejar.',target[1].title)
    for tid,t in sorted(orig.items()):
        if tid not in selected: continue
        if tid in mapping:
            if tid!=1 and target[mapping[tid]].title!=t.title:
                log.warning('Nome alterado na origem ou destino: %s. Mantendo vínculo por ID.',t.title)
            continue
        if pause_requested and pause_requested():
            return None
        # Não mistura tópicos de mesmo nome: cada ID de origem recebe seu próprio tópico.
        state.begin(src,dst,'topic',{'topic':tid,'title':t.title,'before':list(target)})
        did=await new_topic(client,src,dst,dest,t)
        state.map(src,dst,tid,did,t.title,complete=True)
        target[did]=t
        mapping[tid]=did
        log.info('Tópico criado: %s | %s -> %s',t.title,tid,did)
        await asyncio.sleep(DELAY)
    return mapping,orig


def record_protection(state, src, dst, ids, topic, reason, *, complete=False):
    state.finish(src, dst, ids, 'protegido', topic, reason, complete=complete)
    source_ids = ', '.join(str(message_id) for message_id in ids)
    log.warning('%s. IDs de origem %s.', reason, source_ids, extra={'show_as_error': True})


async def forward_batch(client,state,source,dest,mapping,topics,batch,policy=None):
    src,dst=map(utils.get_peer_id,(source,dest))
    ids=[m.id for m in batch]
    tids={1} if (policy or {}).get('flat_topic') else {topic_of(m,topics) for m in batch}
    if len(tids)!=1: raise RuntimeError(f'Álbum com classificação ambígua: {ids}.')
    tid=tids.pop()
    if tid not in topics: raise RuntimeError(f'Tópico {tid} desconhecido. Atualize a lista; nenhuma mensagem foi enviada.')
    if policy is not None and tid not in policy['selected']:
        state.finish(src,dst,ids,'topico_excluido',tid,topics[tid].title)
        return
    if tid not in mapping: raise RuntimeError(f'Tópico {tid} não mapeado; nenhuma mensagem enviada. Reinicie para atualizar os tópicos.')
    if any(getattr(m,'noforwards',False) for m in batch):
        record_protection(state, src, dst, ids, tid, 'Proteção de encaminhamento')
        return
    if policy is not None and policy.get('media_only') and not any(has_content(m) for m in batch):
        state.finish(src,dst,ids,'filtro_conteudo',tid,'Sem mídia ou link detectado')
        return
    rid=[random_id('forward',src,dst,m) for m in ids]
    pending={'ids':ids,'topic':tid,'dest_topic':mapping[tid],'confirmed':{},'hide_author':bool(policy and policy.get('hide_author'))}
    state.begin(src,dst,'forward',pending)
    try:
        result=await call(client,functions.messages.ForwardMessagesRequest(from_peer=source,id=ids,random_id=rid,to_peer=dest,top_msg_id=None if mapping[tid]==1 else mapping[tid],silent=True,drop_author=bool(policy and policy.get('hide_author')),drop_media_captions=False))
    except errors.RPCError as e:
        if type(e).__name__=='ChatForwardsRestrictedError':
            record_protection(state, src, dst, ids, tid, 'Telegram recusou encaminhamento', complete=True)
            return
        # Erros explícitos de permissão não confirmam envio; deixam o checkpoint intacto.
        if type(e).__name__ in {'ChatWriteForbiddenError','ChatAdminRequiredError','TopicClosedError','TopicDeletedError','ChatSendMediaForbiddenError','ChatSendPhotosForbiddenError','ChatSendVideosForbiddenError','ChatSendDocsForbiddenError'}:
            state.clear(src,dst)
        raise
    by_random={u.random_id:u.id for u in getattr(result,'updates',[]) if isinstance(u,types.UpdateMessageID)}
    confirmed={m:by_random[r] for m,r in zip(ids,rid) if r in by_random}
    pending['confirmed']=confirmed
    state.update_pending(src,dst,pending)
    if len(confirmed)!=len(ids):
        raise RuntimeError(f'Confirmação incompleta para {ids}. Não avançou o checkpoint; confira o destino antes de repetir.')
    state.finish(src,dst,ids,'enviado',tid,confirmed=confirmed,complete=True)
    log.info('Enviado | %s | %s',topics[tid].title,ids)
    await asyncio.sleep(DELAY)
    return len(ids)


async def migrate(client,state,source,dest,limit=0,policy=None,pause_requested=None):
    source=await client.get_entity(source)
    dest=await client.get_entity(dest)
    flat_topic = (policy or {}).get('flat_topic')
    if not getattr(dest, 'forum', False) or (not flat_topic and not getattr(source, 'forum', False)):
        raise RuntimeError('O destino precisa ser um fórum. Selecione um tópico para uma origem sem tópicos.')
    if flat_topic and getattr(source, 'forum', False):
        raise RuntimeError('A origem passou a ter tópicos. Crie um trabalho de fórum.')
    if utils.get_peer_id(source)==utils.get_peer_id(dest): raise RuntimeError('Origem e destino iguais.')
    if getattr(source,'noforwards',False): raise RuntimeError('Origem protege conteúdo contra encaminhamento. Operação interrompida.')
    src,dst=map(utils.get_peer_id,(source,dest))

    def should_pause():
        if pause_requested and pause_requested():
            log.info('Pausa solicitada. Progresso confirmado até o ID %s.', state.last(src, dst))
            return True
        return False

    if should_pause():
        return False
    await resolve_pending(client,state,source,dest)
    if flat_topic:
        target_topics = await list_topics(client, dest)
        if flat_topic not in target_topics or getattr(target_topics[flat_topic], 'closed', False):
            raise RuntimeError('O tópico de destino está fechado ou deixou de existir.')
        mapping, topics = {1: flat_topic}, {1: SimpleNamespace(title=source.title)}
        state.map(src, dst, 1, flat_topic, source.title)
    else:
        result = await reconcile(client, state, source, dest, policy, pause_requested=should_pause)
        if result is None:
            return False
        mapping, topics = result
    start=state.last(src,dst)
    log.info('Iniciando após ID %s.',start)
    if interface:
        interface.publish('progress', (0, 0, start, ''))
    cutoff=dt.datetime.now(dt.timezone.utc)-dt.timedelta(seconds=SETTLE)
    batch = []
    processed = ignored = 0
    current_topic = None

    async def flush():
        nonlocal batch, processed, ignored, current_topic
        if not batch:
            return
        topic_id = 1 if flat_topic else topic_of(batch[0], topics)
        try:
            sent = await forward_batch(client, state, source, dest, mapping, topics, batch, policy) or 0
        except errors.FloodWaitError:
            raise
        except (OSError, RuntimeError, ValueError, errors.RPCError) as error:
            if interface:
                source_ids = ', '.join(str(message.id) for message in batch)
                raise RuntimeError(f'IDs de origem {source_ids}. {error}') from error
            raise
        if sent:
            processed += sent
        else:
            ignored += len(batch)
        if interface:
            interface.publish('progress', (processed, ignored, batch[-1].id, topics[topic_id].title))
        if topic_id != current_topic or (processed + ignored) // 25 != (processed + ignored - len(batch)) // 25:
            log.info('Nesta rodada | %s | %s enviadas | %s ignoradas',
                     topics[topic_id].title, processed, ignored)
        current_topic = topic_id
        batch = []
    async for m in client.iter_messages(source,reverse=True,min_id=start,wait_time=1):
        if should_pause():
            return False
        # Se o último álbum ainda estiver recebendo mídias, só processa na próxima rodada.
        if getattr(m,'date',None) and m.date>cutoff:
            if batch and (not getattr(m,'grouped_id',None) or m.grouped_id!=getattr(batch[-1],'grouped_id',None)): await flush()
            batch=[]; break
        if not isinstance(m,types.Message):
            await flush()
            if should_pause(): return False
            if limit and processed>=limit: break
            state.finish(src,dst,[m.id],'servico' if isinstance(m,types.MessageService) else 'inacessivel',0,'Evento interno ou mensagem indisponível')
            ignored += 1
            if interface:
                interface.publish('progress', (processed, ignored, m.id, ''))
            continue
        if batch and (not m.grouped_id or m.grouped_id!=batch[-1].grouped_id):
            await flush()
            if should_pause(): return False
            if limit and processed>=limit: break
        batch.append(m)
        if not m.grouped_id:
            await flush()
            if limit and processed>=limit: break
    else:
        if batch and should_pause(): return False
        if not limit or processed<limit: await flush()
    counts = state.counts(src, dst)
    sent = sum(counts.get(status, 0) for status in ('enviado', 'conferido_manual'))
    log.info('Resumo do trabalho | %s enviados | %s ignorados', sent, sum(counts.values()) - sent)
    for tid,title,status,count in state.db.execute("SELECT a.topic,coalesce(t.title,'Sem tópico'),a.status,count(*) FROM audit a LEFT JOIN topics t ON t.src=a.src AND t.dst=a.dst AND t.source_topic=a.topic WHERE a.src=? AND a.dst=? GROUP BY a.topic,t.title,a.status ORDER BY a.topic,a.status",(src,dst)):
        log.info('  %s | %s: %s',title,status,count)


def report_path(src, dst, directory=None):
    return (directory or DATA) / f'relatorio_{abs(src)}_{abs(dst)}.csv'


def export(state,src,dst):
    p = report_path(src, dst, state.directory)
    tmp=p.with_suffix('.tmp')
    with tmp.open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f,delimiter=';'); w.writerow(['mensagem_origem','status','topico_origem','detalhe','topico_destino','mensagem_destino', 'abrir_no_telegram'])
        rows = state.db.execute('SELECT a.msg,a.status,a.topic,a.detail,t.dest_topic,d.dest_msg FROM audit a LEFT JOIN topics t ON t.src=a.src AND t.dst=a.dst AND t.source_topic=a.topic LEFT JOIN delivery d ON d.src=a.src AND d.dst=a.dst AND d.msg=a.msg WHERE a.src=? AND a.dst=? ORDER BY a.msg',(src,dst))
        w.writerows((*row, chat_link(dst, row[5], row[4])) for row in rows)
    tmp.replace(p)
    if interface:
        interface.publish('report', p)
        interface.publish('activity', 'Relatório CSV salvo.')
    else:
        log.info('Relatório: %s', p)


def simple_policy(topics, previous=None):
    # Não inclua o Geral nem tópicos identificados como conversa ou dados pessoais.
    def name(t):
        s=unicodedata.normalize('NFKD',t.title.casefold())
        return ' '.join(re.findall(r'[a-z0-9]+',''.join(c for c in s if not unicodedata.combining(c))))
    blocked={'solicite seu curso','puxar dados','leads','puxador de logins','dados pessoais','credenciais','contas roubadas'}
    eligible=[i for i in suggested_topics(topics) if name(topics[i]) not in blocked]
    if not eligible: raise RuntimeError('Não há tópicos de conteúdo disponíveis.')
    selected=set(eligible) if previous is None else set(previous.get('selected',eligible)) & set(eligible)
    if interface:
        selection = interface.request('multi', 'Revisar tópicos de origem',
                                      options=[(i, topics[i].title) for i in eligible], selected=selected,
                                      note='Clique para marcar ou desmarcar. Inclua apenas conteúdo autorizado.')
        if selection is None:
            return None
        return {'selected': sorted(selection), 'hide_author': bool(previous and previous.get('hide_author')),
                'media_only': False}
    print('\nTÓPICOS DE CONTEÚDO (revise os nomes):')
    for n,i in enumerate(eligible,1):
        print(f'{n:3} | [{"X" if i in selected else " "}] {topics[i].title}')
    ignored=[t.title for i,t in topics.items() if i not in eligible]
    if ignored: print('Excluídos automaticamente: '+', '.join(ignored))
    print('Somente materiais autorizados. Conversas podem existir mesmo em tópicos de conteúdo.')
    while True:
        raw=input(f'{len(selected)} selecionados. ENTER = manter | TODOS | -2,5 = retirar | 2,5 = escolher | V = voltar: ').strip()
        if raw.casefold() == 'v': return None
        if not raw and selected: break
        if not raw: print('Selecione pelo menos um tópico.'); continue
        try: selected=parse_selection(raw,eligible,selected)
        except ValueError as e: print(e); continue
        print('Selecionados: '+', '.join(topics[i].title for i in eligible if i in selected))
    # Preserva a preferência anterior; autoria visível por padrão em novos trabalhos.
    return {'selected':sorted(selected),'hide_author':bool(previous and previous.get('hide_author')),'media_only':False}


def menu(jobs):
    default = '2' if jobs else '1'
    if interface:
        options = [('1', 'Novo trabalho')]
        if jobs:
            options.append(('2', 'Continuar trabalho'))
        options.append(('0', 'Sair'))
        note = 'Crie um trabalho ou retome um já salvo nesta conta.' if jobs else 'Nenhum trabalho salvo nesta conta.'
        return interface.request('buttons', 'Trabalhos', options=options, default=default,
                                 back='0', note=note, account_switch='3')
    print('\n1 | Novo trabalho')
    if jobs:
        print('2 | Continuar trabalho')
    print('3 | Trocar conta do Telegram')
    print('0 | Sair')
    return ask_choice('Escolha: ', {'0', '1', '2', '3'} if jobs else {'0', '1', '3'}, default)


def choose_account(accounts, current=None):
    keys = [key for key in accounts.known_profiles() if key != current]
    options = [(key, accounts.label(key)) for key in keys]
    if interface:
        if not options:
            return interface.request('buttons', 'Trocar conta do Telegram',
                                     note='Adicione outra conta para alternar entre os seus usuários do Telegram.',
                                     options=[(Accounts.NEW, 'Adicionar conta'), (None, 'Voltar')], back=None,
                                     default=Accounts.NEW)
        return interface.request('list', 'Trocar conta do Telegram',
                                 note='Escolha uma conta salva ou adicione outra.', options=options,
                                 search_label='Buscar conta', submit_label='Trocar conta',
                                 extra_action=(Accounts.NEW, 'Adicionar conta'))
    print('\nTROCAR CONTA DO TELEGRAM')
    for index, (_, label) in enumerate(options, 1):
        print(f'{index} | {label}')
    print('A | Adicionar conta')
    valid = {str(index) for index in range(1, len(options) + 1)}
    choice = ask_choice('Conta (Enter para voltar): ', valid | {'a', '0'}, '0')
    if choice == 'a':
        return Accounts.NEW
    return keys[int(choice) - 1] if choice != '0' else None


async def window_password_login(client):
    error = ''
    for _ in range(3):
        password = ask_text('Senha de duas etapas: ', 'Senha de duas etapas',
                            note='Informe a senha de verificação em duas etapas do Telegram.',
                            secret=True, cancel=True, error=error)
        if password is None:
            return False
        try:
            await client.sign_in(password=password)
            return True
        except errors.PasswordHashInvalidError:
            error = 'Senha incorreta. Tente novamente.'
    notice('A senha não foi aceita. Escolha um método para tentar novamente.', error=True)
    return False


async def window_phone_login(client):
    phone = ask_phone()
    if phone is None:
        return False
    await client.send_code_request(phone)
    error = ''
    for _ in range(3):
        code = ask_text('Código recebido: ', 'Código do Telegram', secret=True, cancel=True, error=error,
                        note='Digite o código enviado pelo Telegram para o número informado.')
        if code is None:
            return False
        code = ''.join(code.split())
        if not code.isascii() or not code.isdecimal():
            error = 'Digite os números do código recebido.'
            continue
        try:
            await client.sign_in(phone, code=code)
            return True
        except errors.SessionPasswordNeededError:
            return await window_password_login(client)
        except (errors.PhoneCodeInvalidError, errors.PhoneCodeEmptyError):
            error = 'Código incorreto. Confira o código e tente novamente.'
        except (errors.PhoneCodeExpiredError, errors.PhoneCodeHashEmptyError):
            notice('O código expirou. Escolha telefone para solicitar outro.', error=True)
            return False
    notice('O código não foi aceito. Escolha telefone para solicitar outro.', error=True)
    return False


async def login(client, *, can_go_back=False, note=''):
    if interface:
        notice('Conectando ao Telegram…')
    await client.connect()
    if await client.is_user_authorized():
        return True
    while True:
        back_label = 'Voltar' if can_go_back else 'Sair'
        method = ask_choice(f'Login por 1 (telefone), 2 (QR code) ou 0 ({back_label.lower()}) [1]: ',
                            {'0', '1', '2'}, '1', title='Conectar ao Telegram', note=note, back='0',
                            labels={'1': 'Entrar por telefone', '2': 'Entrar com QR code', '0': back_label})
        if method == '0':
            return False
        if method == '1':
            try:
                if interface:
                    if await window_phone_login(client):
                        return True
                else:
                    await client.start(phone=ask_phone,
                                       code_callback=lambda: getpass.getpass('Código recebido: '),
                                       password=lambda: getpass.getpass('Senha de duas etapas: '))
                    return True
            except errors.PhoneNumberInvalidError:
                notice('Número inválido. Tente novamente.', error=True)
            continue
        import qrcode
        qr = await client.qr_login()
        image = qrcode.QRCode(border=4)
        image.add_data(qr.url)
        try:
            if interface:
                if not await interface.wait_for_qr(qr, image.get_matrix()):
                    continue
            else:
                image.print_ascii(invert=True, tty=False)
                print('No Telegram do celular, acesse Configurações → Dispositivos → Conectar dispositivo.')
                await qr.wait()
            return True
        except asyncio.TimeoutError:
            notice('O QR code expirou. Escolha gerar outro ou usar telefone.', error=True)
        except errors.SessionPasswordNeededError:
            if interface:
                if await window_password_login(client):
                    return True
            else:
                try:
                    await client.sign_in(password=getpass.getpass('Senha de duas etapas: '))
                    return True
                except errors.PasswordHashInvalidError:
                    print('Senha incorreta. Escolha como tentar novamente.')


def select_job(state, jobs):
    options = []
    for number, job in enumerate(jobs, 1):
        src, dst = job['src'], job['dst']
        counts = state.counts(src, dst)
        status = 'pendente de conferência' if state.pending(src, dst) else job.get('status', 'salvo')
        sent = counts.get('enviado', 0) + counts.get('conferido_manual', 0)
        label = f"{job['source_title']} → {job['dest_title']} | {status} | {sent} enviados"
        options.append((number - 1, label))
        if not interface:
            print(f'{number} | {label} | último ID {state.last(src, dst)}')
    if interface:
        selection = interface.request('list', 'Continuar trabalho', options=options,
                                      note='Escolha um trabalho salvo para conferir ou retomar.')
        if selection is None:
            return None
        job = jobs[selection]
        report = report_path(job['src'], job['dst'], state.directory)
        if report.is_file():
            interface.publish('report', report)
        return job
    valid = {str(number) for number in range(1, len(jobs) + 1)}
    selection = ask_choice('Trabalho (Enter para voltar): ', valid | {'0'}, '0')
    return jobs[int(selection) - 1] if selection != '0' else None


async def saved_chats(client, job):
    ids = [job['src'], job['dst']]
    try:
        chats = await client.get_entity(ids)
    except ValueError:
        await client.get_dialogs()
        chats = await client.get_entity(ids)
    if [utils.get_peer_id(chat) for chat in chats] != ids:
        raise RuntimeError('O Telegram retornou conversas diferentes do trabalho salvo.')
    return chats


async def choose_destination_topic(client, dest):
    topics = {tid: topic for tid, topic in (await list_topics(client, dest)).items()
              if not getattr(topic, 'closed', False)}
    if interface:
        return interface.request('list', 'Escolher tópico de destino',
                                 options=[(tid, topic.title) for tid, topic in topics.items()],
                                 note=f'Tópicos abertos em {dest.title}.', empty='Nenhum tópico aberto.')
    ids = list(topics)
    for number, tid in enumerate(ids, 1):
        print(f'{number} | {topics[tid].title}')
    selection = ask_choice('Tópico de destino (Enter para voltar): ',
                           {'0'} | {str(i) for i in range(1, len(ids) + 1)}, '0')
    return ids[int(selection) - 1] if selection != '0' else None


def pause_requested():
    if interface:
        return interface.paused.is_set()
    if os.name != 'nt':
        return False
    import msvcrt
    while msvcrt.kbhit():
        if msvcrt.getwch().casefold() == 'p':
            return True
    return False


async def configure_job(client, state, account, saved):
    if saved:
        source, dest = await saved_chats(client, saved)
        action = 'forward'
        if saved.get('mode') == 'structure' and saved.get('status') != 'estrutura pronta':
            action = 'structure'
    else:
        source = await choose_chat(client)
        if source is None:
            return None
        forum = getattr(source, 'forum', False)
        protected = getattr(source, 'noforwards', False)
        if protected:
            notice('Encaminhamento bloqueado pelo Telegram para esta origem.', error=True)
            if not forum:
                return None
        if forum:
            valid = {'0', '2'} if protected else {'0', '1', '2', '3'}
            if not protected:
                print('1 | Criar grupo e encaminhar mensagens')
                print('3 | Encaminhar para fórum existente')
            print('2 | Criar grupo e tópicos')
            choice = ask_choice('Operação (Enter para voltar): ', valid, '0', title='Operação do fórum',
                                note=source.title, back='0',
                                labels={'1': 'Criar grupo e encaminhar', '3': 'Usar grupo existente',
                                        '2': 'Criar só a estrutura', '0': 'Voltar'})
        else:
            choice = ask_choice('1 para encaminhar para um tópico existente (Enter para voltar): ',
                                {'0', '1'}, '0', title='Encaminhar para um fórum', note=source.title, back='0',
                                labels={'1': 'Escolher grupo de destino', '0': 'Voltar'})
            if choice == '1':
                choice = '3'
        if choice == '0':
            return None
        action = 'structure' if choice == '2' else 'forward'
        dest = None
        if choice == '3':
            dest = await choose_chat(client, source=False, excluded=utils.get_peer_id(source))
            if dest is None:
                return None
    src = utils.get_peer_id(source)
    dst = utils.get_peer_id(dest) if dest else None
    if src == dst:
        raise RuntimeError('Origem e destino são iguais.')
    if action == 'forward' and getattr(source, 'noforwards', False):
        notice('A origem bloqueia encaminhamentos. Selecione outra origem.', error=True)
        return None
    if dest and not saved:
        saved = next((job for job in state.jobs() if (job['src'], job['dst']) == (src, dst)), None)
        if saved:
            notice('Já existe um trabalho para este par. Abra-o em Continuar trabalho.', error=True)
            return None
    previous = saved.get('policy', {}) if saved else {}
    forum = getattr(source, 'forum', False)
    flat_job = bool(previous.get('flat_topic') or previous.get('new_topic_title'))
    if saved and flat_job == bool(forum):
        raise RuntimeError('A origem mudou de tipo desde a criação do trabalho.')
    if dest:
        title = dest.title
    else:
        default_title = source.title[:100]
        title = ask_text(f'Nome do grupo [{default_title}]: ', 'Nome do novo grupo',
                         note='O grupo será criado como um fórum privado.', default=default_title, cancel=True)
        if title is None:
            return None
        title = title.strip() or default_title
        if len(title) > 128:
            notice('Digite um nome com até 128 caracteres.', error=True)
            return None
    flat_topic = None
    new_topic_title = previous.get('new_topic_title')
    if forum:
        topics = await list_topics(client, source)
        if dest and not state.pending(src, dst) and not state.mapping(src, dst):
            if any(i != 1 for i in await list_topics(client, dest)):
                notice('O destino já tem tópicos sem vínculo. Escolha um fórum vazio.', error=True)
                return None
    else:
        flat_topic = previous.get('flat_topic') or state.mapping(src, dst).get(1)
        if not flat_topic and not new_topic_title:
            choice = ask_choice('1 para criar um tópico, 2 para usar um existente ou Enter para voltar: ',
                                {'0', '1', '2'}, '0', title='Tópico de destino', note=dest.title, back='0',
                                labels={'1': 'Criar tópico novo', '2': 'Usar tópico existente',
                                        '0': 'Voltar'})
            if choice == '0':
                return None
            if choice == '1':
                default_title = source.title[:100]
                new_topic_title = ask_text(f'Nome do novo tópico [{default_title}]: ', 'Nome do novo tópico',
                                           note=f'O tópico será criado em {dest.title} após a confirmação.',
                                           default=default_title, cancel=True)
                if new_topic_title is None:
                    return None
                new_topic_title = new_topic_title.strip() or default_title
                if len(new_topic_title) > 128:
                    notice('Use um nome com até 128 caracteres.', error=True)
                    return None
            else:
                flat_topic = await choose_destination_topic(client, dest)
                if not flat_topic:
                    return None
        if flat_topic:
            target = (await list_topics(client, dest)).get(flat_topic)
            if target is None or getattr(target, 'closed', False):
                notice('O tópico escolhido está fechado ou indisponível.', error=True)
                return None
            target_label = target.title
        else:
            target_label = f'{new_topic_title} (novo tópico)'
    while True:
        if forum:
            policy = simple_policy(topics, previous or None)
            if policy is None:
                return None
            names = [topics[tid].title for tid in policy['selected']]
        else:
            policy = {'selected': [1], 'flat_topic': flat_topic, 'media_only': False}
            if new_topic_title:
                policy['new_topic_title'] = new_topic_title
            names = [f'{source.title} → {target_label}']
        if action == 'forward':
            default = 's' if previous.get('hide_author') else 'n'
            policy['hide_author'] = ask_choice(
                f'Ocultar autoria, se autorizado? [{default.upper()}]: ', {'s', 'n'}, default,
                title='Autoria das mensagens',
                labels={'n': 'Manter autoria', 's': 'Ocultar autoria, se autorizado'}) == 's'
        public = dest is not None and public_chat(dest)
        visibility = 'público' if public else 'privado'
        checkpoint = state.last(src, dst) if dest else 0
        operation = 'Criar estrutura' if action == 'structure' else 'Encaminhar mensagens'
        confirm = 'publico' if public else 's'
        if interface:
            facts = [('Origem', source.title), ('Destino', title), ('Visibilidade', visibility.capitalize()),
                     ('Operação', operation)]
            if action == 'forward':
                facts.append(('Autoria', 'Oculta' if policy['hide_author'] else 'Mantida'))
            if checkpoint:
                facts.append(('Retomar após ID', str(checkpoint)))
            answer = interface.request(
                'confirm', 'Confirmar trabalho', facts=facts, details=names, back='n',
                verification='PUBLICO' if public else '',
                options=[(confirm, 'Autorizar envio público' if public else 'Confirmar trabalho'),
                         ('v', 'Revisar tópicos' if forum else 'Rever autoria'), ('n', 'Voltar')])
        else:
            print(f'\n{source.title} → {title} | destino {visibility}')
            print('Operação:', operation.lower())
            for name in names:
                print(f'  - {name}')
            if checkpoint:
                print(f'O envio continua após o ID {checkpoint}.')
            answer = ask_choice(
                f'Digite {confirm.upper()} para confirmar e autorizar, V para revisar ou Enter para voltar: ',
                {confirm, 'v', 'n'}, 'n')
        if answer == 'n':
            return None
        if answer == confirm:
            break
        previous = policy
    # Termine a criação e grave o novo grupo antes de atender ao fechamento da janela.
    with interface.finish_before_close() if interface else nullcontext():
        if dest is None:
            if interface:
                notice('Criando o fórum de destino…')
            dest = await create_group(client, title)
        job = {'account': account, 'src': src, 'dst': utils.get_peer_id(dest),
               'source_title': source.title, 'dest_title': dest.title, 'policy': policy,
               'status': 'em andamento', 'mode': action}
        state.save_job(job)
    return source, dest, job, action


async def ensure_flat_destination(client, state, source, dest, job):
    policy = job['policy']
    if not policy.get('new_topic_title') or policy.get('flat_topic'):
        return
    if getattr(source, 'noforwards', False):
        raise RuntimeError('A origem bloqueia encaminhamentos.')
    src, dst = job['src'], job['dst']
    pending = state.pending(src, dst)
    if pending and pending[0] == 'topic':
        await resolve_pending(client, state, source, dest)
    topic_id = state.mapping(src, dst).get(1)
    if not topic_id:
        title = policy['new_topic_title']
        target_topics = await list_topics(client, dest)
        state.begin(src, dst, 'topic', {'topic': 1, 'title': title, 'before': list(target_topics)})
        topic_id = await new_topic(client, src, dst, dest, SimpleNamespace(id=1, title=title))
        state.map(src, dst, 1, topic_id, title, complete=True)
    policy['flat_topic'] = topic_id
    state.save_job(job)


async def run_job(client, state, source, dest, job, action):
    src, dst, policy = job['src'], job['dst'], job['policy']
    report_written = False
    try:
        if action == 'structure':
            if interface:
                interface.publish('running', (action, source.title, dest.title, state.last(src, dst)))
            await resolve_pending(client, state, source, dest)
            await reconcile(client, state, source, dest, policy)
            job['status'] = 'estrutura pronta'
            notice('Estrutura pronta. Use Continuar trabalho para encaminhar depois.')
            return
        if interface and policy.get('new_topic_title') and not policy.get('flat_topic'):
            notice('Preparando o tópico de destino…')
        await ensure_flat_destination(client, state, source, dest, job)
        while True:
            report_written = False
            if interface:
                interface.paused.clear()
                interface.publish('running', (action, source.title, dest.title, state.last(src, dst)))
            else:
                print('Encaminhando. Pressione P para pausar entre operações no Windows.')
            while True:
                try:
                    result = await migrate(client, state, source, dest, policy=policy,
                                           pause_requested=pause_requested)
                    break
                except errors.FloodWaitError as error:
                    log.info('Telegram solicitou espera de %s segundos.', error.seconds)
                    await asyncio.sleep(error.seconds + 2)
                    if interface and pause_requested():
                        result = False
                        break
            job['status'] = 'pausado' if result is False else 'rodada concluída'
            state.save_job(job)
            if interface:
                export(state, src, dst)
                report_written = True
                counts = state.counts(src, dst)
                sent = counts.get('enviado', 0) + counts.get('conferido_manual', 0)
                summary = [('Enviadas', str(sent)), ('Ignoradas', str(sum(counts.values()) - sent)),
                           ('Último ID registrado', str(state.last(src, dst)))]
                choice = interface.request(
                    'buttons', 'Rodada pausada' if result is False else 'Rodada concluída',
                    note='Progresso salvo. Os totais incluem as rodadas anteriores deste trabalho.',
                    facts=summary, options=[('1', 'Buscar novas mensagens'), ('0', 'Voltar ao início')], back='0')
            else:
                print('Progresso salvo.')
                choice = ask_choice('1 para buscar novas mensagens ou Enter para voltar: ', {'0', '1'}, '0')
            if choice == '0':
                return
    finally:
        state.save_job(job)
        if not report_written:
            export(state, src, dst)


@asynccontextmanager
async def telegram_session(path, credentials):
    client = TelegramClient(str(path), *credentials, device_model='SYMBOT', flood_sleep_threshold=0,
                            request_retries=2, connection_retries=3)
    try:
        yield client
    finally:
        with interface.finish_before_close(cleanup=True) if interface else nullcontext():
            await client.disconnect()


def account_label(user):
    full_name = ' '.join(part for part in (user.first_name, getattr(user, 'last_name', None)) if part)
    name = ' '.join(full_name.split())
    username = getattr(user, 'username', None)
    identity = f'@{username}' if username else f'ID {user.id}'
    return f'{name} · {identity}' if name else identity


def import_legacy_job(state, account_id):
    path = state.directory / 'ultimo_trabalho.json'
    if not path.is_file():
        return
    legacy = json.loads(path.read_text(encoding='utf-8'))
    if legacy.get('account') not in (None, account_id):
        raise RuntimeError('O trabalho salvo pertence a outra conta.')
    key = legacy['src'], legacy['dst']
    if all((job['src'], job['dst']) != key for job in state.jobs()):
        state.save_job(legacy)


async def work_menu(client, state, accounts, profile, account_id):
    while True:
        jobs = state.jobs()
        choice = menu(jobs)
        if choice == '0':
            return None
        if choice == '3':
            target = choose_account(accounts, current=profile)
            if target is None:
                continue
            if interface:
                interface.publish('switching_account', None)
            return target
        saved = select_job(state, jobs) if choice == '2' else None
        if choice == '2' and saved is None:
            continue
        try:
            work = await configure_job(client, state, account_id, saved)
            if work:
                await run_job(client, state, *work)
        except (RuntimeError, ValueError, errors.RPCError) as error:
            log.exception('Operação interrompida: %s', error)
            notice(f'Operação interrompida. {error}', error=True)


async def run_profile(accounts, profile, credentials):
    async with telegram_session(accounts.session(profile), credentials) as client:
        try:
            await client.connect()
            me = await client.get_me()
        except (errors.AuthKeyUnregisteredError, errors.AuthKeyDuplicatedError,
                errors.SessionExpiredError, errors.SessionRevokedError):
            return LOGIN_REQUIRED
        if me is None:
            return LOGIN_REQUIRED
        if accounts.expected_id(profile) not in (None, me.id):
            notice('A sessão salva pertence a outra conta. Faça login com a conta escolhida.', error=True)
            return LOGIN_REQUIRED
        state = State(accounts.directory(profile) / 'progresso.sqlite3')
        try:
            state.bind_account(me.id)
            if profile == Accounts.PRIMARY:
                import_legacy_job(state, me.id)
            label = account_label(me)
            accounts.remember(profile, me.id, label)
            if interface:
                interface.publish('connected', label)
            else:
                print(f'Conectado como {label}')
            return await work_menu(client, state, accounts, profile, me.id)
        finally:
            state.db.close()


async def authenticate_profile(accounts, profile, credentials, *, can_go_back):
    new_account = profile == Accounts.NEW
    expected = None if new_account else accounts.expected_id(profile)
    note = 'Entre com a conta do Telegram que você quer adicionar.' if new_account else ''
    if expected is not None:
        note = f'Entre com {accounts.label(profile)} para acessar os trabalhos desta conta.'
    # Só instale a sessão depois que o Telegram confirmar a identidade e fechar o SQLite do Telethon.
    with TemporaryDirectory(dir=accounts.root, prefix='.login-') as folder:
        temporary = Path(folder) / 'telegram.session'
        async with telegram_session(temporary, credentials) as client:
            if not await login(client, can_go_back=can_go_back, note=note):
                return None
            me = await client.get_me()
            if me is None:
                notice('O Telegram não confirmou a identidade da sessão. Tente entrar novamente.', error=True)
                return None
            if expected not in (None, me.id):
                notice('Esse login é de outra conta. Use a conta escolhida para acessar os trabalhos salvos.', error=True)
                return None
        if new_account:
            profile = Accounts.PRIMARY if accounts.expected_id(Accounts.PRIMARY) == me.id else str(me.id)
        session = accounts.session(profile)
        owner = State.saved_account(session.parent / 'progresso.sqlite3')
        if owner not in (None, me.id):
            raise RuntimeError('O progresso salvo pertence a outra conta.')
        session.parent.mkdir(parents=True, exist_ok=True)
        temporary.replace(session)
    return profile


async def open_profile(accounts, profile, credentials):
    if profile != Accounts.NEW and accounts.session(profile).is_file():
        result = await run_profile(accounts, profile, credentials)
        if result is not LOGIN_REQUIRED:
            return result
    connected = await authenticate_profile(accounts, profile, credentials,
                                           can_go_back=bool(accounts.known_profiles()))
    if connected is None:
        return LOGIN_REQUIRED
    return await run_profile(accounts, connected, credentials)


async def main():
    print('\nSYMBOT | Migração no Telegram')
    credentials = config()
    accounts = Accounts(DATA)
    profile, previous = accounts.active, None
    while profile is not None:
        try:
            result = await open_profile(accounts, profile, credentials)
        except (OSError, RuntimeError, sqlite3.Error, errors.RPCError) as error:
            if previous is None:
                raise
            reason = type(error).__name__
            log.warning('Falha ao trocar a conta do Telegram (%s).', reason)
            notice(f'Falha ao conectar à conta escolhida ({reason}). Voltando à conta anterior.', error=True)
            result = LOGIN_REQUIRED
        if result is LOGIN_REQUIRED:
            if previous is not None:
                profile, previous = previous, None
            else:
                profile = choose_account(accounts) if accounts.known_profiles() else None
        else:
            previous, profile = accounts.active, result


if __name__=='__main__':
    setup_logging()
    try:
        with single_instance(): asyncio.run(main())
    except KeyboardInterrupt: print('\nInterrompido. Progresso confirmado salvo.')
    except Exception as e:
        log.exception('%s: %s',type(e).__name__,e)
        print('\nOperação interrompida. Consulte dados/robo.log e confira o destino antes de retomar.')
        print('Se o problema for o API ID/Hash, feche o robô e renomeie dados/config.json para config-antigo.json.')
        sys.exit(1)
