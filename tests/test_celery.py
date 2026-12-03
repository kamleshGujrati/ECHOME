

from datetime import timedelta
from unittest.mock import patch
from django.test import TestCase
from django.utils import timezone

from ECHOME.celery_app import app as celery_app
from ECHOME.models import TimeCapsule, File
from accounts.models import User
from worker.models import ScheduledTaskLog
from worker.tasks import (
    do_uploads,
    send_notification,
    run_send_notification,
    cleanup_old_logs,
)


class CeleryConfigTests(TestCase):
    def test_celery_app_configuration(self):
        self.assertEqual(celery_app.main, "ECHOME")
        self.assertEqual(celery_app.conf.task_serializer, "json")
        self.assertEqual(celery_app.conf.result_serializer, "json")
        self.assertIn("json", celery_app.conf.accept_content)

    def test_worker_tasks_are_registered(self):
        self.assertIn("worker.tasks.do_uploads", celery_app.tasks)
        self.assertIn("worker.tasks.run_send_notification", celery_app.tasks)


class DoUploadsTaskTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            username="uploader",
            email="uploader@example.com",
            full_name="Uploader",
            password_hash="hashed",
        )
        self.capsule = TimeCapsule.create_capsule(
            self.user, "dest@example.com", "yet to store", "pass", 300, "txt", "text/plain"
        )
        self.file_id = File.saveFile(b"encrypted-bytes")

    @patch("worker.tasks.contract.store_data")
    @patch("worker.tasks.ipfsClient.upload_and_get_cid")
    def test_do_uploads_success(self, mock_upload, mock_store):
        full_cid = "QmFullIpfsHash1234567890"
        mock_upload.return_value = full_cid

        do_uploads(self.file_id, self.capsule.id)

        self.capsule.refresh_from_db()
        self.assertEqual(self.capsule.cid, full_cid[-12:])
        self.assertFalse(File.objects.filter(id=self.file_id).exists())
        mock_store.assert_called_once_with(full_cid, 300)

    @patch("worker.tasks.ipfsClient.upload_and_get_cid", return_value=None)
    def test_do_uploads_ipfs_failure_marks_failed(self, mock_upload):
        do_uploads(self.file_id, self.capsule.id)

        self.capsule.refresh_from_db()
        self.assertEqual(self.capsule.status, "failed")

    @patch("worker.tasks.ipfsClient.delete_file_by_cid")
    @patch("worker.tasks.contract.store_data", side_effect=RuntimeError("chain down"))
    @patch("worker.tasks.ipfsClient.upload_and_get_cid", return_value="QmChainFail123456")
    def test_do_uploads_blockchain_failure_cleans_up_ipfs(self, mock_upload, mock_store, mock_del):
        do_uploads(self.file_id, self.capsule.id)

        self.capsule.refresh_from_db()
        self.assertEqual(self.capsule.status, "failed")
        mock_del.assert_called_once_with("QmChainFail123456")


class SendNotificationTaskTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            username="notifier",
            email="notifier@example.com",
            full_name="Notifier",
            password_hash="hashed",
        )
        self.full_cid = "QmVeryLongIpfsHash123456"
        self.capsule = TimeCapsule.create_capsule(
            self.user,
            "receiver@example.com",
            self.full_cid[-12:],
            "secret-pass",
            60,
            ".txt",
            "text/plain",
        )

    @patch("worker.tasks.contract.get_expired_data", return_value={"cids": [], "count": 0})
    def test_send_notification_no_expired_cids(self, mock_expired):
        send_notification()
        log = ScheduledTaskLog.objects.latest("id")
        self.assertEqual(log.status, "completed")
        self.assertIn("No expired CIDs", log.details)
        self.assertIsNotNone(log.completed_at)

    @patch("worker.tasks.send_email_with_attachment", return_value=True)
    @patch("worker.tasks.utility_client.detailed_time_difference", return_value="1 minute ago")
    @patch("worker.tasks.utility_client.decrypt_aes256_cbc", return_value=b"decrypted text")
    @patch("worker.tasks.ipfsClient.delete_file_by_cid", return_value=True)
    @patch("worker.tasks.ipfsClient.get_file_by_cid", return_value={"bytes": b"encrypted"})
    @patch("worker.tasks.contract.get_expired_data")
    def test_send_notification_full_success(
        self, mock_expired, mock_get, mock_del, mock_decrypt, mock_diff, mock_email
    ):
        mock_expired.return_value = {"cids": [self.full_cid.encode("utf-8")], "count": 1}

        send_notification()

        self.capsule.refresh_from_db()
        self.assertEqual(self.capsule.status, "sent")
        mock_email.assert_called_once()
        log = ScheduledTaskLog.objects.latest("id")
        self.assertEqual(log.status, "completed")

    @patch("worker.tasks.ipfsClient.delete_file_by_cid", return_value=False)
    @patch("worker.tasks.ipfsClient.get_file_by_cid", return_value=None)
    @patch("worker.tasks.contract.get_expired_data")
    def test_send_notification_missing_ipfs_file_marks_failed(self, mock_expired, mock_get, mock_del):
        mock_expired.return_value = {"cids": [self.full_cid], "count": 1}

        send_notification()

        self.capsule.refresh_from_db()
        self.assertEqual(self.capsule.status, "failed")

    @patch("worker.tasks.send_email_with_attachment", return_value=False)
    @patch("worker.tasks.utility_client.detailed_time_difference", return_value="1 minute ago")
    @patch("worker.tasks.utility_client.decrypt_aes256_cbc", return_value=b"decrypted")
    @patch("worker.tasks.ipfsClient.delete_file_by_cid", return_value=True)
    @patch("worker.tasks.ipfsClient.get_file_by_cid", return_value={"bytes": b"encrypted"})
    @patch("worker.tasks.contract.get_expired_data")
    def test_send_notification_email_failure_marks_failed(
        self, mock_expired, mock_get, mock_del, mock_decrypt, mock_diff, mock_email
    ):
        mock_expired.return_value = {"cids": [self.full_cid], "count": 1}

        send_notification()

        self.capsule.refresh_from_db()
        self.assertEqual(self.capsule.status, "failed")

    @patch("worker.tasks.send_notification")
    def test_run_send_notification_wrapper_success(self, mock_send):
        result = run_send_notification.run()
        self.assertEqual(result, {"status": "ok"})
        mock_send.assert_called_once()

    def test_cleanup_old_logs_deletes_only_old_entries(self):
        old_log = ScheduledTaskLog.objects.create(
            task_name="send_notification",
            status="completed",
            started_at=timezone.now() - timedelta(days=10),
        )
        recent_log = ScheduledTaskLog.objects.create(
            task_name="send_notification",
            status="completed",
            started_at=timezone.now() - timedelta(days=1),
        )

        cleanup_old_logs(days_to_keep=7)

        self.assertFalse(ScheduledTaskLog.objects.filter(id=old_log.id).exists())
        self.assertTrue(ScheduledTaskLog.objects.filter(id=recent_log.id).exists())