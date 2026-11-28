import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from toothless import brain, config
from toothless.app import Api


class Connections(unittest.TestCase):
    def test_auth_check_is_local_and_bounded(self):
        with patch.object(brain, 'find_claude_cli', return_value='/bin/claude'), patch.object(brain.subprocess, 'run') as run:
            run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps({'loggedIn': True}))
            self.assertTrue(brain.claude_cli_logged_in())
            self.assertEqual(run.call_args.args[0], ['/bin/claude', 'auth', 'status', '--json'])
            self.assertEqual(run.call_args.kwargs['timeout'], 8)
            run.side_effect = subprocess.TimeoutExpired('claude', 8)
            self.assertFalse(brain.claude_cli_logged_in())

    def test_auto_falls_back_and_explicit_provider_requires_credentials(self):
        with patch.object(config, 'BRAIN', 'auto'), patch.object(brain, 'find_claude_cli', return_value='claude'), patch.object(brain, 'claude_cli_logged_in', return_value=False), patch.object(config, 'has_key', side_effect=lambda k: k == 'GEMINI_API_KEY'):
            self.assertEqual(brain.resolve_brain(), 'gemini')
            with patch.object(config, 'BRAIN', 'anthropic'):
                self.assertEqual(brain.resolve_brain(), 'offline')

    def test_offline_message_reaches_ui(self):
        b = brain.Brain.__new__(brain.Brain)
        b.backend = None
        b.emit = Mock()
        reply = b.ask('hello')
        b.emit.assert_called_once_with('done', {'text': reply})

    def test_save_reconnect_and_busy_guard(self):
        b = SimpleNamespace(_lock=threading.Lock(), backend=object(), boot=Mock())
        app = SimpleNamespace(brain=b, emit=Mock())
        api = Api(app)
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, 'ENV_FILE', Path(tmp) / '.env'), patch.object(config, 'BRAIN', 'auto'), patch.object(config, 'GEMINI_MODEL', 'test-default'), patch.dict(os.environ, {}, clear=True):
            self.assertFalse(api.connect('unsupported')['ok'])
            self.assertFalse(api.connect('gemini', 'bad\nkey')['ok'])
            result = api.connect('gemini', 'test-key', 'test-model')
            self.assertTrue(result['ok'])
            self.assertEqual(config.BRAIN, 'gemini')
            self.assertEqual(config.GEMINI_MODEL, 'test-model')
            self.assertEqual(config.ENV_FILE.stat().st_mode & 0o777, 0o600)
            self.assertNotIn('test-key', str(api.connection_settings()))
            api.connect('gemini')
            self.assertEqual(os.environ['GEMINI_API_KEY'], 'test-key')
            b._lock.acquire()
            try:
                self.assertFalse(api.connect('anthropic')['ok'])
                self.assertEqual(config.BRAIN, 'gemini')
            finally:
                b._lock.release()

    def test_reconnect_clears_stale_backend(self):
        b = brain.Brain.__new__(brain.Brain)
        b.backend = object()
        b.emit = Mock()
        with patch.object(brain, 'resolve_brain', return_value='offline'):
            b.boot()
        self.assertIsNone(b.backend)
        self.assertEqual(b.mode, 'offline')


if __name__ == '__main__':
    unittest.main()
