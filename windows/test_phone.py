"""Synthetic phone input. No system clipboard, windows or network."""
import base64
import json
import os
import secrets
import time
import unittest
from unittest.mock import patch

import app
import phone
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class PhoneTests(unittest.TestCase):
    def test_authentication(self):
        key = os.urandom(32)
        challenge = secrets.token_hex(16)

        def seal(**body):
            iv = os.urandom(12)
            return base64.b64encode(iv + AESGCM(key).encrypt(
                iv, json.dumps(body).encode(), ("in:"+challenge).encode()))

        deadline = time.monotonic() + 6
        packet = seal(text="  中\n  文🦊", ts=(time.time()+65)*1000)
        self.assertEqual(phone.receive(key, challenge, packet, True, deadline), "  中\n  文🦊")
        with self.assertRaises(InvalidTag):
            phone.receive(key, secrets.token_hex(16), packet, True, deadline)
        with self.assertRaises(InvalidTag):
            phone.receive(os.urandom(32), challenge, packet, True, deadline)
        self.assertIsNone(phone.receive(key, challenge, packet, True, time.monotonic()-1))
        with self.assertRaises(KeyError):
            phone.receive(key, challenge, packet, False, deadline)
        new = os.urandom(32)
        pair = seal(pair=new.hex())
        self.assertEqual(phone.receive(key, challenge, pair, False, deadline), new)
        with self.assertRaises(KeyError):
            phone.receive(key, challenge, pair, True, deadline)

    def test_no_focus(self):
        with patch.object(app.native, "focus", return_value=None), patch.object(app, "copy_result") as copy:
            self.assertEqual(app.phone_input("draft", str), "focus")
            copy.assert_not_called()

    def test_paste_once(self):
        result = []
        text = "  你好\n  hello "
        with (patch.object(app.native, "focus", return_value=1),
              patch.object(app.native, "ready", return_value=True),
              patch.object(app.native, "classic", return_value=False),
              patch.object(app, "field_text", return_value=""),
              patch.object(app, "snapshot_clipboard", return_value=2),
              patch.object(app, "copy_result", return_value=3) as copy,
              patch.object(app.native, "paste", return_value=True) as paste,
              patch.object(app, "verified_paste", side_effect=[None, 1]),
              patch.object(app, "restore_clipboard") as restore,
              patch.object(app.QTimer, "singleShot", lambda _, callback: callback())):
            app.phone_input(text, result.append)
            copy.assert_called_once_with(text)
            paste.assert_called_once_with(1, 3)
            restore.assert_called_once_with(2, 3)
            self.assertEqual(result, ["ok"])
