import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.preprocessing.drive_statement_replay import scan_pages


class PairedReportReplay(unittest.TestCase):
    def test_missing_coordinates_keep_scanned_page_in_review(self):
        with tempfile.TemporaryDirectory() as folder, patch("pypdf.PdfReader") as read:
            read.return_value.pages = [read.return_value]
            read.return_value.extract_text.return_value = ""
            self.assertEqual(scan_pages(Path(folder) / "source.pdf", "a"*64, Path(folder), 1), (1, {}, 0))
            self.assertEqual(list(Path(folder).iterdir()), [])
