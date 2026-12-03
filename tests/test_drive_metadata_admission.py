"""Offline fixtures for the manual, root-only Drive metadata workflow."""
from email.message import Message
from hashlib import sha256
import json
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

from src.data_collection import drive_metadata_admission as admission
from src.data_collection import drive_sync


class DriveMetadataAdmissionTests(TestCase):
    roots = ("fixture-raw", "fixture-ocr")

    def setUp(self):
        allow = patch.object(drive_sync, "APPROVED_ROOT_HASHES", {sha256(r.encode()).hexdigest() for r in self.roots})
        allow.start()
        self.addCleanup(allow.stop)
        self.connect = Mock()
        self.connection = self.connect.return_value

    def response(self, root, *, status=200, content_type="application/json", **fields):
        response = MagicMock()
        response.__enter__.return_value = response
        response.headers = Message()
        response.headers["Content-Type"] = content_type
        response.status = status
        body = {"id": root, "mimeType": drive_sync.FOLDER, "trashed": False, **fields}
        response.read.return_value = json.dumps(body).encode()
        return response

    def test_both_roots_must_be_approved_before_first_request(self):
        for roots, token in ((self.roots, ""), ((self.roots[0], "other"), "token"), (self.roots[:1], "token"),
                             (self.roots + ("extra",), "token"), ((self.roots[0],)*2, "token"),
                             ((self.roots[0], None), "token")):
            with self.subTest(roots=roots):
                counts = admission.verify_roots(roots, token, self.connect)
                self.assertEqual(counts, {"requests": 0, "verified_roots": 0})
                self.connect.assert_not_called()

    def test_only_two_metadata_gets_to_fixed_host_and_each_root(self):
        replies = [self.response(root) for root in self.roots]
        self.connection.getresponse.side_effect = replies
        self.assertEqual(admission.verify_roots(self.roots, "fixture-token", self.connect),
                         {"requests": 2, "verified_roots": 2})
        self.connect.assert_called_once_with("www.googleapis.com", timeout=15)
        calls = self.connection.request.call_args_list
        self.assertEqual(len(calls), 2)
        for root, call, response in zip(self.roots, calls, replies):
            method, url = call.args
            parts = urlsplit(url)
            self.assertEqual((method, parts.netloc, parts.path), ("GET", "", "/drive/v3/files/"+root))
            self.assertEqual(parse_qs(parts.query), {"fields": ["id,mimeType,trashed"], "supportsAllDrives": ["true"]})
            self.assertEqual(call.kwargs, {"headers": {"Authorization": "Bearer fixture-token", "Accept": "application/json"}})
            response.read.assert_called_once_with(2049)

    def test_redirect_denial_or_content_does_not_trigger_download_or_retry(self):
        for response in (self.response("unused", status=302), self.response("unused", status=403),
                         self.response("unused", content_type="application/pdf")):
            with self.subTest(status=response.status):
                self.connection.reset_mock()
                self.connection.getresponse.return_value = response
                self.assertEqual(admission.verify_roots(self.roots, "fixture", self.connect),
                                 {"requests": 1, "verified_roots": 0})
                self.connection.request.assert_called_once()
                response.read.assert_not_called()

    def test_response_must_match_requested_root_and_only_expected_fields(self):
        for response in (self.response("other"), self.response(self.roots[0], trashed=True),
                         self.response(self.roots[0], mimeType="image/png"), self.response(self.roots[0], extra=1)):
            with self.subTest(reply=response.read.return_value):
                self.connection.getresponse.return_value = response
                self.assertEqual(admission.verify_roots(self.roots, "fixture", self.connect),
                                 {"requests": 1, "verified_roots": 0})
