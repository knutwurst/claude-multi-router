import unittest

import openai_chat
import tool_changes


def tool(name, **more):
    return {'name': name, 'description': name, 'input_schema': {'type': 'object'}, **more}


def defined(name, **more):
    return {'type': 'tool_addition', 'tool': {'type': 'tool_definition', 'definition': tool(name)}, **more}


def text(value, **more):
    return {'type': 'text', 'text': value, **more}


def names(body):
    return [x['name'] for x in body.get('tools', [])]


class ToolChangesTest(unittest.TestCase):
    def test_plain_request_stays_the_same_object(self):
        body = {'tools': [tool('Read')], 'messages': [{'role': 'user', 'content': 'hi'}, {'role': 'user', 'content': [text('x')]}]}
        self.assertIs(tool_changes.flatten(body), body)

    def test_effort_set_on_messages_moves_to_the_request(self):
        form = {'type': 'json_schema', 'schema': {}}
        body = {'output_config': {'effort': 'high', 'format': form}, 'messages': [
            {'role': 'user', 'content': 'hi'},
            {'role': 'system', 'content': [text('rules'), defined('Read')], 'output_config': {'effort': 'medium'}},
            {'role': 'assistant', 'content': 'hello'},
            {'role': 'user', 'content': 'more'},
            {'role': 'system', 'content': [], 'output_config': {'effort': 'low'}}]}
        flat = tool_changes.flatten(body)
        self.assertEqual(flat['output_config'], {'effort': 'low', 'format': form})
        self.assertEqual(flat['messages'], [
            {'role': 'user', 'content': 'hi'}, {'role': 'system', 'content': [text('rules')]},
            {'role': 'assistant', 'content': 'hello'}, {'role': 'user', 'content': 'more'}])
        self.assertEqual(names(flat), ['Read'])
        self.assertEqual(body['output_config']['effort'], 'high')
        self.assertEqual(len(body['messages']), 5)

    def test_first_claude_code_request_reaches_chat_completions(self):
        mark = {'type': 'ephemeral'}
        body = {'tools': [tool('Read'), tool('DeferredToolPlaceholder', defer_loading=True)], 'messages': [
            {'role': 'user', 'content': 'hi'},
            {'role': 'system', 'content': [text('rules'), defined('mcp__docs__read'), defined('mcp__docs__edit', cache_control=mark)]}]}
        flat = tool_changes.flatten(body)
        self.assertEqual(names(flat), ['Read', 'mcp__docs__read', 'mcp__docs__edit'])
        self.assertEqual(flat['messages'][1]['content'], [text('rules', cache_control=mark)])
        self.assertEqual(names(body), ['Read', 'DeferredToolPlaceholder'])
        self.assertEqual(len(body['messages'][1]['content']), 3)
        sent = openai_chat.to_chat(flat, 'm', None, True)
        self.assertEqual([x['function']['name'] for x in sent['tools']], ['Read', 'mcp__docs__read', 'mcp__docs__edit'])

    def test_deferred_tool_appears_after_tool_search_found_it(self):
        found = {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 't1', 'content': [{'type': 'tool_reference', 'tool_name': 'Monitor'}]}]}
        body = {'tools': [tool('ToolSearch'), tool('Monitor', defer_loading=True), tool('CronList', defer_loading=True)], 'messages': [found]}
        flat = tool_changes.flatten(body)
        self.assertEqual(flat['tools'], [tool('ToolSearch'), tool('Monitor')])
        self.assertEqual(flat['messages'][0]['content'][0]['content'], [text('Tool loaded: Monitor')])
        self.assertEqual(names(tool_changes.flatten({**body, 'messages': []})), ['ToolSearch'])

    def test_removed_tool_can_come_back(self):
        gone = {'type': 'tool_removal', 'tool': {'type': 'tool_reference', 'name': 'Read'}}
        back = {'type': 'tool_addition', 'tool': {'type': 'tool_reference', 'name': 'Read'}}
        body = {'tools': [tool('Read'), tool('Bash')], 'messages': [{'role': 'user', 'content': 'hi'}, {'role': 'system', 'content': [gone]}]}
        flat = tool_changes.flatten(body)
        self.assertEqual(names(flat), ['Bash'])
        self.assertEqual(flat['messages'], [{'role': 'user', 'content': 'hi'}])
        body['messages'].append({'role': 'system', 'content': [back]})
        self.assertEqual(names(tool_changes.flatten(body)), ['Bash', 'Read'])


if __name__ == '__main__':
    unittest.main()
