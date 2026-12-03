from unittest.mock import patch
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client
from django.urls import reverse

from accounts.models import User
from ECHOME.models import TimeCapsule, File
from ECHOME.forms import TimeCapsuleForm


class TimeCapsuleFormTests(TestCase):
    def _valid_post_data(self):
        return {
            "file_ext": ".TXT",
            "file_mime": "TEXT/PLAIN",
            "unlock_time": 120,
            "email": "receiver@example.com",
            "decryption_password": "my-secret-password",
        }

    def test_valid_form_normalizes_ext_and_mime(self):
        upload = SimpleUploadedFile("secret.enc", b"encrypted-content")
        form = TimeCapsuleForm(data=self._valid_post_data(), files={"encrypted_file": upload})
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["file_ext"], "txt")
        self.assertEqual(form.cleaned_data["file_mime"], "text/plain")

    def test_empty_file_is_rejected(self):
        empty_file = SimpleUploadedFile("empty.enc", b"")
        form = TimeCapsuleForm(data=self._valid_post_data(), files={"encrypted_file": empty_file})
        self.assertFalse(form.is_valid())
        self.assertIn("encrypted_file", form.errors)

    def test_invalid_mime_ext_and_unlock_time(self):
        upload = SimpleUploadedFile("secret.enc", b"abc")
        data = self._valid_post_data()
        data["file_ext"] = "..."
        data["file_mime"] = "invalidmime"
        data["unlock_time"] = 0
        form = TimeCapsuleForm(data=data, files={"encrypted_file": upload})
        self.assertFalse(form.is_valid())
        self.assertIn("file_ext", form.errors)
        self.assertIn("file_mime", form.errors)
        self.assertIn("unlock_time", form.errors)


class EchomeViewsTests(TestCase):
    def setUp(self):
        self.client = Client()

        self.regular_user = User.objects.create(
            username="regular",
            email="regular@example.com",
            full_name="Regular User",
            user_type="regular",
        )
        self.regular_user.set_password("pass1234")
        self.regular_user.save()

        self.dev_user = User.objects.create(
            username="developer",
            email="dev@example.com",
            full_name="Dev User",
            user_type="dev",
        )
        self.dev_user.set_password("pass1234")
        self.dev_user.save()

    def _login(self, identifier, password="pass1234"):
        self.client.post(reverse("accounts:login"), {
            "identifier": identifier,
            "password": password,
        })

    def test_homepage_accessible_without_login(self):
        resp = self.client.get(reverse("homepage"))
        self.assertEqual(resp.status_code, 200)

    def test_formpage_requires_login(self):
        anon_resp = self.client.get(reverse("formpage"))
        self.assertEqual(anon_resp.status_code, 302)
        self.assertIn("/accounts/login/", anon_resp.url)

        self._login("regular")
        auth_resp = self.client.get(reverse("formpage"))
        self.assertEqual(auth_resp.status_code, 200)

    @patch("ECHOME.views.do_uploads.delay")
    def test_process_secure_upload_success(self, mock_delay):
        self._login("regular")
        upload = SimpleUploadedFile("capsule.enc", b"fake-encrypted-bytes")

        resp = self.client.post(reverse("process_secure_upload"), {
            "encrypted_file": upload,
            "file_ext": ".txt",
            "file_mime": "text/plain",
            "unlock_time": 300,
            "email": "dest@example.com",
            "decryption_password": "secret",
        })

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), "stored successfully")
        self.assertEqual(File.objects.count(), 1)
        self.assertEqual(TimeCapsule.objects.count(), 1)
        mock_delay.assert_called_once()

    def test_process_secure_upload_get_not_allowed_and_invalid_post(self):
        self._login("regular")

        get_resp = self.client.get(reverse("process_secure_upload"))
        self.assertEqual(get_resp.status_code, 405)

        bad_post = self.client.post(reverse("process_secure_upload"), {})
        self.assertEqual(bad_post.status_code, 400)
        self.assertIn("error", bad_post.json())

    def test_dashboard_shows_user_capsules(self):
        TimeCapsule.create_capsule(
            self.regular_user, "dest@example.com", "cid123", "pw", 60, "txt", "text/plain"
        )
        self._login("regular")

        resp = self.client.get(reverse("dashboard"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["messages"]), 1)
        self.assertEqual(resp.context["user_type"], "regular")
        self.assertTrue(hasattr(resp.context["messages"][0], "approx_time"))

    def test_delete_time_capsule_permissions(self):
        capsule = TimeCapsule.create_capsule(
            self.dev_user, "dev@example.com", "cid999", "pw", 60, "txt", "text/plain"
        )

        # Regular user gets 403 Forbidden
        self._login("regular")
        forbidden_resp = self.client.get(reverse("delete_time_capsule", args=[capsule.id]))
        self.assertEqual(forbidden_resp.status_code, 403)

        # Dev user who owns the email marks capsule deleted
        self._login("developer")
        ok_resp = self.client.get(reverse("delete_time_capsule", args=[capsule.id]))
        self.assertRedirects(ok_resp, reverse("dashboard"))
        capsule.refresh_from_db()
        self.assertEqual(capsule.status, "deleted")

        # Dev user trying to delete someone else's email capsule gets 404
        other_capsule = TimeCapsule.create_capsule(
            self.dev_user, "other@example.com", "cid888", "pw", 60, "txt", "text/plain"
        )
        not_found_resp = self.client.get(reverse("delete_time_capsule", args=[other_capsule.id]))
        self.assertEqual(not_found_resp.status_code, 404)

    def test_total_capsules_api_get_and_post(self):
        c1 = TimeCapsule.create_capsule(
            self.regular_user, "a@example.com", "c1", "p", 60, "txt", "text/plain"
        )
        c2 = TimeCapsule.create_capsule(
            self.regular_user, "b@example.com", "c2", "p", 60, "txt", "text/plain"
        )
        c2.status = "sent"
        c2.save()

        resp = self.client.get(reverse("time_capsule_detail"))
        self.assertEqual(resp.status_code, 200)
        stats = resp.json()["total_capsules"]
        self.assertEqual(stats["total_users"], 2)
        self.assertEqual(stats["pending"], 1)
        self.assertEqual(stats["sent"], 1)
        self.assertEqual(stats["deleted"], 0)

        post_resp = self.client.post(reverse("time_capsule_detail"))
        self.assertEqual(post_resp.status_code, 405)