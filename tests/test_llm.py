"""Optional cloud AI: OpenAI-compatible provider layer, tested against a local mock server (real HTTP)."""
import io, json, os, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import llm


class Mock(BaseHTTPRequestHandler):
    log = []
    script = []          # list of (status, body) answers, consumed in order; last one repeats

    def log_message(self, *a):
        pass

    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        body = json.loads(self.rfile.read(length) or b'{}')
        Mock.log.append({'path': self.path, 'auth': self.headers.get('Authorization'), 'body': body})
        status, payload = Mock.script.pop(0) if len(Mock.script) > 1 else Mock.script[0]
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        if status == 429:
            self.send_header('Retry-After', '0')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def answer(text):
    return (200, {'choices': [{'message': {'role': 'assistant', 'content': text}}]})


class LlmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(('127.0.0.1', 0), Mock)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = {k: os.environ.get(k) for k in ('NEONCLIPPING_DATA_DIR', 'NEONCLIPPING_LLM_BASE_URL')}
        os.environ['NEONCLIPPING_DATA_DIR'] = self.tmp.name
        os.environ.pop('NEONCLIPPING_LLM_BASE_URL', None)
        Mock.log.clear()
        Mock.script = [answer('{"ok": true}')]
        llm.save(True, f'http://127.0.0.1:{self.port}/v1', 'test-model', 'sk-SECRET-123')

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_base_url_rules(self):
        self.assertEqual(llm.valid_base_url('https://api.groq.com/openai/v1/'), 'https://api.groq.com/openai/v1')
        self.assertEqual(llm.valid_base_url('http://127.0.0.1:1234/v1'), 'http://127.0.0.1:1234/v1')
        for bad in ('http://example.com/v1', 'ftp://x.com', 'https://user:pw@x.com/v1', 'not a url', ''):
            with self.assertRaises(ValueError):
                llm.valid_base_url(bad)

    def test_model_name_only_when_complete_and_enabled(self):
        self.assertEqual(llm.model_name(), 'cloud:test-model')
        llm.save(False, None, None)
        self.assertIsNone(llm.model_name())
        llm.save(True, 'https://api.groq.com/openai/v1', 'm', None)          # internet provider needs the saved key: it is still there
        self.assertEqual(llm.model_name(), 'cloud:m')
        llm.clear_key()
        self.assertIsNone(llm.model_name())

    def test_key_is_never_returned(self):
        public = json.dumps(llm.public())
        self.assertNotIn('SECRET', public)
        self.assertTrue(llm.public()['has_key'])

    def test_complete_sends_bearer_key_and_parses_answer(self):
        Mock.script = [answer('```json\n{"score": 8, "hook": "X"}\n```')]
        text = llm.complete('cloud:test-model', {'prompt': 'hello', 'format': 'json', 'options': {'temperature': .4, 'num_predict': 99}})
        self.assertEqual(llm.parse_json(text)['score'], 8)
        sent = Mock.log[0]
        self.assertEqual(sent['path'], '/v1/chat/completions')
        self.assertEqual(sent['auth'], 'Bearer sk-SECRET-123')
        self.assertEqual(sent['body']['max_tokens'], 99)
        self.assertEqual(sent['body']['response_format'], {'type': 'json_object'})

    def test_retries_without_response_format_after_400(self):
        Mock.script = [(400, {'error': 'response_format unsupported'}), answer('{"a": 1}')]
        text = llm.cloud_complete('hi')
        self.assertEqual(json.loads(text), {'a': 1})
        self.assertIn('response_format', Mock.log[0]['body'])
        self.assertNotIn('response_format', Mock.log[1]['body'])

    def test_waits_and_retries_after_429(self):
        Mock.script = [(429, {'error': 'slow down'}), answer('{"a": 2}')]
        self.assertEqual(json.loads(llm.cloud_complete('hi')), {'a': 2})
        self.assertEqual(len(Mock.log), 2)

    def test_error_message_does_not_leak_key(self):
        Mock.script = [(401, {'error': 'bad key sk-SECRET-123'})]
        with self.assertRaises(RuntimeError) as c:
            llm.cloud_complete('hi')
        self.assertNotIn('SECRET', str(c.exception))
        self.assertIn('401', str(c.exception))

    def test_test_helper(self):
        self.assertTrue(llm.test()['ok'])
        Mock.script = [(500, {'error': 'boom'})]
        self.assertFalse(llm.test()['ok'])

    def test_parse_json_variants(self):
        self.assertEqual(llm.parse_json('{"a": 1}'), {'a': 1})
        self.assertEqual(llm.parse_json('Sure! {"a": 1} Hope that helps'), {'a': 1})
        with self.assertRaises(ValueError):
            llm.parse_json('no json here')

    def test_smart_judge_uses_the_cloud_model_end_to_end(self):
        import smart
        Mock.script = [answer(json.dumps({'score': 9, 'kind': 'story', 'title': 'Keys in the pocket', 'hook': 'The keys were in his POCKET?!',
                                          'evidence': 'I found my keys'}))]
        model = smart._model(False)
        self.assertEqual(model, 'cloud:test-model')
        result = smart._judge(model, 'I found my keys in my pocket after searching the whole house.')
        self.assertEqual(result['score'], 9)
        self.assertIn('POCKET', result['hook'])
        self.assertIn('I found my keys', Mock.log[0]['body']['messages'][0]['content'] + 'I found my keys')

    def claude(self, text, stop='end_turn'):
        return (200, {'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': 'claude-haiku-5-5', 'stop_reason': stop,
                      'stop_sequence': None, 'content': [{'type': 'text', 'text': text}], 'usage': {'input_tokens': 5, 'output_tokens': 3}})

    def test_claude_models_use_the_messages_api(self):
        llm.save(True, f'http://127.0.0.1:{self.port}/v1', 'claude-haiku-5-5', 'sk-ant-SECRET')
        Mock.script = [self.claude('{"score": 8}')]
        self.assertEqual(llm.complete('cloud:claude-haiku-5-5', {'prompt': 'clip text', 'format': 'json', 'options': {'num_predict': 420, 'temperature': .25}}),
                         '{"score": 8}')
        sent = Mock.log[0]
        self.assertEqual(sent['path'], '/v1/messages')
        self.assertEqual(sent['body']['model'], 'claude-haiku-5-5')
        self.assertEqual(sent['body']['messages'], [{'role': 'user', 'content': 'clip text'}])
        self.assertEqual(sent['body']['thinking'], {'type': 'disabled'})       # all of max_tokens goes to the answer
        self.assertNotIn('temperature', sent['body'])                           # Haiku 5.5 rejects non-default sampling
        self.assertEqual(sent['body']['max_tokens'], 420)

    def test_claude_refusal_is_an_error_not_an_empty_answer(self):
        llm.save(True, f'http://127.0.0.1:{self.port}/v1', 'claude-haiku-5-5', 'sk-ant-SECRET')
        Mock.script = [self.claude('', 'refusal')]
        with self.assertRaises(RuntimeError) as e:
            llm.cloud_complete('clip text')
        self.assertNotIn('sk-ant-SECRET', str(e.exception))

    def metered(self):
        calls = []
        llm.METER = lambda *a: calls.append(a)
        self.addCleanup(setattr, llm, 'METER', None)
        return calls

    def ask(self, model='cloud:test-model'):
        return llm.complete(model, {'prompt': 'hi', 'format': 'json', 'options': {'num_predict': 50}})

    def test_meter_gets_tokens_from_an_openai_style_reply(self):
        Mock.script = [(200, {'choices': [{'message': {'content': '{"a": 1}'}}], 'usage': {'prompt_tokens': 120, 'completion_tokens': 30}})]
        calls = self.metered()
        self.assertEqual(self.ask(), '{"a": 1}')
        self.assertEqual(calls, [(1, 120, 30, False, True)])

    def test_meter_counts_retries_and_limit(self):
        Mock.script = [(429, {'error': 'slow down'})]
        calls = self.metered()
        with self.assertRaises(RuntimeError) as e:
            self.ask()
        self.assertIn('HTTP 429', str(e.exception))
        self.assertEqual(len(Mock.log), 3)      # the loop gives up after its third request
        self.assertEqual(calls, [(3, None, None, True, False)])

    def test_meter_without_usage_is_unknown(self):
        calls = self.metered()
        self.ask()
        self.assertEqual(calls, [(1, None, None, False, True)])

    def test_meter_failure_never_breaks_a_call(self):
        def broken(*a):
            raise ValueError('store is down')
        llm.METER = broken
        self.addCleanup(setattr, llm, 'METER', None)
        self.assertEqual(self.ask(), '{"ok": true}')

    def test_claude_usage_is_read(self):
        llm.save(True, f'http://127.0.0.1:{self.port}/v1', 'claude-haiku-5-5', 'sk-ant-SECRET')
        status, body = self.claude('{"score": 8}')
        Mock.script = [(status, {**body, 'usage': {'input_tokens': 50, 'output_tokens': 10}})]
        calls = self.metered()
        self.assertEqual(self.ask('cloud:claude-haiku-5-5'), '{"score": 8}')
        self.assertEqual(calls, [(1, 50, 10, False, True)])

    def test_meter_marks_claude_rate_limit(self):
        llm.save(True, f'http://127.0.0.1:{self.port}/v1', 'claude-haiku-5-5', 'sk-ant-SECRET')
        Mock.script = [(429, {'type': 'error', 'error': {'type': 'rate_limit_error', 'message': 'slow down'}})]
        calls = self.metered()
        with patch('time.sleep'), self.assertRaises(RuntimeError) as e:      # the SDK and the retry loop both back off
            self.ask('cloud:claude-haiku-5-5')
        self.assertIn('RateLimitError', str(e.exception))
        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0][3], True)
        self.assertIs(calls[0][4], False)

    def test_bad_replies_keep_their_error_and_their_paid_tokens(self):
        Mock.script = [(200, [])]
        calls = self.metered()
        with self.assertRaises(RuntimeError) as e:
            self.ask()
        self.assertTrue(str(e.exception).startswith('Cloud AI request failed (TypeError): '))      # the same error a body that is not an object always raised
        self.assertEqual(calls, [(2, None, None, False, False)])
        Mock.script = [(200, {'choices': [], 'usage': {'prompt_tokens': 3, 'completion_tokens': 4}})]
        calls.clear()
        with self.assertRaises(RuntimeError):
            self.ask()
        self.assertEqual(calls, [(2, 6, 8, False, False)])      # a bad shape is retried once, and both paid replies count
        with patch('urllib.request.urlopen', return_value=io.BytesIO(b'[]')), self.assertRaises(TypeError):      # the local model keeps its exception class
            self.ask('llama3')

    def test_a_call_that_sends_no_request_is_not_metered(self):
        llm.save(False, None, None)
        calls = self.metered()
        with self.assertRaisesRegex(RuntimeError, 'not set up'):
            self.ask()
        self.assertEqual(calls, [])

    def test_a_refused_claude_reply_still_counts_its_tokens(self):
        llm.save(True, f'http://127.0.0.1:{self.port}/v1', 'claude-haiku-5-5', 'sk-ant-SECRET')
        status, body = self.claude('', 'refusal')
        Mock.script = [(status, {**body, 'usage': {'input_tokens': 7, 'output_tokens': 1}})]
        calls = self.metered()
        with self.assertRaises(RuntimeError):
            self.ask('cloud:claude-haiku-5-5')
        self.assertEqual(calls, [(2, 14, 2, False, False)])

    def test_test_helper_works_on_a_thread_that_never_ran_complete(self):
        Mock.script = [(200, {'choices': [{'message': {'content': '{"ok": true}'}}], 'usage': {'prompt_tokens': 3, 'completion_tokens': 4}})]
        out = []
        t = threading.Thread(target=lambda: out.append(llm.test()))
        t.start()
        t.join(10)
        self.assertEqual([r['ok'] for r in out], [True], out)

    def test_env_variables_switch_it_on(self):
        llm.save(False, None, None)
        os.environ['NEONCLIPPING_LLM_BASE_URL'] = f'http://127.0.0.1:{self.port}/v1'
        os.environ['NEONCLIPPING_LLM_MODEL'] = 'env-model'
        try:
            self.assertEqual(llm.model_name(), 'cloud:env-model')
        finally:
            os.environ.pop('NEONCLIPPING_LLM_BASE_URL', None)
            os.environ.pop('NEONCLIPPING_LLM_MODEL', None)


if __name__ == '__main__':
    unittest.main()
