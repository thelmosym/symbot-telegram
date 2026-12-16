"""Janela do SYMBOT. Tk roda na thread principal e o fluxo do robô em outra."""
import asyncio
from contextlib import contextmanager
from dataclasses import dataclass, field
import logging
import os
from queue import Empty, Queue
from threading import Event, Thread
from time import strftime
import tkinter as tk
from tkinter import font, ttk
import webbrowser

import robo


@dataclass
class Question:
    kind: str
    title: str
    data: dict
    reply: Queue = field(default_factory=lambda: Queue(maxsize=1))


class ActivityHandler(logging.Handler):
    def __init__(self, bridge):
        super().__init__(logging.INFO)
        self.bridge = bridge

    def emit(self, record):
        if not record.exc_info:
            kind = 'error' if getattr(record, 'show_as_error', False) else 'activity'
            self.bridge.publish(kind, record.getMessage())


class WindowBridge:
    def __init__(self):
        self.events = Queue()
        self.paused = Event()
        self.closing = Event()
        self._runner = None
        self._finishing = False
        self._cancelling = False

    def publish(self, kind, data):
        self.events.put((kind, data))

    def request(self, kind, title, **data):
        self._check_open()
        question = Question(kind, title, data)
        self.publish('question', question)
        while True:
            self._check_open()
            try:
                answer = question.reply.get(timeout=0.1)
            except Empty:
                continue
            self._check_open()
            return answer

    async def wait_for_qr(self, qr, matrix):
        cancel = asyncio.Event()
        loop = asyncio.get_running_loop()
        telegram = asyncio.create_task(qr.wait())
        back = asyncio.create_task(cancel.wait())
        try:
            # Instale o manipulador do Telethon antes de mostrar o código.
            await asyncio.sleep(0)
            self.publish('qr', (matrix, lambda: loop.call_soon_threadsafe(cancel.set)))
            await asyncio.wait((telegram, back), return_when=asyncio.FIRST_COMPLETED)
            if telegram.done():
                await telegram
                return True
            return False
        finally:
            telegram.cancel()
            back.cancel()
            await asyncio.gather(telegram, back, return_exceptions=True)

    def _check_open(self):
        if self.closing.is_set():
            self._cancelling = True
            raise asyncio.CancelledError

    @contextmanager
    def finish_before_close(self, *, cleanup=False):
        if not cleanup:
            self._check_open()
        self._finishing = True
        try:
            yield
        finally:
            self._finishing = False
        if not cleanup:
            self._check_open()

    def stop(self):
        if self.closing.is_set():
            return
        self.closing.set()
        self.paused.set()
        runner = self._runner
        if runner:
            loop, task = runner
            try:
                loop.call_soon_threadsafe(self._cancel, task)
            except RuntimeError:
                pass  # O fluxo já encerrou a fila do asyncio.

    def _cancel(self, task):
        if not self._finishing and not self._cancelling and not task.done():
            self._cancelling = True
            task.cancel()

    async def _drive(self):
        self._runner = asyncio.get_running_loop(), asyncio.current_task()
        try:
            self._check_open()
            await robo.main()
        finally:
            self._runner = None

    def run(self):
        handler = ActivityHandler(self)
        try:
            with robo.single_instance():
                robo.setup_logging()
                previous = robo.interface
                robo.interface = self
                robo.log.addHandler(handler)
                try:
                    asyncio.run(self._drive())
                except Exception as error:
                    robo.log.error('Falha na janela do SYMBOT (%s).', type(error).__name__)
                    raise
                finally:
                    robo.log.removeHandler(handler)
                    robo.interface = previous
        except asyncio.CancelledError:
            pass
        except robo.errors.ApiIdInvalidError:
            self.publish('fatal', 'O Telegram recusou o API ID ou o API Hash. Confira a configuração descrita em SYMBOT.md.')
        except RuntimeError as error:
            self.publish('fatal', str(error))
        except Exception as error:
            self.publish('fatal', f'Ocorreu uma falha no SYMBOT ({type(error).__name__}). Consulte dados/robo.log.')
        finally:
            self.publish('finished', None)


INK = '#14263a'
MUTED = '#465c74'
NAVY = '#13243a'
CANVAS = '#e9eff5'
SURFACE = '#ffffff'
RAIL = '#f4f7fb'
LINE = '#c9d6e3'
BLUE = '#154ab5'
BLUE_DARK = '#123f97'
BLUE_LIGHT = '#e6efff'
GREEN = '#a7eacf'
DANGER = '#9e2637'
ERROR_SURFACE = '#fff5f4'
ERROR_LINE = '#e9c9ce'


class Window:
    def __init__(self, root, bridge):
        self.root = root
        self.bridge = bridge
        self.question = None
        self.work = None
        self.metrics = (0, 0, 0, '')
        self.progress_widgets = None
        self.animation = None
        self.escape = None
        self.report = None
        self.finished = False
        self.fatal = False
        self.closing = False
        root.title('SYMBOT | Telegram')
        root.geometry('1080x720')
        root.minsize(780, 610)
        root.configure(background=CANVAS)
        self._build_styles()
        self._build_shell()
        self._screen('Abrindo o SYMBOT', 'Preparando a conexão com a sessão do Telegram.')
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.bind('<Escape>', self._escape)
        root.after(40, self._drain_events)

    def _build_styles(self):
        families = set(font.families(self.root))
        display = 'Bahnschrift' if 'Bahnschrift' in families else 'Segoe UI'
        self.heading_font = (display, 24, 'bold')
        self.brand_font = (display, 21, 'bold')
        self.body_font = ('Segoe UI', 11)
        self.small_font = ('Segoe UI', 10)
        self.label_font = ('Segoe UI', 11, 'bold')
        self.number_font = ('Consolas', 23, 'bold')

        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('TButton', font=self.label_font, padding=(13, 8), foreground=INK,
                        background=SURFACE, bordercolor=LINE, lightcolor=SURFACE,
                        darkcolor=SURFACE, focusthickness=1, focuscolor=BLUE)
        style.map('TButton', background=[('pressed', CANVAS), ('active', BLUE_LIGHT)],
                  bordercolor=[('focus', BLUE), ('active', BLUE)],
                  foreground=[('disabled', '#586c81')])
        style.configure('Primary.TButton', background=BLUE, foreground=SURFACE, bordercolor=BLUE,
                        lightcolor=BLUE, darkcolor=BLUE, focuscolor=SURFACE)
        style.map('Primary.TButton', background=[('disabled', CANVAS), ('pressed', BLUE_DARK),
                                                 ('active', BLUE_DARK)],
                  foreground=[('disabled', '#586c81')], bordercolor=[('disabled', LINE), ('focus', NAVY)])
        style.configure('Header.TButton', font=self.small_font, padding=(10, 5), foreground=SURFACE,
                        background='#233b54', bordercolor='#657d97', lightcolor='#233b54',
                        darkcolor='#233b54', focuscolor=SURFACE)
        style.map('Header.TButton', background=[('disabled', NAVY), ('pressed', '#2f4a67'),
                                               ('active', '#324e6c')],
                  foreground=[('disabled', '#a5b5c6')], bordercolor=[('focus', SURFACE)])
        style.configure('TEntry', padding=(8, 7), fieldbackground=SURFACE, foreground=INK,
                        bordercolor=LINE, insertcolor=INK)
        style.map('TEntry', bordercolor=[('focus', BLUE)], lightcolor=[('focus', BLUE)],
                  darkcolor=[('focus', BLUE)])
        style.configure('TCombobox', padding=(7, 6), foreground=INK, fieldbackground=SURFACE,
                        bordercolor=LINE, arrowcolor=INK)
        style.configure('Horizontal.TProgressbar', thickness=5, troughcolor=BLUE_LIGHT,
                        bordercolor=BLUE_LIGHT, background=BLUE, lightcolor=BLUE, darkcolor=BLUE)
        for direction in ('Vertical', 'Horizontal'):
            orientation = direction.lower()
            name = f'{direction}.TScrollbar'
            style.layout(name, [(orientation + '.trough', {
                'sticky': 'nswe', 'children': [(orientation + '.thumb', {'sticky': 'nswe', 'expand': '1'})],
            })])
            style.configure(name, width=9, arrowsize=9, gripcount=0, troughcolor=RAIL,
                            background='#aabed4', lightcolor='#aabed4', darkcolor='#aabed4', bordercolor=RAIL)
            style.map(name, background=[('active', '#7d97b5')])

    def _build_shell(self):
        header = tk.Frame(self.root, background=NAVY)
        header.pack(fill='x')
        tk.Label(header, text='SYMBOT', font=self.brand_font, background=NAVY, foreground=SURFACE).pack(
            side='left', padx=(24, 13), pady=14)
        tk.Frame(header, width=1, height=22, background='#536982').pack(side='left')
        tk.Label(header, text='Telegram', font=self.body_font, background=NAVY, foreground='#c8d8e9').pack(
            side='left', padx=13)
        account_header = tk.Frame(header, background=NAVY)
        account_header.pack(side='right', padx=24)
        self.connection = tk.Label(account_header, text='Aguardando conexão', font=self.small_font,
                                   background=NAVY, foreground='#d0deed', anchor='e')
        self.connection.pack(side='left')
        self.account_button = self._button(account_header, 'Trocar conta', self._switch_account)
        self.account_button.configure(style='Header.TButton')
        self.account_button.state(['disabled'])
        tk.Frame(self.root, background=BLUE, height=3).pack(fill='x')

        body = tk.Frame(self.root, background=CANVAS)
        body.pack(fill='both', expand=True, padx=24, pady=22)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.workspace = tk.Frame(body, background=SURFACE, highlightbackground=LINE, highlightthickness=1)
        self.workspace.grid(row=0, column=0, sticky='nsew')
        rail = tk.Frame(body, width=280, background=RAIL, highlightbackground=LINE, highlightthickness=1)
        rail.grid(row=0, column=1, sticky='ns', padx=(16, 0))
        rail.grid_propagate(False)
        rail.columnconfigure(0, weight=1)
        rail.rowconfigure(0, weight=1)
        rail.rowconfigure(1, weight=1)
        body.bind('<Configure>', lambda event: rail.configure(width=222 if event.width < 830 else 280))

        errors = tk.Frame(rail, background=ERROR_SURFACE, highlightthickness=1, highlightbackground=ERROR_LINE,
                          padx=10, pady=9)
        errors.grid(row=0, column=0, sticky='nsew', padx=12, pady=(13, 7))
        tk.Label(errors, text='Erros recentes', font=(self.heading_font[0], 14, 'bold'),
                 background=ERROR_SURFACE, foreground=DANGER, padx=1).pack(anchor='w', pady=(0, 7))
        self.error_feed = self._make_feed(errors, ERROR_SURFACE)
        self.error_feed.tag_configure('error', foreground=INK, font=self.small_font)
        self._clear_errors()

        activity = tk.Frame(rail, background=RAIL)
        activity.grid(row=1, column=0, sticky='nsew', padx=13, pady=(5, 0))
        tk.Label(activity, text='Atividade', font=(self.heading_font[0], 14, 'bold'), background=RAIL,
                 foreground=INK, padx=1).pack(anchor='w', pady=(0, 7))
        self.activity = self._make_feed(activity, RAIL)
        self.activity.tag_configure('notice', foreground=INK, font=self.label_font)

        self.report_button = self._button(rail, 'Abrir último relatório', self._open_report)
        self.report_button.state(['disabled'])
        self.report_button.grid(row=2, column=0, sticky='ew', padx=12, pady=13)

    def _make_feed(self, parent, background):
        feed = tk.Text(parent, font=self.small_font, background=background, foreground=MUTED, height=3, width=1,
                       relief='flat', borderwidth=0, highlightthickness=1, highlightbackground=background,
                       highlightcolor=BLUE, padx=0, pady=0, wrap='word', state='disabled', cursor='arrow')
        feed.tag_configure('time', foreground=MUTED, font=('Consolas', 9))
        scroll = ttk.Scrollbar(parent, orient='vertical', command=feed.yview)
        scroll.pack(side='right', fill='y', padx=(4, 0))
        feed.configure(yscrollcommand=scroll.set)
        feed.pack(fill='both', expand=True)
        return feed

    def _button(self, parent, text, action, *, primary=False):
        button = ttk.Button(parent, text=text, command=action, width=0,
                            style='Primary.TButton' if primary else 'TButton')

        def invoke(_event):
            button.invoke()
            return 'break'

        button.bind('<Return>', invoke)
        return button

    def _label(self, parent, text, *, face=None, color=MUTED, wrap=False):
        label = tk.Label(parent, text=text, font=face or self.body_font, background=SURFACE,
                         foreground=color, anchor='w', justify='left', padx=0, pady=0)
        if wrap:
            label.configure(wraplength=max(250, self.workspace.winfo_width() - 55))
            parent.bind('<Configure>', lambda event: label.configure(wraplength=event.width), add='+')
        return label

    def _screen(self, title, note=''):
        if self.animation is not None:
            self.animation.stop()
        self.animation = self.progress_widgets = self.escape = None
        self.account_button.state(['disabled'])
        for child in self.workspace.winfo_children():
            child.destroy()
        heading = tk.Frame(self.workspace, background=SURFACE)
        heading.pack(side='top', fill='x', padx=25, pady=(22, 15))
        self._label(heading, title, face=self.heading_font, color=INK, wrap=True).pack(fill='x')
        if note:
            self._label(heading, note, wrap=True).pack(fill='x', pady=(6, 0))
        self.footer = tk.Frame(self.workspace, background=SURFACE)
        self.footer.pack(side='bottom', fill='x', padx=25, pady=(10, 20))
        self.content = tk.Frame(self.workspace, background=SURFACE)
        self.content.pack(fill='both', expand=True, padx=25)

    def _back(self, text, callback):
        self._button(self.footer, text, callback).pack(side='left')
        self.escape = callback

    def _escape(self, _event):
        if self.escape:
            self.escape()

    def _switch_account(self):
        question = self.question
        if question and (choice := question.data.get('account_switch')) is not None:
            self._answer(question, choice)

    def _answer(self, question, value):
        if self.question is not question or self.closing:
            return
        self.question = None
        question.reply.put_nowait(value)
        if self.work:
            self._show_running()
        else:
            self._screen('Aguarde', 'Processando a seleção…')

    def _show_question(self, question):
        self.question = question
        data = question.data
        if not data.get('resume_running'):
            self.work = None
        self._screen(question.title, data.get('note', ''))
        if data.get('account_switch') is not None:
            self.account_button.state(['!disabled'])
        if question.kind in ('list', 'multi'):
            self._show_list(question)
        elif question.kind == 'text':
            self._show_entry(question)
        elif question.kind == 'confirm':
            self._show_confirmation(question)
        else:
            self._show_buttons(question)

    def _links(self, parent, links):
        if not links:
            return
        row = tk.Frame(parent, background=SURFACE)
        row.pack(fill='x', pady=(3, 10))
        chooser = ttk.Combobox(row, state='readonly', font=self.body_font, values=[label for label, _ in links])
        chooser.current(0)
        chooser.pack(side='left', fill='x', expand=True, padx=(0, 8))
        self._button(row, 'Abrir no Telegram', lambda: webbrowser.open(links[chooser.current()][1])).pack(side='right')

    def _facts(self, facts, details=()):
        block = tk.Frame(self.content, background=LINE, padx=1, pady=1)
        block.pack(fill='both' if details else 'x', expand=bool(details), pady=(2, 7))
        height = 7 if details else max(3, min(len(facts) + 1, 6))
        label_font = font.Font(self.root, font=self.label_font)
        offset = max(label_font.measure(key) for key, _ in facts) + 22
        content = tk.Text(block, background=RAIL, foreground=INK, font=self.body_font, relief='flat',
                          padx=12, pady=9, height=height, wrap='word', tabs=(offset,),
                          highlightthickness=1, highlightbackground=RAIL, highlightcolor=BLUE)
        bar = ttk.Scrollbar(block, command=content.yview, orient='vertical')
        bar.pack(side='right', fill='y')
        content.configure(yscrollcommand=bar.set)
        content.pack(fill='both', expand=True)
        content.tag_configure('key', foreground=MUTED, font=self.label_font)
        content.tag_configure('fact', lmargin2=offset, spacing3=3)
        for key, value in facts:
            content.insert('end', key + '\t', ('key', 'fact'))
            content.insert('end', value + '\n', ('fact',))
        if details:
            content.insert('end', '\nTópicos incluídos\n', ('key',))
            content.insert('end', '\n'.join('•  ' + value for value in details))
        content.configure(state='disabled')

    def _show_buttons(self, question):
        data = question.data
        back = data.get('back')
        actions = tk.Frame(self.content, background=SURFACE)
        has_facts = bool(data.get('facts'))
        actions.pack(side='bottom' if has_facts else 'top', fill='x', pady=(6, 0))
        primary_in_footer = has_facts and sum(value != back for value, _ in data['options']) == 1
        for index, (value, label) in enumerate(data['options']):
            callback = lambda value=value: self._answer(question, value)
            if value == back:
                self._back(label, callback)
            else:
                target = self.footer if primary_in_footer else actions
                button = self._button(target, label, callback, primary=index == 0 and not data.get('links'))
                if primary_in_footer:
                    button.pack(side='right')
                else:
                    button.pack(fill='x', pady=(0, 7))
                if value == data.get('default'):
                    button.focus_set()
        self._links(self.content, data.get('links'))
        if has_facts:
            self._facts(data['facts'])

    def _show_confirmation(self, question):
        data = question.data
        verification = data['verification']
        verify = tk.StringVar(self.root)
        if verification:
            row = tk.Frame(self.footer, background=SURFACE)
            row.pack(fill='x', pady=(0, 11))
            prompt = f'Digite {verification} para autorizar o envio ao destino público.'
            self._label(row, prompt, color=DANGER, face=self.small_font, wrap=True).pack(fill='x', pady=(0, 5))
            entry = ttk.Entry(row, font=self.body_font, textvariable=verify, width=14)
            entry.pack(anchor='w')
            entry.focus_set()

        self._facts(data['facts'], data['details'])
        (accept, label), (review, review_label), (back, back_label) = data['options']
        self._back(back_label, lambda: self._answer(question, back))
        confirm = self._button(self.footer, label, lambda: self._answer(question, accept), primary=True)
        confirm.pack(side='right')
        self._button(self.footer, review_label, lambda: self._answer(question, review)).pack(side='right', padx=8)

        if verification:
            def validate(*_):
                valid = verify.get().strip().casefold() == verification.casefold()
                confirm.state(['!disabled' if valid else 'disabled'])

            verify.trace_add('write', validate)
            validate()

    def _show_entry(self, question):
        data = question.data
        value = tk.StringVar(self.root, value=data.get('default') or '')
        entry = ttk.Entry(self.content, textvariable=value, font=self.body_font,
                          show='•' if data.get('secret') else '')
        entry.pack(fill='x', pady=(2, 8))
        entry.focus_set()
        if data.get('default'):
            entry.selection_range(0, 'end')
        if error := data.get('error'):
            self._label(self.content, error, color=DANGER, wrap=True).pack(fill='x')
            self._add_error(f'{question.title}. {error}')

        def send():
            answer = value.get()
            value.set('')
            self._answer(question, answer)

        if data.get('cancel'):
            self._back('Voltar', lambda: self._answer(question, None))
        submit = self._button(self.footer, 'Continuar', send, primary=True)
        submit.pack(side='right')

        def validate(*_):
            valid = bool(value.get() if data.get('secret') else value.get().strip()) or bool(data.get('default'))
            submit.state(['!disabled' if valid else 'disabled'])

        value.trace_add('write', validate)
        entry.bind('<Return>', lambda _event: submit.invoke())
        validate()

    def _show_list(self, question):
        data = question.data
        multi = question.kind == 'multi'
        options = data['options']
        selected = set(data.get('selected', ()))
        visible = []
        self._links(self.content, data.get('links'))
        self._back('Voltar', lambda: self._answer(question, None))
        search = tk.StringVar(self.root)
        self._label(self.content, data.get('search_label', 'Buscar na lista'), face=self.small_font).pack(fill='x')
        entry = ttk.Entry(self.content, font=self.body_font, textvariable=search)
        entry.pack(fill='x', pady=(4, 9))
        entry.focus_set()

        summary = tk.Frame(self.content, background=SURFACE)
        summary.pack(side='bottom', fill='x', pady=(8, 0))
        count = self._label(summary, '', face=self.small_font)
        count.pack(side='left')
        frame = tk.Frame(self.content, background=LINE, padx=1, pady=1)
        frame.pack(fill='both', expand=True)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        results = tk.Listbox(frame, font=self.body_font, background=SURFACE, foreground=INK,
                             selectbackground=BLUE_LIGHT, selectforeground=BLUE_DARK, exportselection=False,
                             selectmode=tk.MULTIPLE if multi else tk.BROWSE, width=1, height=5,
                             relief='flat', borderwidth=0, highlightthickness=1,
                             highlightbackground=SURFACE, highlightcolor=BLUE, activestyle='dotbox')
        results.grid(row=0, column=0, sticky='nsew')
        bar = ttk.Scrollbar(frame, orient='vertical', command=results.yview)
        bar.grid(row=0, column=1, sticky='ns')
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=results.xview)
        horizontal.grid(row=1, column=0, sticky='ew')
        results.configure(yscrollcommand=bar.set, xscrollcommand=horizontal.set)

        def choose():
            if multi and selected:
                self._answer(question, set(selected))
            elif not multi and results.curselection():
                self._answer(question, visible[results.curselection()[0]][0])

        submit = self._button(self.footer, data.get('submit_label', 'Continuar'), choose, primary=True)
        submit.pack(side='right')
        extra_action = data.get('extra_action')
        if extra_action:
            value, label = extra_action
            self._button(self.footer, label, lambda: self._answer(question, value)).pack(side='right', padx=8)

        def selection_changed(_event=None):
            indexes = results.curselection()
            if multi:
                selected.difference_update(key for key, _ in visible)
                selected.update(visible[index][0] for index in indexes)
                count.configure(text=f'{len(selected)} de {len(options)} selecionados')
                enabled = bool(selected)
            else:
                count.configure(text=f'{len(visible)} na lista' if visible else
                                ('Nenhum resultado para a busca.' if options else data.get('empty', 'Lista vazia.')))
                enabled = bool(indexes)
            submit.state(['!disabled' if enabled else 'disabled'])

        searchable = [(key, label, robo.search_key(label)) for key, label in options]

        def filter_options(*_):
            query = robo.search_key(search.get().strip().lstrip('@'))
            visible[:] = [(key, label) for key, label, normalized in searchable if query in normalized]
            results.delete(0, 'end')
            results.insert('end', *('  ' + label for _, label in visible))
            for index, (key, _) in enumerate(visible):
                if key in selected:
                    results.selection_set(index)
            selection_changed()

        if multi:
            def select_all():
                selected.update(key for key, _ in options)
                filter_options()

            def clear():
                selected.clear()
                filter_options()

            self._button(summary, 'Limpar', clear).pack(side='right')
            self._button(summary, 'Marcar todos', select_all).pack(side='right', padx=7)
        else:
            def double_click(event):
                bounds = results.bbox(results.nearest(event.y))
                if bounds and bounds[1] <= event.y < bounds[1] + bounds[3]:
                    choose()

            results.bind('<Double-1>', double_click)
        results.bind('<<ListboxSelect>>', selection_changed)
        results.bind('<Return>', lambda _event: choose())
        search.trace_add('write', filter_options)
        filter_options()

    def _show_qr(self, matrix, cancel):
        self.work = None
        self._screen('Entrar com QR code', 'No Telegram do celular, abra Configurações → Dispositivos → Conectar dispositivo.')
        scale = max(1, 234 // len(matrix))
        size = len(matrix) * scale
        rows = [b''.join((b'\x00' if bit else b'\xff') * scale for bit in row) * scale for row in matrix]
        photo = tk.PhotoImage(master=self.root, data=f'P5\n{size} {size}\n255\n'.encode('ascii') + b''.join(rows),
                              format='PPM')
        image = tk.Label(self.content, image=photo, background=SURFACE, highlightbackground=LINE, highlightthickness=1)
        image.image = photo
        image.pack(anchor='w', pady=4)

        def back():
            cancel()
            self._screen('Aguarde', 'Voltando à escolha do método de login…')

        self._back('Voltar', back)

    def _show_running(self):
        mode, source, dest = self.work
        forwarding = mode == 'forward'
        self._screen('Encaminhando mensagens' if forwarding else 'Criando a estrutura', f'{source} → {dest}')
        self.animation = ttk.Progressbar(self.content, mode='indeterminate')
        self.animation.pack(fill='x', pady=(8, 24))
        self.animation.start(17)
        if not forwarding:
            self._label(self.content, 'Criando os vínculos dos tópicos selecionados.', wrap=True).pack(fill='x')
            return

        numbers = tk.Frame(self.content, background=RAIL, padx=13, pady=14,
                           highlightbackground=LINE, highlightthickness=1)
        numbers.pack(fill='x')
        stat_values = []
        for column, label in enumerate(('Enviadas', 'Ignoradas', 'Último ID')):
            numbers.columnconfigure(column, weight=1)
            slot = tk.Frame(numbers, background=RAIL)
            slot.grid(row=0, column=column, sticky='w')
            tk.Label(slot, text=label, font=self.small_font, foreground=MUTED, background=RAIL).pack(anchor='w')
            stat = tk.Label(slot, font=self.number_font, foreground=INK, background=RAIL)
            stat.pack(anchor='w')
            stat_values.append(stat)
        topic = self._label(self.content, '', wrap=True)
        topic.pack(fill='x', pady=(12, 0))
        self.progress_widgets = stat_values, topic
        self._update_progress(self.metrics)

        def pause():
            self.bridge.paused.set()
            button.state(['disabled'])
            button.configure(text='Pausa solicitada')
            self._add_activity('Aguardando o próximo ponto seguro para pausar.', notice=True)

        paused = self.bridge.paused.is_set()
        button = self._button(self.footer, 'Pausa solicitada' if paused else 'Pausar', pause)
        button.pack(side='right')
        if paused:
            button.state(['disabled'])

    def _update_progress(self, metrics):
        self.metrics = metrics
        if self.progress_widgets:
            stats, topic = self.progress_widgets
            for label, value in zip(stats, metrics[:3]):
                label.configure(text=str(value))
            topic.configure(text=f'Tópico atual  ·  {metrics[3]}' if metrics[3] else 'Preparando a leitura das mensagens…')

    def _write_feed(self, feed, text, tags=(), *, newest_first=False):
        feed.configure(state='normal')
        if feed.tag_ranges('empty'):
            feed.delete('1.0', 'end')
        position = '1.0' if newest_first else 'end'
        feed.insert(position, strftime('%H:%M') + '\n', ('time',), text + '\n\n', tags)
        if int(feed.index('end').split('.')[0]) > 420:
            if newest_first:
                feed.delete('400.0', 'end')
            else:
                feed.delete('1.0', '40.0')
        feed.see(position)
        feed.configure(state='disabled')

    def _add_activity(self, text, notice=False):
        self._write_feed(self.activity, text, ('notice',) if notice else ())

    def _add_error(self, text):
        self._write_feed(self.error_feed, text, ('error',), newest_first=True)

    def _clear_errors(self):
        self.error_feed.configure(state='normal')
        self.error_feed.delete('1.0', 'end')
        self.error_feed.insert('end', 'Nenhum erro registrado.', ('empty',))
        self.error_feed.configure(state='disabled')

    def _open_report(self):
        if self.report:
            try:
                os.startfile(self.report)
            except OSError:
                self._add_error('Falha ao abrir o relatório. Confira o CSV na pasta de dados da conta.')

    def close(self):
        if self.finished:
            self.root.destroy()
        elif not self.closing:
            self.closing = True
            self.bridge.stop()
            self.connection.configure(text='Encerrando', foreground='#d0deed')
            self._screen('Encerrando o SYMBOT', 'Finalizando a sessão e o estado local.')

    def _drain_events(self):
        for _ in range(100):
            try:
                kind, data = self.bridge.events.get_nowait()
            except Empty:
                break
            if kind == 'finished':
                self.finished = True
                if not self.fatal or self.closing:
                    self.root.destroy()
                    return
            elif self.closing:
                continue
            elif kind == 'fatal':
                self.fatal = True
                self.connection.configure(text='Desconectado', foreground='#d0deed')
                self.account_button.pack_forget()
                self._add_error(data)
                self._screen('Operação interrompida', data)
                self._back('Fechar', self.close)
            elif kind == 'connected':
                label = data[:33] + '…' if data and len(data) > 34 else data
                self.connection.configure(text=f'Conectado · {label}' if label else 'Conectado', foreground=GREEN)
                self.account_button.pack(side='right', before=self.connection, padx=(12, 0))
            elif kind == 'switching_account':
                self.connection.configure(text='Trocando de conta', foreground='#d0deed')
                self.account_button.pack_forget()
                self.report = None
                self.report_button.state(['disabled'])
                self._clear_errors()
                self.activity.configure(state='normal')
                self.activity.delete('1.0', 'end')
                self.activity.configure(state='disabled')
            elif kind == 'question':
                self._show_question(data)
            elif kind == 'qr':
                self._show_qr(*data)
            elif kind == 'running':
                mode, source, dest, checkpoint = data
                self.work = mode, source, dest
                self.metrics = 0, 0, checkpoint, ''
                self._show_running()
            elif kind == 'progress':
                self._update_progress(data)
            elif kind in ('activity', 'notice'):
                self._add_activity(data, notice=kind == 'notice')
            elif kind == 'error':
                self._add_error(data)
            elif kind == 'report':
                self.report = data
                self.report_button.state(['!disabled'])
        self.root.after(40, self._drain_events)


def main():
    root = tk.Tk()
    bridge = WindowBridge()
    window = Window(root, bridge)
    worker = Thread(target=bridge.run, name='SYMBOT fluxo')
    worker.start()
    try:
        root.mainloop()
    finally:
        if not window.finished:
            bridge.stop()
        worker.join()


if __name__ == '__main__':
    main()
