"""Offline portal error fixtures; never read a member configuration or touch a scheduler."""
from io import BytesIO
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from team_portal import sync_client as client
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent / "windows"))
import team_cloud as binding

SEND = '/api/feishu/send-code'
VERIFY = '/api/feishu/verify'
PROFILE = {'url': 'https://portal.invalid', 'token': 'fake-device-private'}
PIN = '87654321'


class LimitedBody(BytesIO):
    def read(self, n=-1):
        if not 0 < n <= 2049:
            raise AssertionError('unbounded error body')
        return super().read(n)


def http_error(status, value):
    if not isinstance(value, bytes):
        value = json.dumps({'error': value, 'debug': 'fake-identity-private'}).encode()
    return HTTPError('https://portal.invalid', status, 'fake-server-private', {}, LimitedBody(value))


class MigrationErrors(unittest.TestCase):
    def failure(self, path, error):
        with patch.object(client, 'build_opener') as builder:
            builder.return_value.open.side_effect = error
            with self.assertRaises(client.FeishuCodeError) as result:
                client.request(PROFILE, path, {'code': PIN} if path == VERIFY else {})
            builder.return_value.open.assert_called_once()
        text = str(result.exception)
        for secret in ('private', PIN):
            self.assertNotIn(secret, text)
        self.assertIn('未停用本机接收端', text)
        self.assertIn('普通同步、云端复盘和本地回传保持不变', text)
        return text

    def test_quota_must_be_explicit(self):
        reason = '飞书企业月额度已用完'
        text = self.failure(SEND, http_error(502, reason))
        self.assertIn('99991403', text)
        self.assertIn('等待额度恢复', text)
        for value in (reason + ' fake-private', b'<html>private</html>', None, [reason], {},
                      b'{"error":"fake-private"', json.dumps({'error': reason}).encode() + b' ' * 3000):
            with self.subTest(payload=type(value)):
                text = self.failure(SEND, http_error(502, value))
                self.assertIn('HTTP 502', text)
                self.assertNotIn('额度', text)
        self.assertNotIn('额度', self.failure(VERIFY, http_error(502, reason)))

    def test_portal_hints(self):
        for path, status, value, expected in (
            (SEND, 502, '飞书接口未接受请求，请检查应用权限、可用范围及接收身份', '应用权限'),
            (SEND, 502, '飞书未接受请求', '应用密钥'),
            (SEND, 502, '飞书连接失败，发送结果待确认', '发送结果待确认'),
            (SEND, 502, '无法取得飞书应用访问凭据', 'App Secret'),
            (SEND, 502, '无法解密机器人凭据，请检查服务器密钥备份', '管理员'),
            (SEND, 400, '请先保存并启用自己的机器人配置', '保存并启用'),
            (SEND, 400, '请等待一分钟再发送验证码', '等待一分钟'),
            (VERIFY, 400, '验证码已失效，请重新发送', '验证码已失效'),
            (VERIFY, 400, '验证码不正确', '验证码不正确'),
            (VERIFY, 400, '机器人配置已更改，请重新绑定', '重新绑定'),
            (VERIFY, 400, '此飞书接收身份已绑定其他网站账号，请联系管理员核对', '管理员核对'),
        ):
            with self.subTest(reason=value):
                text = self.failure(path, http_error(status, value))
                self.assertIn(expected, text)
                self.assertNotIn('额度', text)

    def test_transport_failure_has_no_raw_details(self):
        for path in (SEND, VERIFY):
            text = self.failure(path, URLError('fake-network-private'))
            self.assertIn('结果待确认', text)
            self.assertNotIn('额度', text)

    def test_unrelated_errors_keep_original_behavior(self):
        for path in ('/api/sync/status', '/api/feishu/config'):
            with patch.object(client, 'build_opener') as opener:
                opener.return_value.open.side_effect = http_error(502, '飞书企业月额度已用完')
                with self.assertRaisesRegex(RuntimeError, '^云端接口拒绝请求 HTTP 502$'):
                    client.request(PROFILE, path)
                opener.return_value.open.side_effect = URLError('offline')
                with self.assertRaises(URLError):
                    client.request(PROFILE, path)

    def test_migration_never_resends_or_stops_local_before_verification(self):
        for failed in (SEND, VERIFY):
            calls = []
            def api(path, body=None):
                calls.append(path)
                if path == '/api/model':
                    return {'has_key': True}
                if path == '/api/feishu/agent':
                    self.assertIsNone(body)
                    return dict(enabled=False, capabilities=list(binding.REQUIRED_TOOLS), processing_receipt=True)
                if path == '/api/feishu/config':
                    return {'verification_required': True} if body else {'enabled': False}
                if path == failed:
                    return client.request(PROFILE, path, body)
                self.assertEqual(path, SEND)
                return {'ok': True}
            task, code = Mock(), Mock(return_value=PIN)
            with self.subTest(failed=failed), patch.object(binding, 'bot_fields', return_value={}), \
                    patch.object(client, 'build_opener') as builder:
                builder.return_value.open.side_effect = http_error(502, 'fake-private')
                with self.assertRaises(client.FeishuCodeError):
                    binding.migrate(Path('unused'), api, task, code)
                builder.return_value.open.assert_called_once()
                task.assert_not_called()
                self.assertEqual(calls.count(SEND), 1)
                self.assertEqual(calls.count(VERIFY), int(failed == VERIFY))
                self.assertEqual(code.call_count, int(failed == VERIFY))


if __name__ == '__main__':
    unittest.main()
