import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

try:
    import tkinter as tk
    from tkinter import ttk
except ImportError:
    raise unittest.SkipTest('Tkinter indisponível')

import janela
import robo


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_phone_login_validates_code_before_signing_in(self):
        client = SimpleNamespace(send_code_request=AsyncMock(), sign_in=AsyncMock())
        with patch.object(robo, 'ask_phone', return_value='+5521999990000'), \
                patch.object(robo, 'ask_text', side_effect=['   ', '12 345']):
            self.assertTrue(await robo.window_phone_login(client))
        client.sign_in.assert_awaited_once_with('+5521999990000', code='12345')

    async def test_back_from_qr_cancels_wait(self):
        bridge = janela.WindowBridge()
        ready = asyncio.Event()
        stopped = asyncio.Event()

        async def wait():
            try:
                ready.set()
                await stopped.wait()
            finally:
                stopped.set()

        task = asyncio.create_task(bridge.wait_for_qr(SimpleNamespace(wait=wait), [[True]]))
        await asyncio.wait_for(ready.wait(), 2)
        kind, (_, back) = bridge.events.get_nowait()
        self.assertEqual(kind, 'qr')
        back()
        self.assertFalse(await asyncio.wait_for(task, 2))
        self.assertTrue(stopped.is_set())

    async def test_close_after_group_creation_leaves_time_to_save(self):
        bridge = janela.WindowBridge()
        calls = []

        async def simulate_creation():
            with bridge.finish_before_close():
                bridge.stop()
                await asyncio.sleep(0)
                calls.append('saved')
            calls.append('continued')

        with patch.object(robo, 'main', simulate_creation):
            with self.assertRaises(asyncio.CancelledError):
                await bridge._drive()
        self.assertEqual(calls, ['saved'])


class WindowTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.bridge = janela.WindowBridge()
        self.window = janela.Window(self.root, self.bridge)

    def test_contact_link_opens_the_configured_email(self):
        self.window._screen('Trabalhos')
        self.assertEqual(self.window.contact_button.cget('text'), 'MacSym BOTS')
        with patch.object(janela.os, 'startfile', create=True) as open_mail:
            self.window.contact_button.invoke()
            self.root.update_idletasks()
            dialog = self.window.contact_dialog
            self.window.contact_button.invoke()
        open_mail.assert_called_once_with('mailto:macsym79@proton.me')
        self.assertTrue(dialog.winfo_exists())
        self.assertIs(self.window.contact_dialog, dialog)

    def test_contact_link_keeps_address_and_copy_action_when_mail_fails(self):
        with patch.object(janela.os, 'startfile', side_effect=OSError('mailto'), create=True):
            self.window.contact_button.invoke()
            self.root.update_idletasks()
        panel, = self.window.contact_dialog.winfo_children()
        address = next(w for w in panel.winfo_children() if isinstance(w, ttk.Entry))
        self.assertEqual(address.get(), 'macsym79@proton.me')
        labels = [w for w in panel.winfo_children() if isinstance(w, tk.Label)]
        self.assertTrue(any('Falha ao abrir' in w.cget('text') for w in labels))
        actions = next(w for w in panel.winfo_children() if isinstance(w, tk.Frame))
        copy = next(w for w in actions.winfo_children() if w.cget('text') == 'Copiar endereço')
        with patch.object(self.root, 'clipboard_clear') as clear, patch.object(self.root, 'clipboard_append') as append:
            copy.invoke()
        clear.assert_called_once_with()
        append.assert_called_once_with('macsym79@proton.me')
        self.assertTrue(any(w.cget('text') == 'Endereço copiado.' for w in labels))

    def test_public_job_requires_exact_confirmation(self):
        question = janela.Question('confirm', 'Confirmar trabalho', {
            'verification': 'PUBLICO',
            'options': [('publico', 'Autorizar envio público'), ('v', 'Rever autoria'), ('n', 'Voltar')],
            'facts': [('Destino', 'Fórum fictício')],
            'details': ['Cursos'],
        })
        self.window._show_question(question)
        verify = next(w for row in self.window.footer.winfo_children() if isinstance(row, tk.Frame)
                      for w in row.winfo_children() if isinstance(w, ttk.Entry))
        confirm = next(w for w in self.window.footer.winfo_children() if isinstance(w, ttk.Button)
                       and w.cget('text') == 'Autorizar envio público')
        self.assertTrue(confirm.instate(['disabled']))
        verify.insert(0, 'PUBLIC')
        confirm.invoke()
        self.assertTrue(question.reply.empty())
        verify.insert('end', 'O')
        self.assertTrue(confirm.instate(['!disabled']))
        confirm.invoke()
        self.assertEqual(question.reply.get_nowait(), 'publico')

    def test_work_menu_switches_account_through_the_header(self):
        interface = SimpleNamespace(request=Mock())
        with patch.object(robo, 'interface', interface):
            robo.menu([])
        call = interface.request.call_args
        question = janela.Question(*call.args, call.kwargs)
        self.assertNotIn('3', [value for value, _ in question.data['options']])
        self.bridge.publish('connected', 'Conta de teste')
        self.bridge.publish('question', question)
        self.window._drain_events()
        button = self.window.account_button
        self.assertEqual(button.master, self.window.connection.master)
        self.assertEqual(button.winfo_manager(), 'pack')
        self.assertTrue(button.instate(['!disabled']))
        button.invoke()
        self.assertEqual(question.reply.get_nowait(), '3')
        self.assertTrue(button.instate(['disabled']))

    def test_error_panel_keeps_errors_when_returning_to_the_work_menu(self):
        self.bridge.publish('notice', 'Carregando conversas…')
        self.bridge.publish('error', 'O código expirou.')
        self.bridge.publish('error', 'Telegram recusou o encaminhamento. IDs de origem 40, 41.')
        self.bridge.publish('question', janela.Question('buttons', 'Trabalhos', {'options': [('0', 'Sair')]}))
        self.window._drain_events()
        errors_shown = self.window.error_feed.get('1.0', 'end')
        self.assertLess(errors_shown.index('IDs de origem 40, 41'), errors_shown.index('O código expirou'))
        self.assertNotIn('Carregando conversas', errors_shown)
        self.assertNotIn('Nenhum erro registrado', errors_shown)


if __name__ == '__main__':
    unittest.main()
