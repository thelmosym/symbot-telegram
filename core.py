"""Rotinas independentes da rede."""
import hashlib
import sqlite3
import json
import os
from contextlib import closing
from pathlib import Path


def save_json(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    temp.replace(path)


def random_id(*parts):
    return int.from_bytes(hashlib.blake2b('|'.join(map(str, parts)).encode(), digest_size=8).digest(), 'little', signed=True) or 1


def topic_of(message, known_ids):
    header = getattr(message, 'reply_to', None)
    if header is None:
        return 1
    top = getattr(header, 'reply_to_top_id', None)
    parent = getattr(header, 'reply_to_msg_id', None)
    if getattr(header, "reply_to_peer_id", None) is not None and not getattr(header, "forum_topic", False):
        return 1
    if getattr(header, "forum_topic", False):
        return top or parent or 0  # 0 = ambíguo; nunca envia ao Geral por engano
    if top in known_ids:
        return top
    if parent in known_ids:
        return parent
    return 1


class State:
    def __init__(self, path):
        self.directory = Path(os.fsdecode(path)).parent
        self.db = sqlite3.connect(path)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS jobs (src INTEGER, dst INTEGER, data TEXT NOT NULL, updated INTEGER NOT NULL, PRIMARY KEY(src,dst));
        CREATE TABLE IF NOT EXISTS progress (src INTEGER, dst INTEGER, last_id INTEGER NOT NULL, PRIMARY KEY(src,dst));
        CREATE TABLE IF NOT EXISTS topics (src INTEGER, dst INTEGER, source_topic INTEGER, dest_topic INTEGER, title TEXT, PRIMARY KEY(src,dst,source_topic));
        CREATE TABLE IF NOT EXISTS owner (id INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS pending (src INTEGER, dst INTEGER, kind TEXT, payload TEXT, PRIMARY KEY(src,dst));
        CREATE TABLE IF NOT EXISTS delivery (src INTEGER,dst INTEGER,msg INTEGER,dest_msg INTEGER,PRIMARY KEY(src,dst,msg));
        CREATE TABLE IF NOT EXISTS audit (src INTEGER, dst INTEGER, msg INTEGER, status TEXT, topic INTEGER, detail TEXT, PRIMARY KEY(src,dst,msg));
        ''')

    @staticmethod
    def saved_account(path):
        if not path.is_file():
            return None
        uri = path.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as db:
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='owner'").fetchone()
            row = db.execute('SELECT id FROM owner').fetchone() if exists else None
        return row[0] if row else None

    def bind_account(self, account):
        with self.db:
            row=self.db.execute('SELECT id FROM owner').fetchone()
            if row and row[0]!=account:
                raise RuntimeError('O progresso pertence a outra conta. Consulte o manual.')
            if not row: self.db.execute('INSERT INTO owner VALUES (?)',(account,))
    def pending(self,src,dst):
        row=self.db.execute('SELECT kind,payload FROM pending WHERE src=? AND dst=?',(src,dst)).fetchone()
        return (row[0],json.loads(row[1])) if row else None
    def jobs(self):
        rows = self.db.execute('SELECT data FROM jobs ORDER BY updated DESC, rowid DESC')
        return [json.loads(data) for (data,) in rows]

    def save_job(self, job):
        with self.db:
            self.db.execute(
                "INSERT INTO jobs VALUES (?,?,?,unixepoch()) "
                "ON CONFLICT(src,dst) DO UPDATE SET data=excluded.data, updated=excluded.updated",
                (job['src'], job['dst'], json.dumps(job)),
            )

    def begin(self,src,dst,kind,payload):
        with self.db:
            self.db.execute('INSERT INTO pending VALUES (?,?,?,?)',(src,dst,kind,json.dumps(payload)))
    def clear(self,src,dst):
        with self.db: self.db.execute('DELETE FROM pending WHERE src=? AND dst=?',(src,dst))
    def update_pending(self,src,dst,payload):
        with self.db: self.db.execute('UPDATE pending SET payload=? WHERE src=? AND dst=?',(json.dumps(payload),src,dst))
    def last(self, src, dst):
        row = self.db.execute('SELECT last_id FROM progress WHERE src=? AND dst=?',(src,dst)).fetchone()
        return row[0] if row else 0
    def mapping(self, src, dst):
        return {r[0]:r[1] for r in self.db.execute('SELECT source_topic,dest_topic FROM topics WHERE src=? AND dst=?',(src,dst))}
    def map(self, src,dst,source_topic,dest_topic,title,complete=False):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO topics VALUES (?,?,?,?,?)',(src,dst,source_topic,dest_topic,title))
            if complete: self.db.execute('DELETE FROM pending WHERE src=? AND dst=?',(src,dst))
    def finish(self,src,dst,ids,status,topic,detail='',confirmed=None,complete=False):
        with self.db:
            self.db.executemany('INSERT OR REPLACE INTO audit VALUES (?,?,?,?,?,?)',[(src,dst,m,status,topic,detail) for m in ids])
            self.db.execute('INSERT INTO progress VALUES (?,?,?) ON CONFLICT(src,dst) DO UPDATE SET last_id=max(last_id,excluded.last_id)',(src,dst,max(ids)))
            if confirmed: self.db.executemany('INSERT OR REPLACE INTO delivery VALUES (?,?,?,?)',[(src,dst,int(m),int(d)) for m,d in confirmed.items()])
            if complete: self.db.execute('DELETE FROM pending WHERE src=? AND dst=?',(src,dst))
    def counts(self,src,dst):
        return dict(self.db.execute('SELECT status,count(*) FROM audit WHERE src=? AND dst=? GROUP BY status',(src,dst)))


class Accounts:
    PRIMARY = 'principal'
    NEW = 'nova'

    def __init__(self, root):
        self.root = root
        self.folders = root / 'contas'
        self.index = root / 'contas.json'
        saved = json.loads(self.index.read_text(encoding='utf-8')) if self.index.is_file() else {}
        self.profiles = saved.get('profiles', {})
        active = saved.get('active', self.PRIMARY)
        self.active = active if active in self.profiles else self.PRIMARY

    @staticmethod
    def _account_key(key):
        return isinstance(key, str) and key.isascii() and key.isdecimal() and not key.startswith('0')

    def directory(self, key):
        if key == self.PRIMARY:
            return self.root
        if not self._account_key(key):
            raise ValueError('Perfil de conta inválido.')
        return self.folders / key

    def session(self, key):
        return self.directory(key) / 'telegram.session'

    def known_profiles(self):
        keys = {key for key in self.profiles if key == self.PRIMARY or self._account_key(key)}
        if self.folders.is_dir():
            keys.update(path.name for path in self.folders.iterdir()
                        if self._account_key(path.name) and (path / 'telegram.session').is_file())
        if any((self.root / name).is_file() for name in ('telegram.session', 'progresso.sqlite3', 'ultimo_trabalho.json')):
            keys.add(self.PRIMARY)
        return sorted(keys, key=lambda key: (key != self.PRIMARY, self.label(key).casefold()))

    def label(self, key):
        profile = self.profiles.get(key, {})
        return profile.get('label') or ('Conta principal' if key == self.PRIMARY else f'Conta {key}')

    def expected_id(self, key):
        if key != self.PRIMARY:
            return int(key)
        owner = State.saved_account(self.root / 'progresso.sqlite3')
        if owner is not None:
            return owner
        legacy = self.root / 'ultimo_trabalho.json'
        if legacy.is_file():
            account = json.loads(legacy.read_text(encoding='utf-8')).get('account')
            if account is not None:
                return account
        return self.profiles.get(key, {}).get('id')

    def remember(self, key, account_id, label):
        profile = {'id': account_id, 'label': label}
        if self.active == key and self.profiles.get(key) == profile:
            return
        profiles = {**self.profiles, key: profile}
        save_json(self.index, {'active': key, 'profiles': profiles})
        self.profiles = profiles
        self.active = key


def normalize_br_phone(value):
    """Aceita DDD + telefone brasileiro ou número internacional com +."""
    import re
    raw=value.strip()
    if not re.fullmatch(r'\+?[\d\s().-]+', raw, flags=re.ASCII):
        raise ValueError('Use apenas números, DDD e código do país.')
    digits=re.sub(r'\D','',raw)
    if raw.startswith('+'):
        result=digits
    elif len(digits) in (10,11):
        result='55'+digits
    elif digits.startswith('55') and len(digits) in (12,13):
        result=digits
    else:
        raise ValueError('Informe DDD + número brasileiro ou número internacional com +.')
    if not 8<=len(result)<=15 or result.startswith('0') or (result.startswith('55') and len(result) not in (12,13)):
        raise ValueError('Confira o DDD e o número completo.')
    return '+'+result


def suggested_topics(topics):
    """Sugestão conservadora, sempre exibida para revisão pelo operador."""
    import re, unicodedata
    excluded={'geral','general','chat','bate papo','conversa','conversas','grupo aberto','grupos abertos','chat geral','grupo geral','discussao','discussoes','suporte','off topic','offtopic','conversa livre','chat livre','bate papo geral'}
    chosen=[]
    for tid,t in sorted(topics.items()):
        name=unicodedata.normalize('NFKD',t.title.lower())
        name=''.join(c for c in name if not unicodedata.combining(c))
        name=' '.join(re.findall(r'[a-z0-9]+',name))
        if tid!=1 and name not in excluded and not any(name.startswith(x+' ') for x in ('chat geral','bate papo','grupo aberto','grupos abertos','conversas','suporte')):
            chosen.append(tid)
    return chosen


def parse_selection(value, displayed, current):
    """Números exibidos (não IDs): aceita listas e intervalos; - remove."""
    import re
    value=value.strip().lower()
    if value=='todos': return set(displayed)
    if value=='nenhum': return set()
    remove=value.startswith('-')
    value=value[1:] if remove else value
    if not re.fullmatch(r'\d+(?:\s*-\s*\d+)?(?:[ ,;]+\d+(?:\s*-\s*\d+)?)*',value):
        raise ValueError('Use números da lista, ex.: 2,4,6-9 ou -1,3.')
    numbers=set()
    for item in re.split(r'[ ,;]+',re.sub(r'\s*-\s*','-',value)):
        a,*b=map(int,item.split('-'))
        end=b[0] if b else a
        if not 1<=a<=end<=len(displayed): raise ValueError('Número ou intervalo fora da lista.')
        numbers.update(range(a,end+1))
    ids={displayed[n-1] for n in numbers}
    return set(current)-ids if remove else ids


def has_content(message):
    """Filtro opcional e simples: mídia ou link; não é classificador semântico."""
    import re
    media=getattr(message,'media',None)
    if media is not None and type(media).__name__ in {'MessageMediaPhoto','MessageMediaDocument','MessageMediaWebPage','MessageMediaPoll'}:
        return True
    if any(type(e).__name__ in {'MessageEntityUrl','MessageEntityTextUrl'} for e in (getattr(message,'entities',None) or [])):
        return True
    return bool(re.search(r'(?i)(?:https?://|www\.|t\.me/|magnet:\?)',getattr(message,'message','') or ''))
