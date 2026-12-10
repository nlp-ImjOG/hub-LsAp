import io
import json
import os
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from shopbot import Shopbot


CASES = (
    ('这款充电器能给我的笔记本充电吗？', (), 'presales', '售前 Agent', None),
    ('我还没下单，周五前能送到吗？', (), 'presales', '售前 Agent', None),
    ('昨天买的耳机充不上电，怎么排查？', (), 'aftersales', '售后 Agent', None),
    ('我的订单显示已签收，但我没收到。', (), 'logistics', '物流 Agent', None),
    ('耳机有故障，我想换一副。', (), 'returns', '退换货 Agent', None),
    ('我寄回的退货包裹送到了吗？', (), 'returns', '退换货 Agent', None),
    ('巴黎是哪个国家的首都？', (), 'out_of_scope', None, '不知道'),
    ('那个怎么办？', (), 'clarify', None, '你想先处理哪件事？可以说一下具体问题。'),
    ('那什么时候能到？', ({'role': 'user', 'content': '我下单的鞋子已经发货了。'},),
     'logistics', '物流 Agent', None),
    ('退款怎么申请？另外，这个商品还有现货吗？', (),
     'clarify', None, '你想先处理哪件事？可以说一下具体问题。'),
    ('明天会下雨吗？还有，我下单的鞋子发货了吗？', (), 'logistics', '物流 Agent', None),
)


def body_as_stream(body):
    return io.BytesIO(json.dumps(body).encode('utf-8'))


def jev_response(intent):
    return body_as_stream({
        'model': 'decision-model',
        'request_id': 'example-request',
        'answers': {'intent': {
            'type': 'choice', 'choice': intent, 'probabilities': {intent: 1.0}, 'confidence': 0.91,
        }},
        'usage': {'input_tokens': 100},
        'latency_ms': 50,
    })


class ShopbotTest(unittest.TestCase):
    def setUp(self):
        self.bot = Shopbot('test-key', chat_model='test-model')

    def test_jev_receives_the_current_message_history_and_six_choices(self):
        message, history, _, _, _ = CASES[8]
        with patch('shopbot.urlopen', return_value=jev_response('logistics')) as send:
            result = self.bot.route(message, history)

        send.assert_called_once()
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, 'https://maas.qianwenaiapi.com/compatible-mode/v1/systemone')
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.get_header('Authorization'), 'Bearer test-key')
        self.assertEqual(request.get_header('Content-type'), 'application/json')
        body = json.loads(request.data)
        self.assertEqual(body['model'], 'decision-model')
        self.assertEqual(body['state'], {'message': message, 'history': list(history)})
        question = body['questions']['intent']
        self.assertEqual(question['type'], 'choice')
        self.assertEqual(set(question['criteria']), {
            'presales', 'aftersales', 'logistics', 'returns', 'out_of_scope', 'clarify',
        })
        self.assertEqual(result.confidence, 0.91)
        self.assertEqual(result.probabilities, {'logistics': 1.0})

    def test_documented_routes(self):
        for message, history, intent, agent, reply in CASES:
            with self.subTest(message=message):
                with patch('shopbot.urlopen', return_value=jev_response(intent)) as send:
                    result = self.bot.route(message, history)
                send.assert_called_once()
                self.assertEqual((result.intent, result.agent, result.reply), (intent, agent, reply))

    def test_chat_calls_only_the_selected_agent_and_returns_its_reply(self):
        chat_instructions = set()
        for message, _, intent, agent, _ in (CASES[index] for index in (0, 2, 3, 4)):
            with self.subTest(agent=agent):
                chat_response = body_as_stream({'choices': [{'message': {'content': '客服回复'}}]})
                with patch('shopbot.urlopen', side_effect=[jev_response(intent), chat_response]) as send:
                    result = self.bot.chat(message)
                self.assertEqual((result.intent, result.agent, result.reply), (intent, agent, '客服回复'))
                self.assertEqual(send.call_count, 2)
                request = send.call_args.args[0]
                self.assertEqual(request.full_url,
                                 'https://maas.qianwenaiapi.com/compatible-mode/v1/chat/completions')
                body = json.loads(request.data)
                self.assertEqual(body['model'], 'test-model')
                self.assertEqual(body['messages'][-1], {'role': 'user', 'content': message})
                self.assertEqual(body['messages'][0]['role'], 'system')
                self.assertIn(agent, body['messages'][0]['content'])
                chat_instructions.add(body['messages'][0]['content'])
        self.assertEqual(len(chat_instructions), 4)

    def test_fixed_responses_do_not_call_chat(self):
        for message, _, intent, _, reply in CASES[6:8]:
            with self.subTest(intent=intent):
                with patch('shopbot.urlopen', return_value=jev_response(intent)) as send:
                    result = self.bot.chat(message)
                send.assert_called_once()
                self.assertEqual((result.intent, result.agent, result.reply), (intent, None, reply))

    def test_invalid_jev_response_fails_without_calling_an_agent(self):
        for response in (jev_response('unexpected'), body_as_stream({'answers': []}), io.BytesIO(b'!')):
            with self.subTest(response=response):
                with patch('shopbot.urlopen', return_value=response) as send:
                    result = self.bot.chat('鞋子发货了吗？')
                send.assert_called_once()
                self.assertIsNone(result.agent)
                self.assertEqual(result.reply, '服务暂时不可用，请稍后再试。')
                self.assertIsNotNone(result.error)

    def test_rejected_jev_request_stops_before_the_agent(self):
        error = HTTPError('https://maas.qianwenaiapi.com', 401, 'Unauthorized', {}, None)
        with patch('shopbot.urlopen', side_effect=error) as send:
            result = self.bot.chat('订单什么时候到？')
        send.assert_called_once()
        self.assertIsNone(result.agent)
        self.assertEqual(result.reply, '服务暂时不可用，请稍后再试。')
        self.assertIn('401', result.error)

    def test_agent_failure_returns_the_service_message(self):
        with patch('shopbot.urlopen', side_effect=[jev_response('returns'), TimeoutError]):
            result = self.bot.chat('这双鞋能退吗？')
        self.assertEqual((result.intent, result.agent), ('returns', '退换货 Agent'))
        self.assertEqual(result.reply, '服务暂时不可用，请稍后再试。')
        self.assertIsNotNone(result.error)


def verify_cloud():
    key = os.environ.get('DASHSCOPE_API_KEY', '').strip()
    if not key:
        print('请先配置 DASHSCOPE_API_KEY。', file=sys.stderr)
        return 2

    bot = Shopbot(key)
    passed = 0
    for index, (message, history, intent, agent, reply) in enumerate(CASES, start=1):
        result = bot.route(message, history)
        if result.error:
            print(f'第 {index} 条样例请求失败。{result.error}', file=sys.stderr)
            return 2
        matched = (result.intent, result.agent, result.reply) == (intent, agent, reply)
        passed += int(matched)
        status = '通过' if matched else '不符'
        outcome = result.agent or result.reply
        print(f'{index:2} {status}  预期 {intent}  实际 {result.intent}  {outcome}  {message}', flush=True)
    print(f'云端分类与路由验收 {passed}/{len(CASES)} 条通过。')
    return 0 if passed == len(CASES) else 1


if __name__ == '__main__':
    if sys.argv[1:] == ['--live']:
        sys.exit(verify_cloud())
    unittest.main()
