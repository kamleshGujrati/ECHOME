from unittest.mock import patch, MagicMock
from django.test import SimpleTestCase, override_settings

from ECHOME.SMTP import send_email_with_attachment


class SMTPTests(SimpleTestCase):
    @override_settings(GMAIL_PASSWORD="fake-app-password")
    @patch("ECHOME.SMTP.smtplib.SMTP_SSL")
    def test_send_email_with_attachment_success(self, mock_smtp_ssl):
        mock_server = MagicMock()
        mock_smtp_ssl.return_value.__enter__.return_value = mock_server

        file_info = {"bytes": b"decrypted content", "ext": ".txt"}
        result = send_email_with_attachment(
            file_info=file_info,
            to_email="user@example.com",
            time="2026-01-01 10:00",
            time_difference="1 month ago",
            subject="Hello\nWorld",
            context_extra={"note": "extra"},
        )

        self.assertTrue(result)
        mock_smtp_ssl.assert_called_once_with("smtp.gmail.com", 465)
        mock_server.login.assert_called_once_with("echhouss@gmail.com", "fake-app-password")
        mock_server.send_message.assert_called_once()

        # Check the email headers and attachment filename
        sent_msg = mock_server.send_message.call_args[0][0]
        self.assertEqual(sent_msg["To"], "user@example.com")
        self.assertEqual(sent_msg["Subject"], "Hello World")  # newline stripped
        filenames = [part.get_filename() for part in sent_msg.walk() if part.get_filename()]
        self.assertIn("attachment.txt", filenames)

    @override_settings(GMAIL_PASSWORD="wrong-password")
    @patch("ECHOME.SMTP.smtplib.SMTP_SSL")
    def test_send_email_returns_false_on_smtp_error(self, mock_smtp_ssl):
        mock_smtp_ssl.side_effect = ConnectionError("SMTP unreachable")

        file_info = {"bytes": b"data", "ext": ".pdf"}
        result = send_email_with_attachment(
            file_info=file_info,
            to_email="user@example.com",
            time="2026-01-01",
            time_difference="2 days ago",
        )
        self.assertFalse(result)