"""A question asked with buttons in the chat becomes a card with no filler line of its own (task 1992)."""
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')


def load_cli():
    loader = importlib.machinery.SourceFileLoader('tasks_cli_chat', os.path.join(ROOT, 'client', 'tasks'))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader('tasks_cli_chat', loader))
    loader.exec_module(module)
    return module


class ChatCard(unittest.TestCase):
    def shown(self, ev):
        cli = load_cli()
        sent = []
        with mock.patch.object(cli, 'hooks_off', return_value=False), \
                mock.patch.object(cli, 'open_question_for_box', return_value=None), \
                mock.patch.object(cli, 'quick', side_effect=lambda path, body=None, **k: sent.append((path, body))):
            cli.hook_ask_shown(ev)
        self.assertEqual(len(sent), 1)
        return sent[0][1]

    def transcript(self, rows):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, 's.jsonl')
        with open(path, 'w') as f:
            f.write('\n'.join(json.dumps(r) for r in rows) + '\n')
        return path

    def test_card_has_no_filler_line_and_says_what_each_button_does(self):
        body = self.shown({'session_id': 'abc', 'cwd': ROOT, 'tool_use_id': 't1', 'tool_input': {'questions': [
            {'question': 'Ship it?', 'header': 'ship', 'options': [{'label': 'Yes', 'description': 'goes live now'},
                                                                   {'label': 'No', 'description': 'stays private'}]}]}})
        self.assertEqual(body['question'], 'Ship it?')
        self.assertNotIn('in the chat', body['context'])  # task 1992: no "asked with buttons in the chat" filler
        self.assertEqual(body['context'], '- **Yes**: goes live now\n- **No**: stays private')

    def test_card_carries_the_session_name_and_the_words_above_the_buttons(self):
        path = self.transcript([
            {'type': 'custom-title', 'customTitle': 'Beta release', 'sessionId': 'abc'},
            {'type': 'user', 'message': {'role': 'user', 'content': 'is the beta ready?'}},
            {'type': 'assistant', 'message': {'id': 'm0', 'content': [{'type': 'text', 'text': 'Old words, before his message.'}]}},
            {'type': 'user', 'message': {'role': 'user', 'content': 'ship it if it is'}},
            {'type': 'assistant', 'message': {'id': 'm1', 'content': [{'type': 'text', 'text': 'Checking the build now.'}]}},
            {'type': 'assistant', 'message': {'id': 'm2', 'content': [{'type': 'tool_use', 'id': 'call1', 'name': 'Bash', 'input': {}}]}},
            {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'call1'}]}},
            {'type': 'assistant', 'message': {'id': 'm3', 'content': [{'type': 'thinking', 'thinking': ''}]}},
            {'type': 'assistant', 'message': {'id': 'm3', 'content': [{'type': 'text', 'text': 'Both layout bugs are fixed.'}]}},
            {'type': 'assistant', 'message': {'id': 'm3', 'content': [{'type': 'tool_use', 'id': 't1', 'name': 'AskUserQuestion'}]}},
        ])
        body = self.shown({'session_id': 'abc', 'cwd': ROOT, 'tool_use_id': 't1', 'transcript_path': path,
                           'tool_input': {'questions': [{'question': 'Release it?', 'options': [
                               {'label': 'Go', 'description': 'users see it in 6 hours'}]}]}})
        self.assertEqual(body['context'], 'From the session "Beta release".\n\nBoth layout bugs are fixed.')

    def test_a_progress_line_before_other_tool_work_is_not_the_why(self):
        path = self.transcript([
            {'type': 'custom-title', 'customTitle': 'Beta release', 'sessionId': 'abc'},
            {'type': 'assistant', 'message': {'id': 'm1', 'content': [{'type': 'text', 'text': 'A reviewer is checking it.'}]}},
            {'type': 'assistant', 'message': {'id': 'm1', 'content': [{'type': 'tool_use', 'id': 'c1', 'name': 'Bash'}]}},
            {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'c1'}]}},
        ])
        body = self.shown({'session_id': 'abc', 'cwd': ROOT, 'tool_use_id': 't1', 'transcript_path': path,
                           'tool_input': {'questions': [{'question': 'Release it?', 'options': [
                               {'label': 'Go', 'description': 'users see it in 6 hours'}]}]}})
        self.assertEqual(body['context'], 'From the session "Beta release".')

    def test_words_from_before_his_last_message_are_not_used(self):
        path = self.transcript([
            {'type': 'assistant', 'message': {'id': 'm0', 'content': [{'type': 'text', 'text': 'Old words.'}]}},
            {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': 'go on'}]}},
        ])  # the call's own line not written yet when the dialog came up
        body = self.shown({'session_id': 'abc', 'cwd': ROOT, 'tool_use_id': 't9', 'transcript_path': path,
                           'tool_input': {'questions': [{'question': 'Release it?', 'options': [
                               {'label': 'Go', 'description': 'users see it in 6 hours'}]}]}})
        self.assertEqual(body['context'], '- **Go**: users see it in 6 hours')

if __name__ == '__main__':
    unittest.main()
