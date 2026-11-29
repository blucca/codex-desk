"""Shared loopback fixture for the installed workbench journeys."""
import copy
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
from test_approval_lifecycle import NativeHTTPFixture
from codex_desk.server import handler
from codex_desk.drafts import save_draft, load_draft
from codex_desk.followups import add_followup, followup_snapshot
from codex_desk.evidence_reference import capture_reference, format_evidence_block
from codex_desk.handoff import visible_text

ACCESS = 'local-workbench-fixture'
SOURCE, TURN, ITEM = 'source-A', 'source-turn', 'source-command'
INSTRUCTION_ITEM, RESPONSE_ITEM = 'source-instruction', 'source-response'
CWD_ITEM, CWD_COMMAND = 'source-build-command', 'bun run build'
CWD_QUOTE = "src/pages/settings.tsx(131,17): error TS2304: Cannot find name 'confirmDialog'."
LINKED_ITEM, LINKED_THREAD = 'source-linked-collaboration', 'source-linked-original'
LINKED_TURN, LINKED_COMMAND_ITEM, LINKED_RESPONSE_ITEM = 'source-linked-turn', 'source-linked-command', 'source-linked-response'
CONTINUED_TURN, CONTINUED_INSTRUCTION_ITEM, CONTINUED_RESPONSE_ITEM = 'source-continued-turn', 'source-continued-instruction', 'source-continued-response'
CONTINUED_INSTRUCTION = 'Check the earlier dashboard build before preparing the next task.'
CONTINUED_RESPONSE = 'Use the earlier dashboard build result before changing the next task.'
PARAGRAPH_ITEM = 'source-paragraph'
PARAGRAPH_CLUE, PARAGRAPH_RAW = 'Hello World', 'Hello\nWorld'
MULTIWORD_ITEM = 'source-inline-phrase'
FIRST_CLUE, FIRST_RAW = 'Example of Inline code', 'Example of `Inline code`'
FIRST_QUOTE = FIRST_RAW[:-1]
INSTRUCTION_CLUE = 'HTTP status: 400\nExpected attempts: 1'
INSTRUCTION = 'Inspect the checkout retry limit before repeating the failing check.\n'+INSTRUCTION_CLUE
ANSWER_CLUE = 'Your codex launcher'
ANSWER_RAW = 'Your `codex` launcher'
RESPONSE = 'Your `codex` launcher is configured. Keep **the configured** [two-attempt limit](https://example.com/path); inspect the original supplied tool result before changing the check.'
QUOTE = 'Retry budget: 2 attempts. Café🙂 remains exact.'
DRAFT = 'Keep B as an unsent Plan while checking the original.'
NEWER = 'Newer unsent Plan — keep this after the completed request.'
FIND_CLUE = 'Original beginning\nOriginal numbered source line 🌱'
RAW_FIND_CLUE = 'Original \x1b[32mbeginning\x1b[m\r\nOriginal numbered source line 🌱'
OUTPUT = RAW_FIND_CLUE + '\n' + ('Original numbered source line 🌱\n' * 899) + QUOTE + '\nOriginal end'


class WorkbenchFixture(NativeHTTPFixture):
    def runTest(self):
        pass

    def start(self):
        self.setUp()
        self.close_server()
        self.desk.store.update(self.identifier, status='ready', thread_saved=1)
        save_draft(self.desk.store, self.identifier, DRAFT, 'plan', 0)
        add_followup(self.desk.store, self.identifier, 'Paused Work instruction', 'native')
        add_followup(self.desk.store, self.identifier, 'Paused Plan instruction', 'plan')
        self.other = self.desk.store.create(str(self.path), 'default', name='Other task')
        save_draft(self.desk.store, self.other, 'Other task remains unsent.', 'plan', 0)
        self.original = {'id': SOURCE, 'name': 'Older retry decision',
            'cwd': str(self.path / 'removed-A'), 'updatedAt': 1795800000,
            'turns': [{'id': TURN, 'status': 'completed', 'items': [
                {'id': INSTRUCTION_ITEM, 'type': 'userMessage',
                 'content': [{'type': 'text', 'text': INSTRUCTION}]},
                {'id': ITEM, 'type': 'mcpToolCall', 'server': 'fixture', 'tool': 'inspect_retry',
                 'status': 'completed', 'arguments': {'task': 'checkout'},
                 'result': {'content': [
                     {'type': 'text', 'text': OUTPUT.rsplit('\nOriginal end', 1)[0]},
                     {'type': 'text', 'text': 'Original end'}]}},
                {'id': CWD_ITEM, 'type': 'commandExecution', 'command': CWD_COMMAND,
                 'cwd': str(self.path / 'removed-A' / 'dashboard'), 'status': 'failed',
                 'exitCode': 1, 'aggregatedOutput': CWD_QUOTE+'\n'},
                {'id': PARAGRAPH_ITEM, 'type': 'agentMessage',
                 'phase': 'commentary', 'text': PARAGRAPH_RAW},
                {'id': MULTIWORD_ITEM, 'type': 'agentMessage',
                 'phase': 'commentary', 'text': FIRST_RAW},
                {'id': RESPONSE_ITEM, 'type': 'agentMessage',
                 'phase': 'final_answer', 'text': RESPONSE}]}]}
        self.http, self.history_calls = [], []
        self.fail_history_once = False
        self.linked_original = self.linked_parent_item = None
        self.hold_next_linked_read = False
        self.linked_reply_entered, self.linked_reply_release = threading.Event(), threading.Event()
        self.linked_reply_release.set()
        self.hold_next_history_read = False
        self.history_reply_entered, self.history_reply_release = threading.Event(), threading.Event()
        self.history_reply_release.set()
        self.drop_reply = False
        self.hold_reply = False
        self.reply_entered, self.reply_release = threading.Event(), threading.Event()
        self.reply_release.set()
        self.runtime.lock, self.runtime.pending = threading.Lock(), {}
        self.runtime.reader, self.runtime.stderr_reader = Mock(), Mock()
        self.runtime.request = self.transport
        owner = self

        class Catalog:
            def request(self, method, params, timeout=30):
                owner.history_calls.append({'method': method, 'params': copy.deepcopy(params)})
                if method == 'thread/list':
                    return {'data': [{k: v for k, v in owner.original.items() if k != 'turns'}], 'nextCursor': None}
                if method == 'thread/read' and params == {'threadId': LINKED_THREAD, 'includeTurns': True} and owner.linked_original is not None:
                    snapshot = copy.deepcopy(owner.linked_original)
                    if owner.hold_next_linked_read:
                        owner.hold_next_linked_read = False
                        owner.linked_reply_entered.set()
                        assert owner.linked_reply_release.wait(20), 'Unreleased linked original read'
                    return {'thread': snapshot}
                assert method == 'thread/read' and params == {'threadId': SOURCE, 'includeTurns': True}
                if owner.fail_history_once:
                    owner.fail_history_once = False
                    raise RuntimeError('Original history temporarily unavailable')
                snapshot = copy.deepcopy(owner.original)
                if owner.hold_next_history_read:
                    owner.hold_next_history_read = False
                    owner.history_reply_entered.set()
                    assert owner.history_reply_release.wait(20), 'Unreleased original read'
                return {'thread': snapshot}

        class Reader(Catalog):
            def __init__(self, *args):
                self.closing = False
                self.process = Mock()
                self.process.poll.return_value = None

            def close(self):
                self.closing = True
                self.process.poll.return_value = 0

        self.reader_type = Reader
        self.desk.catalog = lambda: Catalog()
        # Initial fixture events have no bearing on this remembered original.
        self.runtime.thread_result = {'thread': {'id': 'native-original', 'turns': []}}

        class Handler(handler(self.desk, ACCESS)):
            def do_GET(self):
                owner.http.append(('GET', self.path))
                super().do_GET()

            def do_POST(self):
                owner.http.append(('POST', self.path))
                super().do_POST()

            def reply(self, value, status=200):
                if self.path == '/api/turn' and status == 200:
                    owner.reply_entered.set()
                    if owner.hold_reply:
                        assert owner.reply_release.wait(20), 'Unreleased completed request'
                    if owner.drop_reply:
                        owner.drop_reply = False
                        self.close_connection = True
                        return
                super().reply(value, status)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server_thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        self.server_thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}/#access={ACCESS}'

    def add_continued_instruction(self):
        """Freeze one later supplied task referring to this original's earlier build."""
        assert not any(turn['id'] == CONTINUED_TURN for turn in self.original['turns'])
        command, = (item for item in self.original['turns'][0]['items'] if item['id'] == CWD_ITEM)
        text = visible_text(command); start = text.index(CWD_QUOTE)
        self.continued_command_reference = capture_reference(self.original,
            native_home=self.desk.native_home_namespace(), thread_id=SOURCE, turn_id=TURN, item_id=CWD_ITEM,
            quote_start=start, quote_end=start+len(CWD_QUOTE), text_for_item=visible_text, expected_quote=CWD_QUOTE)
        instruction = CONTINUED_INSTRUCTION+'\n\n'+format_evidence_block(self.continued_command_reference)
        self.original['turns'].append({'id': CONTINUED_TURN, 'status': 'completed', 'items': [
            {'id': CONTINUED_INSTRUCTION_ITEM, 'type': 'userMessage', 'content': [{'type': 'text', 'text': instruction}]},
            {'id': CONTINUED_RESPONSE_ITEM, 'type': 'agentMessage', 'phase': 'final_answer', 'text': CONTINUED_RESPONSE}]})
        return instruction

    def add_linked_original(self):
        """Let the existing next Run supply one explicit linked-agent relationship."""
        assert self.linked_original is None and not self.requests
        self.linked_parent_item = {'id': LINKED_ITEM, 'type': 'collabAgentToolCall',
            'tool': 'spawnAgent', 'status': 'completed', 'senderThreadId': 'native-original',
            'receiverThreadIds': [LINKED_THREAD], 'agentsStates': {LINKED_THREAD: {'status': 'completed'}},
            'prompt': 'Read the supplied earlier dashboard build result.'}
        self.linked_original = {'id': LINKED_THREAD, 'name': 'Supplied linked build check', 'cwd': str(self.path),
            'turns': [{'id': LINKED_TURN, 'status': 'completed', 'items': [
                {'id': LINKED_COMMAND_ITEM, 'type': 'commandExecution', 'command': 'pwd',
                 'cwd': str(self.path), 'status': 'completed', 'exitCode': 0, 'aggregatedOutput': str(self.path)+'\n'},
                {'id': LINKED_RESPONSE_ITEM, 'type': 'agentMessage', 'phase': 'final_answer',
                 'text': 'The supplied linked build result is available in this original.'}]}]}

    def transport(self, method, params):
        assert method == 'turn/start'
        self.requests.append({'method': method, 'params': copy.deepcopy(params)})
        turn = 'completed-task'
        events = [{'method': 'turn/started', 'params': {'threadId': 'native-original', 'turn': {'id': turn, 'status': 'inProgress'}}}]
        if self.linked_parent_item is not None:
            events.append({'method': 'item/completed', 'params': {'threadId': 'native-original', 'turnId': turn,
                           'item': copy.deepcopy(self.linked_parent_item)}})
        events.extend([
            {'method': 'item/completed', 'params': {'threadId': 'native-original', 'turnId': turn, 'item': {
                'id': 'answer', 'type': 'agentMessage', 'text': 'Completed native result. ' + FIRST_RAW}}},
            {'method': 'turn/completed', 'params': {'threadId': 'native-original', 'turn': {'id': turn, 'status': 'completed'}}},
        ])
        with self.runtime.lifecycle_lock:
            for event in events:
                self.runtime._message(event)
        if self.linked_parent_item is not None:
            self.runtime.thread_result = {'thread': {'id': 'native-original', 'cwd': str(self.path),
                'turns': [{'id': turn, 'status': 'completed', 'items': [copy.deepcopy(self.linked_parent_item),
                    {'id': 'answer', 'type': 'agentMessage', 'text': 'Completed native result. ' + FIRST_RAW}]}]}}
        return {'turn': {'id': turn, 'status': 'inProgress'}}

    def prepared(self):
        return {'draft': load_draft(self.desk.store, self.identifier),
                'queue': followup_snapshot(self.desk.store, self.identifier),
                'other': load_draft(self.desk.store, self.other)}

    def stop(self):
        self.linked_reply_release.set()
        self.history_reply_release.set()
        self.reply_release.set()
        self.doCleanups()
