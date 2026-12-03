from datetime import timedelta
from django.test import TestCase
from django.utils import timezone

from accounts.models import User, UserSession, faildedLoginAttempt
from ECHOME.models import TimeCapsule, File, Status
from worker.models import ScheduledTaskLog


class UserModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            username="alice",
            email="alice@example.com",
            full_name="Alice Smith",
        )
        self.user.set_password("secret123")
        self.user.save()

    def test_set_and_check_password(self):
        """Password should be hashed and verified correctly."""
        self.assertNotEqual(self.user.password_hash, "secret123")
        self.assertTrue(self.user.check_password("secret123"))
        self.assertFalse(self.user.check_password("wrongpass"))

    def test_unusable_password_helpers(self):
        """set_unusable_password clears hash and has_usable_password returns False."""
        self.user.set_unusable_password()
        self.assertIsNone(self.user.password_hash)
        self.assertFalse(self.user.has_usable_password())

    def test_user_auth_properties(self):
        """Custom User exposes is_authenticated=True and is_anonymous=False."""
        self.assertTrue(self.user.is_authenticated)
        self.assertFalse(self.user.is_anonymous)
        self.assertEqual(self.user.user_type, "regular")
        self.assertTrue(self.user.is_active)

    def test_freeze_and_is_frozen(self):
        """Freezing an account makes is_frozen() return True until the timer expires."""
        self.user.freeze_account(60)
        self.assertTrue(self.user.is_frozen())

        # Move freezed_till into the past
        self.user.freezed_till = timezone.now() - timedelta(seconds=10)
        self.user.save()
        self.assertFalse(self.user.is_frozen())

    def test_increment_and_reset_login_attempts(self):
        """increment_attempts counts failures and reset_attempts sets it back to 0."""
        self.user.increment_attempts()
        self.user.increment_attempts()
        self.user.refresh_from_db()
        self.assertEqual(self.user.faildedLoginAttempts, 2)

        # 3rd failed attempt triggers freeze_account
        before_freeze = timezone.now()
        self.user.increment_attempts()
        self.user.refresh_from_db()
        self.assertEqual(self.user.faildedLoginAttempts, 3)
        self.assertGreaterEqual(self.user.freezed_till, before_freeze)

        self.user.reset_attempts()
        self.user.refresh_from_db()
        self.assertEqual(self.user.faildedLoginAttempts, 0)


class UserSessionAndFailedAttemptTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            username="bob",
            email="bob@example.com",
            full_name="Bob Jones",
            password_hash="hashed",
        )

    def test_user_session_creation_and_str(self):
        session = UserSession.objects.create(
            user=self.user,
            session_key="abc123",
            device="Chrome",
            ip="127.0.0.1",
        )
        self.assertEqual(session.status, "active")
        self.assertIn("abc123", str(session))
        self.assertIn("active", str(session))

    def test_failed_login_attempt_str_with_and_without_user(self):
        known = faildedLoginAttempt.objects.create(
            user=self.user,
            ip_address="127.0.0.1",
            user_agent="TestBrowser",
        )
        unknown = faildedLoginAttempt.objects.create(
            user=None,
            ip_address="127.0.0.1",
        )
        self.assertIn("bob", str(known))
        self.assertIn("Unknown", str(unknown))


class TimeCapsuleModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            username="carol",
            email="carol@example.com",
            full_name="Carol White",
            password_hash="hashed",
        )

    def test_create_and_get_capsule_by_id(self):
        capsule = TimeCapsule.create_capsule(
            user=self.user,
            email="friend@example.com",
            cid="Qm1234567890",
            decryption_pass="pass123",
            unlock_time=3600,
            file_ext="txt",
            file_mime="text/plain",
        )
        self.assertEqual(capsule.status, Status.PENDING)

        fetched = TimeCapsule.get_capsule_by_id(capsule.id)
        self.assertEqual(fetched.id, capsule.id)
        self.assertIsNone(TimeCapsule.get_capsule_by_id(99999))

    def test_total_capsules_by_user(self):
        TimeCapsule.create_capsule(
            self.user, "a@example.com", "cid1", "p1", 60, "txt", "text/plain"
        )
        c2 = TimeCapsule.create_capsule(
            self.user, "b@example.com", "cid2", "p2", 120, "png", "image/png"
        )
        c2.status = Status.SENT
        c2.save()

        all_capsules = list(TimeCapsule.total_capsules_by_user(self.user))
        sent_capsules = list(TimeCapsule.total_capsules_by_user(self.user, status="sent"))

        self.assertEqual(len(all_capsules), 2)
        self.assertEqual(len(sent_capsules), 1)
        self.assertEqual(sent_capsules[0]["email"], "b@example.com")


class FileModelTests(TestCase):
    def test_save_and_get_and_delete_file(self):
        """saveFile stores bytes and get_and_delete returns bytes then deletes row."""
        raw_bytes = b"encrypted-capsule-bytes"
        file_id = File.saveFile(raw_bytes)

        self.assertTrue(File.objects.filter(id=file_id).exists())

        retrieved = File.get_and_delete(file_id)
        self.assertEqual(bytes(retrieved), raw_bytes)
        self.assertFalse(File.objects.filter(id=file_id).exists())

    def test_get_and_delete_missing_file_raises_attribute_error(self):
        """Current implementation calls .first(), so missing ID raises AttributeError."""
        with self.assertRaises(AttributeError):
            File.get_and_delete(99999)


class ScheduledTaskLogModelTests(TestCase):
    def test_scheduled_task_log_str(self):
        log = ScheduledTaskLog.objects.create(
            task_name="send_notification",
            status="completed",
            details="All good",
        )
        self.assertEqual(str(log), "send_notification - completed")