"""Testes da seleção, privacidade e filtro. Sem conexão real."""
import unittest
from types import SimpleNamespace as N
from unittest.mock import patch, AsyncMock
import tempfile
from pathlib import Path
from core import normalize_br_phone, suggested_topics, parse_selection, has_content, State
import test_fluxo as tf
import robo

class Selection(unittest.TestCase):
    def test_phone(self):
        for value in ('(11) 98765-4321','+55 11 98765-4321','5511987654321'):
            self.assertEqual(normalize_br_phone(value),'+5511987654321')
        self.assertEqual(normalize_br_phone('+1 202 555 0100'),'+12025550100')
        with self.assertRaises(ValueError): normalize_br_phone('abc')
    def test_suggestions(self):
        topics={1:N(title='Renomeado'),2:N(title='🎁 Cursos'),3:N(title='💬 GRUPOS ABERTOS'),4:N(title='Bate-papo'),5:N(title='Sistemas PHP')}
        self.assertEqual(suggested_topics(topics),[2,5])
    def test_manual_selection(self):
        order=[1,4,9,15,30]
        self.assertEqual(parse_selection('2,4-5',order,set()),{4,15,30})
        self.assertEqual(parse_selection('-1,3',order,set(order)),{4,15,30})
        self.assertEqual(parse_selection('todos',order,set()),set(order))
        with self.assertRaises(ValueError): parse_selection('1,8',order,set())
    def test_content_filter(self):
        self.assertTrue(has_content(N(message='Veja https://example.com')))
        self.assertTrue(has_content(N(message='',media=type('MessageMediaPhoto',(),{})())))
        self.assertFalse(has_content(N(message='Oi, tudo bem?')))
    def test_ui(self):
        topics={1:N(title='Geral'),2:N(title='Cursos'),3:N(title='Grupos abertos')}
        with patch('builtins.input',side_effect=['','', '']):
            self.assertEqual(robo.select_policy(topics),{'selected':[2],'hide_author':True,'media_only':False})
    def test_saved_selection(self):
        topics={1:N(title='Geral'),2:N(title='Cursos'),3:N(title='Novo')}
        with patch('builtins.input',side_effect=['','','']):
            self.assertEqual(robo.select_policy(topics,{'selected':[2],'hide_author':False,'media_only':True}),{'selected':[2],'hide_author':False,'media_only':True})

class FilterFlow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture=tf.Flow(); await self.fixture.asyncSetUp()
        self.f=self.fixture
    async def asyncTearDown(self): await self.fixture.asyncTearDown()
    async def send(self,c,b,policy):
        return await robo.forward_batch(c,self.f.state,self.f.src,self.f.dst,self.f.mapping,self.f.topics,b,policy)
    async def test_excluded(self):
        c=tf.Client(); await self.send(c,[tf.msg(40)],{'selected':[30],'hide_author':True})
        self.assertFalse(c.sent); self.assertEqual(self.f.state.counts(10,20),{'topico_excluido':1})
    async def test_hidden_author_album(self):
        c=tf.Client(); await self.send(c,[tf.msg(40,30,7),tf.msg(41,30,7)],{'selected':[30],'hide_author':True})
        req=c.sent[0]; self.assertTrue(req.drop_author); self.assertFalse(req.drop_media_captions); self.assertEqual(req.id,[40,41]); self.assertEqual(req.top_msg_id,300)
    async def test_author_visible(self):
        c=tf.Client(); await self.send(c,[tf.msg(40,30)],{'selected':[30],'hide_author':False})
        self.assertFalse(c.sent[0].drop_author)
    async def test_protection_even_hidden(self):
        c=tf.Client(); await self.send(c,[tf.msg(40,30,protected=True)],{'selected':[30],'hide_author':True})
        self.assertFalse(c.sent); self.assertEqual(self.f.state.counts(10,20),{'protegido':1})
    async def test_media_filter_album(self):
        c=tf.Client(); a=tf.msg(40,30,7); b=tf.msg(41,30,7); b.message='https://example.com'
        await self.send(c,[a,b],{'selected':[30],'hide_author':True,'media_only':True})
        self.assertEqual(c.sent[0].id,[40,41])
    async def test_media_filter_skip_text(self):
        c=tf.Client(); a=tf.msg(40,30); a.message='Oi'
        await self.send(c,[a],{'selected':[30],'hide_author':True,'media_only':True})
        self.assertFalse(c.sent); self.assertEqual(self.f.state.counts(10,20),{'filtro_conteudo':1})
    async def test_filter_resume(self):
        c=tf.Client([tf.msg(40),tf.msg(41,30),tf.msg(42)])
        p={'selected':[30],'hide_author':True}
        await robo.migrate(c,self.f.state,self.f.src,self.f.dst,0,p)
        await robo.migrate(c,self.f.state,self.f.src,self.f.dst,0,p)
        self.assertEqual([r.id for r in c.sent],[[41]])
        self.assertEqual(self.f.state.counts(10,20),{'topico_excluido':2,'enviado':1})

class Mapping(unittest.IsolatedAsyncioTestCase):
    async def test_create_selected_only(self):
        with tempfile.TemporaryDirectory() as d:
            st=State(Path(d)/'db'); orig={1:N(title='Geral'),30:N(title='Cursos'),40:N(title='Chat')}; target={1:N(title='Geral')}
            create=AsyncMock(return_value=300)
            with patch.object(robo,'utils',N(get_peer_id=lambda e:e.id)),patch.object(robo,'list_topics',new=AsyncMock(side_effect=[orig,target])),patch.object(robo,'new_topic',create),patch.object(robo,'DELAY',0):
                mapping,_=await robo.reconcile(None,st,N(id=10),N(id=20),{'selected':[30]})
            self.assertEqual(mapping,{30:300}); self.assertEqual(create.await_count,1); st.db.close()
if __name__=='__main__': unittest.main()
