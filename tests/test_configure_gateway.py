import stat
from email.message import Message
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import configure_gateway as gateway


class GatewayConfigTests(unittest.TestCase):
    def test_discover_verify_and_load_private_config(self):
        endpoint = "http://gateway.invalid:8001/v1/"
        api_key = "test-key"
        with patch.object(gateway, "request_json", side_effect=[
            {"data": [{"id": "served-model"}]},
            {"type": "message", "content": [{"type": "text", "text": "OK"}]},
        ]) as request:
            settings = gateway.discover(endpoint, api_key)
        self.assertEqual(request.call_args_list[0].args[0], endpoint.rstrip("/") + "/models")
        self.assertEqual(request.call_args.args[0], endpoint.rstrip("/") + "/messages")
        self.assertEqual(request.call_args.args[2]["model"], "served-model")
        self.assertEqual(settings["ANTHROPIC_BASE_URL"], "http://gateway.invalid:8001")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env.tmux-pilot"
            gateway.save_environment(settings, path)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            env = gateway.claude_environment({"ANTHROPIC_API_KEY": "stale-key"}, path)
            self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], api_key)
            self.assertNotIn("ANTHROPIC_API_KEY", env)
            path.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "private regular file"):
                gateway.claude_environment({}, path)

    def test_saved_stream_requires_message_stop(self):
        env = {"ANTHROPIC_BASE_URL": "https://gateway.invalid",
               "ANTHROPIC_AUTH_TOKEN": "test-key", "ANTHROPIC_MODEL": "served-model"}
        headers = Message()
        headers["Content-Type"] = "text/event-stream"
        with patch.object(gateway, "build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.headers = headers
            response.__iter__.side_effect = lambda: iter([
                b"event: message_start\n", b"event: message_stop\n",
            ])
            model, first, total = gateway.check_saved_stream(env)
            self.assertEqual(model, "served-model")
            self.assertLessEqual(first, total)
            response.__iter__.side_effect = lambda: iter([b"event: message_start\n"])
            with self.assertRaisesRegex(ValueError, "closed before completing"):
                gateway.check_saved_stream(env)

    def test_multiple_models_require_explicit_selection(self):
        with patch.object(gateway, "request_json", return_value={
            "data": [{"id": "one"}, {"id": "two"}],
        }) as request:
            with self.assertRaisesRegex(ValueError, "one, two"):
                gateway.discover("https://gateway.invalid", "test-key")
        request.assert_called_once()


if __name__ == "__main__":
    unittest.main()
