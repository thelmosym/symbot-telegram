import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace as N
from core import State, topic_of, random_id
class Tests(unittest.TestCase):
    def test_topics(self):
        ids={1,30,40}
        self.assertEqual(topic_of(N(reply_to=None),ids),1)
        self.assertEqual(topic_of(N(reply_to=N(forum_topic=True,reply_to_msg_id=30)),ids),30)
        self.assertEqual(topic_of(N(reply_to=N(forum_topic=True,reply_to_top_id=40,reply_to_msg_id=90)),ids),40)
        self.assertEqual(topic_of(N(reply_to=N(forum_topic=True,reply_to_msg_id=99)),ids),99)
        self.assertEqual(topic_of(N(reply_to=N(forum_topic=False,reply_to_msg_id=99)),ids),1)
    def test_state(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.db'; s=State(p)
            s.map(1,2,30,50,'Tema')
            s.finish(1,2,[10,11],'enviado',30)
            s.finish(1,2,[9],'servico',0)
            s.db.close(); s=State(p)
            self.assertEqual(s.last(1,2),11)
            self.assertEqual(s.last(1,3),0)
            self.assertEqual(s.mapping(1,2),{30:50})
            self.assertEqual(s.counts(1,2),{'enviado':2,'servico':1})
            s.db.close()
    def test_random(self):
        self.assertEqual(random_id('forward',1,2,3),random_id('forward',1,2,3))
        self.assertNotEqual(random_id('forward',1,2,3),random_id('forward',1,2,4))
        self.assertTrue(-(2**63)<=random_id('x')<2**63)
if __name__=='__main__': unittest.main()
