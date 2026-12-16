import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace as N
from pathlib import Path
import tempfile
import test_fluxo
import robo
from core import State

class SimpleUI(unittest.TestCase):
    def setUp(self):
        self.topics={1:N(title='General'),2:N(title='Cursos'),3:N(title='Grupos abertos'),4:N(title='Planilhas'),5:N(title='PUXAR DADOS'),6:N(title='SUPORTE'),7:N(title='Solicite seu Curso'),8:N(title='Leads')}
    def test_default(self):
        with patch('builtins.input',return_value=''):
            self.assertEqual(robo.simple_policy(self.topics),{'selected':[2,4],'hide_author':False,'media_only':False})
    def test_remove(self):
        with patch('builtins.input',side_effect=['-2','']):
            self.assertEqual(robo.simple_policy(self.topics)['selected'],[2])
    def test_resume_selection(self):
        with patch('builtins.input',return_value=''):
            self.assertEqual(robo.simple_policy(self.topics,{'selected':[1,3,4,5,8],'hide_author':True})['selected'],[4])
    def test_all_respects_exclusion(self):
        with patch('builtins.input',side_effect=['TODOS','']):
            self.assertEqual(robo.simple_policy(self.topics,{'selected':[2]})['selected'],[2,4])
    def test_menu_default_resume(self):
        with patch('builtins.input',return_value=''):
            self.assertEqual(robo.menu([{'src':10,'dst':20}]),'2')
    def test_menu_default_new(self):
        with patch('builtins.input',return_value=''):
            self.assertEqual(robo.menu(None),'1')
    def test_saved_progress_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'progresso.sqlite3'; s=State(p)
            s.map(10,20,2,22,'Cursos'); s.finish(10,20,[1681],'enviado',2,confirmed={1681:33}); s.db.close()
            s=State(p); self.assertEqual(s.last(10,20),1681); self.assertEqual(s.mapping(10,20),{2:22}); self.assertEqual(s.counts(10,20),{'enviado':1}); s.db.close()

class Workflow(unittest.IsolatedAsyncioTestCase):
    async def test_recover_first_topic_before_empty_destination_check(self):
        source = N(id=10, title='Origem', forum=True)
        dest = N(id=20, title='Destino', forum=True)
        topics = {1: N(title='Geral'), 2: N(title='Cursos')}
        saved = {'src': 10, 'dst': 20, 'policy': {'selected': [2]}}
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        state = State(Path(folder.name) / 'state.sqlite3')
        self.addCleanup(state.db.close)
        state.begin(10, 20, 'topic', {'topic': 2, 'before': [1], 'title': 'Cursos'})
        with patch.object(robo, 'saved_chats', AsyncMock(return_value=(source, dest))), \
             patch.object(robo, 'utils', N(get_peer_id=lambda chat: chat.id)), \
             patch.object(robo, 'list_topics', AsyncMock(return_value=topics)) as list_topics, \
             patch('builtins.input', side_effect=['', '', 's']):
            work = await robo.configure_job(N(), state, 1, saved)
        self.assertEqual(work[2]['policy']['selected'], [2])
        self.assertEqual(list_topics.await_count, 1)
        self.assertEqual(state.pending(10, 20)[0], 'topic')
        self.assertEqual(state.jobs()[0]['dst'], 20)

    async def test_flat_job_routes_to_selected_topic(self):
        tf = test_fluxo
        source = N(id=10, title='Canal', forum=False)
        dest = N(id=20, title='Fórum', forum=True)
        client = tf.Client([tf.msg(40, tid=9)])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        state = State(Path(folder.name) / 'state.sqlite3')
        self.addCleanup(state.db.close)
        with patch.object(robo, 'utils', N(get_peer_id=lambda chat: chat.id)), \
             patch.object(robo, 'types', N(Message=tf.Message, MessageService=tf.Service,
                                             UpdateMessageID=tf.Update)), \
             patch.object(robo, 'functions', N(messages=N(ForwardMessagesRequest=tf.Request))), \
             patch.object(robo, 'list_topics', AsyncMock(return_value={300: N(title='Cursos')})), \
             patch.object(robo, 'DELAY', 0):
            await robo.migrate(client, state, source, dest, policy={'selected': [1], 'flat_topic': 300})
        self.assertEqual(client.sent[0].top_msg_id, 300)
        self.assertEqual(state.mapping(10, 20), {1: 300})
        self.assertEqual(state.last(10, 20), 40)

    async def test_new_flat_topic_created_after_confirmation_and_reused(self):
        source = N(id=10, title='Canal', forum=False)
        dest = N(id=20, title='Fórum', forum=True)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        state = State(Path(folder.name) / 'state.sqlite3')
        self.addCleanup(state.db.close)
        with patch.object(robo, 'choose_chat', AsyncMock(side_effect=[source, dest])), \
             patch.object(robo, 'utils', N(get_peer_id=lambda chat: chat.id)), \
             patch.object(robo, 'list_topics', AsyncMock(return_value={1: N(title='Geral')})), \
             patch.object(robo, 'new_topic', AsyncMock(return_value=300)) as create, \
             patch('builtins.input', side_effect=['1', '1', '', '', 's']):
            work = await robo.configure_job(N(), state, 1, None)
            self.assertEqual(work[2]['policy']['new_topic_title'], 'Canal')
            create.assert_not_awaited()
            await robo.ensure_flat_destination(N(), state, source, dest, work[2])
            await robo.ensure_flat_destination(N(), state, source, dest, state.jobs()[0])
            create.assert_awaited_once()
        self.assertEqual(state.jobs()[0]['policy']['flat_topic'], 300)
        self.assertEqual(state.mapping(10, 20), {1: 300})
        self.assertIsNone(state.pending(10, 20))
