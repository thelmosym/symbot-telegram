"""Testes com Telegram simulado; não conectam nem enviam mensagens reais."""
import asyncio
import datetime as dt
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as N, ModuleType
from unittest.mock import patch, AsyncMock

# Stub apenas se a dependência não estiver instalada (testes de lógica offline).
if importlib.util.find_spec('telethon') is None:
    fake=ModuleType('telethon')
    fake.TelegramClient=object
    fake.functions=N(messages=N(),channels=N())
    fake.types=N()
    fake.errors=N()
    fake.utils=N()
    sys.modules['telethon']=fake
import robo
from core import State, random_id, topic_of
class Message(N): pass
class Service(N): pass
class Update(N): pass
class RPCError(Exception): pass
class ChatForwardsRestrictedError(RPCError): pass
class FloodWaitError(RPCError): pass
class SlowModeWaitError(RPCError): pass
class Request(N): pass
NOW=dt.datetime.now(dt.timezone.utc)
OLD=NOW-dt.timedelta(minutes=5)
def msg(i,tid=1,album=None,date=OLD,protected=False):
    return Message(id=i,date=date,grouped_id=album,noforwards=protected,reply_to=None if tid==1 else N(forum_topic=True,reply_to_msg_id=tid))
class Client:
    def __init__(self,messages=(),partial=False,fail=None): self.messages=messages; self.partial=partial; self.fail=fail; self.sent=[]
    async def __call__(self,req):
        self.sent.append(req)
        if self.fail: raise self.fail
        return N(updates=[Update(random_id=r,id=1000+i) for i,r in enumerate(req.random_id[:1] if self.partial else req.random_id)])
    async def get_entity(self,e): return e
    async def iter_messages(self,source,**kw):
        for m in self.messages:
            if m.id>kw['min_id']: yield m
class Flow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.state=State(Path(self.tmp.name)/'test.db')
        self.src=N(id=10,forum=True); self.dst=N(id=20,forum=True)
        self.topics={1:N(title='Geral'),30:N(title='Fotos')}; self.mapping={1:1,30:300}
        self.state.map(10,20,1,1,'Geral'); self.state.map(10,20,30,300,'Fotos')
        self.patchers=[patch.object(robo,'types',N(Message=Message,MessageService=Service,UpdateMessageID=Update)),patch.object(robo,'utils',N(get_peer_id=lambda e:e.id)),patch.object(robo,'functions',N(messages=N(ForwardMessagesRequest=Request))),patch.object(robo,'errors',N(RPCError=RPCError,FloodWaitError=FloodWaitError,SlowModeWaitError=SlowModeWaitError)),patch.object(robo,'DELAY',0),patch.object(robo,'reconcile',AsyncMock(return_value=(self.mapping,self.topics)))]
        for p in self.patchers:p.start()
    async def asyncTearDown(self):
        for p in reversed(self.patchers):p.stop()
        self.state.db.close(); self.tmp.cleanup()
    async def forward(self,c,b): await robo.forward_batch(c,self.state,self.src,self.dst,self.mapping,self.topics,b)
    async def migrate(self,c,limit=0): await robo.migrate(c,self.state,self.src,self.dst,limit)
    async def test_pause_between_album_and_next_message(self):
        client = Client([msg(40, 30, 7), msg(41, 30, 7), msg(42)])
        result = await robo.migrate(client, self.state, self.src, self.dst,
                                    pause_requested=lambda: bool(client.sent))
        self.assertIs(result, False)
        self.assertEqual([request.id for request in client.sent], [[40, 41]])
        self.assertEqual(self.state.last(10, 20), 41)

    async def test_album_and_routing(self):
        c=Client(); await self.forward(c,[msg(40,30,7),msg(41,30,7)])
        self.assertEqual(c.sent[0].id,[40,41]); self.assertEqual(c.sent[0].top_msg_id,300)
        self.assertEqual(self.state.last(10,20),41); self.assertIsNone(self.state.pending(10,20))
        self.assertEqual(self.state.db.execute('SELECT msg,dest_msg FROM delivery ORDER BY msg').fetchall(),[(40,1000),(41,1001)])
    async def test_general(self):
        c=Client(); await self.forward(c,[msg(40)]); self.assertIsNone(c.sent[0].top_msg_id)
    async def test_unknown_topic(self):
        c=Client()
        with self.assertRaises(RuntimeError): await self.forward(c,[msg(40,99)])
        self.assertFalse(c.sent); self.assertEqual(self.state.last(10,20),0)
    async def test_protected(self):
        c=Client(); await self.forward(c,[msg(40,30,protected=True)])
        self.assertFalse(c.sent); self.assertEqual(self.state.counts(10,20),{'protegido':1})
    async def test_server_protection(self):
        c=Client(fail=ChatForwardsRestrictedError()); await self.forward(c,[msg(40)])
        self.assertIsNone(self.state.pending(10,20)); self.assertEqual(self.state.counts(10,20),{'protegido':1})
    async def test_partial_confirmation(self):
        c=Client(partial=True)
        with self.assertRaises(RuntimeError): await self.forward(c,[msg(40,30,7),msg(41,30,7)])
        self.assertEqual(self.state.last(10,20),0); self.assertEqual(self.state.pending(10,20)[1]['confirmed'],{'40':1000})
        with patch('builtins.input',return_value='REPETIR'),self.assertRaises(RuntimeError): await robo.resolve_pending(c,self.state,self.src,self.dst)
        self.assertIsNotNone(self.state.pending(10,20))
    async def test_connection_loss(self):
        c=Client(fail=ConnectionError('offline'))
        with self.assertRaises(ConnectionError): await self.forward(c,[msg(40)])
        self.assertEqual(self.state.last(10,20),0); self.assertIsNotNone(self.state.pending(10,20))
        with patch('builtins.input',return_value='REPETIR'): await robo.resolve_pending(c,self.state,self.src,self.dst)
        self.assertIsNone(self.state.pending(10,20))
    async def test_gui_forward_failure_identifies_the_album(self):
        client = Client([msg(40, 30, 7), msg(41, 30, 7)], fail=ConnectionError('offline'))
        with patch.object(robo, 'interface', N(publish=lambda *_: None)):
            with self.assertRaisesRegex(RuntimeError, r'IDs de origem 40, 41.*offline'):
                await self.migrate(client)
        self.assertEqual(self.state.last(10, 20), 0)
        self.assertEqual(self.state.pending(10, 20)[1]['ids'], [40, 41])

    async def test_recent_album_deferred(self):
        c=Client([msg(40,30,7),msg(41,30,7,NOW)])
        await self.migrate(c); self.assertFalse(c.sent); self.assertEqual(self.state.last(10,20),0)
        c.messages=[msg(40,30,7),msg(41,30,7)]; await self.migrate(c); self.assertEqual(c.sent[0].id,[40,41])
    async def test_resume_no_repeat(self):
        c=Client([msg(40),msg(41,30,7),msg(42,30,7),msg(43)])
        await self.migrate(c,1); await self.migrate(c); await self.migrate(c)
        self.assertEqual([r.id for r in c.sent],[[40],[41,42],[43]])
    async def test_service_and_unavailable(self):
        c=Client([Service(id=39,date=OLD),N(id=40),msg(41)])
        await self.migrate(c); self.assertEqual(self.state.counts(10,20),{'servico':1,'inacessivel':1,'enviado':1})
    async def test_conflicting_album(self):
        c=Client()
        with self.assertRaises(RuntimeError): await self.forward(c,[msg(40,30,7),msg(41,1,7)])
        self.assertFalse(c.sent)
    async def test_manual_confirm(self):
        self.state.begin(10,20,'forward',{'ids':[40],'topic':30,'dest_topic':300,'confirmed':{}})
        with patch('builtins.input',return_value='TODAS'): await robo.resolve_pending(Client(),self.state,self.src,self.dst)
        self.assertEqual(self.state.counts(10,20),{'conferido_manual':1})
        self.assertEqual(self.state.last(10,20),40)
    async def test_same_group_blocked(self):
        with self.assertRaises(RuntimeError): await robo.migrate(Client(),self.state,self.src,self.src)
    async def test_account_binding(self):
        self.state.bind_account(111); self.state.bind_account(111)
        with self.assertRaises(RuntimeError): self.state.bind_account(222)
    async def test_topic_ambiguity(self):
        self.assertEqual(topic_of(N(reply_to=N(forum_topic=True)),{1,30}),0)
        self.assertEqual(topic_of(N(reply_to=N(forum_topic=False,reply_to_peer_id=N(),reply_to_msg_id=30)),{1,30}),1)
class TopicFlow(unittest.IsolatedAsyncioTestCase):
    async def test_pagination_and_general_fallback(self):
        a=N(id=30,title='A',top_message=31,date=OLD)
        b=N(id=40,title='B',top_message=41,date=OLD)
        g=N(id=1,title='Geral')
        calls=[]
        async def fake_call(c,req):
            calls.append(req)
            if req.name=='GetForumTopicsByIDRequest': return N(topics=[g])
            return N(topics=[a] if len(calls)==1 else [b],count=2,order_by_create_date=True,messages=[])
        with patch.object(robo,'forum_request',side_effect=lambda name,peer,**kw:N(name=name,**kw)),patch.object(robo,'call',side_effect=fake_call),patch.object(robo.asyncio,'sleep',new=AsyncMock()):
            out=await robo.list_topics(None,None)
        self.assertEqual(set(out),{1,30,40});self.assertEqual(calls[1].offset_topic,30)
    async def test_repeated_cursor_stops(self):
        a=N(id=30,title='A',top_message=31,date=OLD)
        with patch.object(robo,'forum_request',return_value=None),patch.object(robo,'call',new=AsyncMock(return_value=N(topics=[a],count=3,order_by_create_date=True,messages=[]))),patch.object(robo.asyncio,'sleep',new=AsyncMock()):
            with self.assertRaises(RuntimeError): await robo.list_topics(None,None)
    async def test_duplicate_names_mapped_by_id(self):
        with tempfile.TemporaryDirectory() as d:
            st=State(Path(d)/'db');src=N(id=10);dst=N(id=20)
            origins={1:N(title='Geral'),30:N(title='Mesmo'),40:N(title='Mesmo')}
            targets={1:N(title='Geral')}
            with patch.object(robo,'utils',N(get_peer_id=lambda e:e.id)),patch.object(robo,'list_topics',new=AsyncMock(side_effect=[origins,targets])),patch.object(robo,'new_topic',new=AsyncMock(side_effect=[300,400])),patch.object(robo,'DELAY',0):
                mapping,_=await robo.reconcile(None,st,src,dst)
            self.assertEqual(mapping,{1:1,30:300,40:400});self.assertIsNone(st.pending(10,20));st.db.close()
if __name__=='__main__': unittest.main()
