from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock
from django.test import SimpleTestCase
from django.utils import timezone

from worker.utility_functions import utility_functions


class UtilityFunctionsTests(SimpleTestCase):
    def setUp(self):
        self.utils = utility_functions()

    def test_detailed_time_difference_just_now(self):
        now = timezone.now()
        self.assertEqual(self.utils.detailed_time_difference(now), "just now")

    def test_detailed_time_difference_past_single_and_multiple_units(self):
        past_single = timezone.now() - timedelta(days=1, seconds=0)
        self.assertIn("1 day", self.utils.detailed_time_difference(past_single, max_units=1))
        self.assertTrue(self.utils.detailed_time_difference(past_single).endswith("ago"))

        past_multi = timezone.now() - timedelta(days=2, hours=3, minutes=15)
        result = self.utils.detailed_time_difference(past_multi, max_units=3)
        self.assertIn("2 days", result)
        self.assertIn("3 hours", result)
        self.assertIn("and", result)
        self.assertTrue(result.endswith("ago"))

    def test_detailed_time_difference_future_and_naive_datetime(self):
        future = timezone.now() + timedelta(hours=2, minutes=5)
        result = self.utils.detailed_time_difference(future, max_units=2)
        self.assertTrue(result.startswith("in "))

        # Naive datetime is converted safely
        naive_past = datetime.utcnow() - timedelta(minutes=10)
        naive_result = self.utils.detailed_time_difference(naive_past)
        self.assertTrue(naive_result.endswith("ago"))

    def test_get_file_type_png_and_pdf(self):
        # Standard PNG magic header
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
        mime, ext = self.utils.get_file_type(png_bytes)
        self.assertEqual(mime, "image/png")
        self.assertEqual(ext, ".png")

        # Standard PDF header
        pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj"
        mime, ext = self.utils.get_file_type(pdf_bytes)
        self.assertEqual(mime, "application/pdf")
        self.assertEqual(ext, ".pdf")

    def test_get_file_type_text_and_unknown_binary(self):
        mime, ext = self.utils.get_file_type(b"Hello plain text file")
        self.assertEqual(mime, "text/plain")
        self.assertEqual(ext, ".txt")

        # Invalid UTF-8 bytes that are not a known file format
        unknown_bytes = b"\xff\xfe\xfd\xfc\x80\x81"
        mime, ext = self.utils.get_file_type(unknown_bytes)
        self.assertEqual(mime, "application/octet-stream")
        self.assertEqual(ext, ".bin")

    @patch("worker.utility_functions.MutagenFile")
    @patch("worker.utility_functions.filetype.guess", return_value=None)
    def test_get_file_type_audio_and_mutagen_error(self, mock_guess, mock_mutagen):
        fake_audio = MagicMock()
        fake_audio.mime = ["audio/mpeg"]
        mock_mutagen.return_value = fake_audio

        mime, ext = self.utils.get_file_type(b"fake-mp3-data")
        self.assertEqual((mime, ext), ("audio/mpeg", ".mp3"))

        fake_audio.mime = ["audio/wav"]
        mime, ext = self.utils.get_file_type(b"fake-wav-data")
        self.assertEqual((mime, ext), ("audio/wav", ".wav"))

        # Mutagen exception falls back cleanly
        mock_mutagen.side_effect = RuntimeError("corrupt audio")
        mime, ext = self.utils.get_file_type(b"bad-audio")
        self.assertEqual((mime, ext), ("application/octet-stream", ".bin"))