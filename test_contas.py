"""Verifica a troca de contas com arquivos temporários e um cliente local."""
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import robo
from core import Accounts, State


class FakeClient:
    def __init__(self, path):
        self.path = Path(path)
        self.authenticated = None
        self.closed = False

    async def connect(self):
        pass

    async def get_me(self):
        saved = self.path.read_text(encoding='ascii') if self.path.is_file() else ''
        if saved == 'expirada':
            raise robo.errors.SessionRevokedError(None)
        account = self.authenticated or (int(saved) if saved.isdecimal() else None)
        return SimpleNamespace(id=account, first_name=f'Conta {account}') if account else None

    async def disconnect(self):
        if self.authenticated:
            self.path.write_text(str(self.authenticated), encoding='ascii')
        self.closed = True


class AccountSwitchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.original = self.directory / 'telegram.session'
        self.original.write_text('101', encoding='ascii')
        self.clients = []
        for patcher in (patch.object(robo, 'DATA', self.directory),
                        patch.object(robo, 'config', return_value=(123, 'hash-simulado')),
                        patch.object(robo, 'TelegramClient', side_effect=self.make_client)):
            patcher.start()
            self.addCleanup(patcher.stop)
        with closing_state(self.directory) as state:
            state.bind_account(101)
            state.save_job({'src': 10, 'dst': 20, 'source_title': 'Trabalho da primeira conta'})
            state.finish(10, 20, [41], 'enviado', 1, confirmed={41: 91})

    def make_client(self, path, *_, **__):
        self.assertTrue(all(client.closed for client in self.clients))
        client = FakeClient(path)
        self.clients.append(client)
        return client

    @staticmethod
    async def second_account(client, **_):
        client.authenticated = 202
        return True

    async def test_add_switch_back_and_remember_the_last_account(self):
        with patch.object(robo, 'login', side_effect=self.second_account) as login, \
                patch.object(robo, 'menu', side_effect=['3', '3', '3', '0']) as menu, \
                patch.object(robo, 'choose_account', side_effect=[Accounts.NEW, Accounts.PRIMARY, '202']):
            await robo.main()
        self.assertEqual([len(call.args[0]) for call in menu.call_args_list], [1, 0, 1, 0])
        login.assert_awaited_once()
        self.assertEqual(self.original.read_text(encoding='ascii'), '101')
        accounts = Accounts(self.directory)
        self.assertEqual(accounts.active, '202')
        self.assertEqual(accounts.known_profiles(), [Accounts.PRIMARY, '202'])
        self.assertEqual(State.saved_account(accounts.directory('202') / 'progresso.sqlite3'), 202)
        with patch.object(robo, 'menu', return_value='0') as menu, patch.object(robo, 'login') as login:
            await robo.main()
        menu.assert_called_once_with([])
        login.assert_not_called()
        self.assertEqual(self.clients[-1].path, accounts.session('202'))

    async def test_cancel_new_login_returns_to_the_existing_account(self):
        with patch.object(robo, 'login', AsyncMock(return_value=False)), \
                patch.object(robo, 'menu', side_effect=['3', '0']) as menu, \
                patch.object(robo, 'choose_account', return_value=Accounts.NEW):
            await robo.main()
        self.assertEqual([len(call.args[0]) for call in menu.call_args_list], [1, 1])
        self.assertEqual(Accounts(self.directory).known_profiles(), [Accounts.PRIMARY])
        self.assertEqual(self.original.read_text(encoding='ascii'), '101')
        self.assertFalse(list(self.directory.glob('.login-*')))

    async def test_wrong_user_cannot_replace_the_original_session(self):
        self.original.write_text('expirada', encoding='ascii')
        with patch.object(robo, 'login', side_effect=self.second_account), \
                patch.object(robo, 'choose_account', return_value=None), \
                patch.object(robo, 'menu') as menu:
            await robo.main()
        menu.assert_not_called()
        self.assertEqual(self.original.read_text(encoding='ascii'), 'expirada')
        self.assertEqual(State.saved_account(self.directory / 'progresso.sqlite3'), 101)
        self.assertFalse(list(self.directory.glob('.login-*')))

    async def test_same_user_can_renew_an_expired_session_and_keep_progress(self):
        self.original.write_text('expirada', encoding='ascii')

        async def renew(client, **_):
            client.authenticated = 101
            return True

        with patch.object(robo, 'login', side_effect=renew), patch.object(robo, 'menu', return_value='0') as menu:
            await robo.main()
        self.assertEqual(len(menu.call_args.args[0]), 1)
        self.assertEqual(self.original.read_text(encoding='ascii'), '101')
        with closing_state(self.directory) as state:
            self.assertEqual(state.last(10, 20), 41)

    def test_report_stays_next_to_the_database_of_each_account(self):
        second = Accounts(self.directory).directory('202')
        second.mkdir(parents=True)
        with closing_state(self.directory) as original, closing_state(second) as other:
            other.bind_account(202)
            other.finish(10, 20, [81], 'enviado', 1)
            robo.export(original, 10, 20)
            robo.export(other, 10, 20)
        first_csv = self.directory / 'relatorio_10_20.csv'
        second_csv = second / first_csv.name
        self.assertIn('41;enviado;', first_csv.read_text(encoding='utf-8-sig'))
        self.assertIn('81;enviado;', second_csv.read_text(encoding='utf-8-sig'))


@contextmanager
def closing_state(directory):
    state = State(directory / 'progresso.sqlite3')
    with closing(state.db):
        yield state


if __name__ == '__main__':
    unittest.main()
