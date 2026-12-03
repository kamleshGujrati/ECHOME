from datetime import timedelta
from django.test import TestCase, Client, RequestFactory
from django.urls import reverse
from django.utils import timezone
from django.http import HttpResponse

from accounts.models import User, UserSession, faildedLoginAttempt
from accounts.auth_backend import EmailOrUsernameBackend
from accounts.forms import RegisterForm, LoginForm
from accounts.session import (
    make_cookie_token,
    parse_cookie_token,
    create_session_for_user,
    validate_cookie_token,
    revoke_session_by_cookie,
)
from accounts.middleware import CustomAuthMiddleware
from accounts.decorators import custom_login_required
from accounts.signals import user_logged_in, user_logged_out


class AuthBackendTests(TestCase):
    def setUp(self):
        self.backend = EmailOrUsernameBackend()
        self.user = User.objects.create(
            username="devuser",
            email="dev@example.com",
            full_name="Dev User",
        )
        self.user.set_password("mypassword")
        self.user.save()

    def test_authenticate_with_email_and_username(self):
        self.assertEqual(
            self.backend.authenticate(None, username="dev@example.com", password="mypassword"),
            self.user,
        )
        self.assertEqual(
            self.backend.authenticate(None, username="devuser", password="mypassword"),
            self.user,
        )

    def test_authenticate_fails_with_wrong_password_or_unknown_user(self):
        self.assertIsNone(
            self.backend.authenticate(None, username="devuser", password="wrong")
        )
        self.assertIsNone(
            self.backend.authenticate(None, username="nobody", password="mypassword")
        )

    def test_get_user(self):
        self.assertEqual(self.backend.get_user(self.user.id), self.user)
        self.assertIsNone(self.backend.get_user(99999))


class AuthFormsTests(TestCase):
    def setUp(self):
        User.objects.create(
            username="existing",
            email="existing@example.com",
            full_name="Existing User",
            password_hash="hashed",
        )

    def test_register_form_valid(self):
        form = RegisterForm(data={
            "full_name": "New User",
            "username": "newuser",
            "email": "new@example.com",
            "password": "password123",
            "confirm": "password123",
        })
        self.assertTrue(form.is_valid())

    def test_register_form_rejects_duplicate_and_mismatch(self):
        dup_username = RegisterForm(data={
            "full_name": "Test",
            "username": "existing",
            "email": "unique@example.com",
            "password": "password123",
            "confirm": "password123",
        })
        self.assertFalse(dup_username.is_valid())
        self.assertIn("username", dup_username.errors)

        dup_email = RegisterForm(data={
            "full_name": "Test",
            "username": "uniqueuser",
            "email": "existing@example.com",
            "password": "password123",
            "confirm": "password123",
        })
        self.assertFalse(dup_email.is_valid())
        self.assertIn("email", dup_email.errors)

        mismatch = RegisterForm(data={
            "full_name": "Test",
            "username": "uniqueuser",
            "email": "unique@example.com",
            "password": "password123",
            "confirm": "different123",
        })
        self.assertFalse(mismatch.is_valid())

    def test_login_form_validation(self):
        self.assertTrue(LoginForm(data={"identifier": "user", "password": "pw"}).is_valid())
        self.assertFalse(LoginForm(data={"identifier": "", "password": ""}).is_valid())


class SessionCookieTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = User.objects.create(
            username="sessionuser",
            email="session@example.com",
            full_name="Session User",
            password_hash="hashed",
        )

    def test_make_and_parse_cookie_token(self):
        token = make_cookie_token("mykey", 1999999999)
        parsed = parse_cookie_token(token)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[0], "mykey")
        self.assertEqual(parsed[1], 1999999999)
        self.assertIsNone(parse_cookie_token("invalid-format"))

    def test_create_validate_and_revoke_session(self):
        request = self.factory.get("/", HTTP_USER_AGENT="PyTestBrowser", REMOTE_ADDR="127.0.0.1")
        token, session = create_session_for_user(request, self.user)

        # Valid token returns active session
        validated = validate_cookie_token(token, request)
        self.assertIsNotNone(validated)
        self.assertEqual(validated.id, session.id)

        # Tampered token fails
        self.assertIsNone(validate_cookie_token(token + "tampered"))

        # Revoked session fails validation
        self.assertTrue(revoke_session_by_cookie(token))
        self.assertIsNone(validate_cookie_token(token))
        session.refresh_from_db()
        self.assertEqual(session.status, "revoked")

    def test_expired_cookie_and_db_expiry(self):
        request = self.factory.get("/")
        token, session = create_session_for_user(request, self.user, ttl_seconds=60)

        # Expired cookie timestamp
        expired_token = make_cookie_token(session.session_key, 1000)
        self.assertIsNone(validate_cookie_token(expired_token))

        # Valid cookie timestamp, but expired in DB
        session.expires = timezone.now() - timedelta(seconds=10)
        session.save()
        self.assertIsNone(validate_cookie_token(token))
        session.refresh_from_db()
        self.assertEqual(session.status, "expired")


class MiddlewareAndDecoratorTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = User.objects.create(
            username="miduser",
            email="mid@example.com",
            full_name="Middleware User",
            password_hash="hashed",
        )

    def test_custom_auth_middleware_sets_user(self):
        req = self.factory.get("/")
        token, session = create_session_for_user(req, self.user)

        req_with_cookie = self.factory.get("/")
        req_with_cookie.COOKIES["XSESSIONID"] = token

        middleware = CustomAuthMiddleware(lambda r: HttpResponse("ok"))
        middleware.process_request(req_with_cookie)

        self.assertEqual(req_with_cookie.custom_user, self.user)
        self.assertEqual(req_with_cookie.custom_session.id, session.id)

    def test_custom_login_required_decorator(self):
        @custom_login_required
        def protected_view(request):
            return HttpResponse("allowed")

        # Without custom_user -> redirect to login
        anon_req = self.factory.get("/secret/")
        anon_req.custom_user = None
        resp = protected_view(anon_req)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.url, "/accounts/login/?next=/secret/")

        # With custom_user -> allowed
        auth_req = self.factory.get("/secret/")
        auth_req.custom_user = self.user
        resp = protected_view(auth_req)
        self.assertEqual(resp.status_code, 200)


class AuthViewsTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create(
            username="john",
            email="john@example.com",
            full_name="John Doe",
        )
        self.user.set_password("password123")
        self.user.save()

    def test_signup_get_and_post_success(self):
        get_resp = self.client.get(reverse("accounts:signup"))
        self.assertEqual(get_resp.status_code, 200)

        post_resp = self.client.post(reverse("accounts:signup"), {
            "full_name": "Jane Doe",
            "username": "janedoe",
            "email": "jane@example.com",
            "password": "password123",
            "confirm": "password123",
        })
        self.assertRedirects(post_resp, reverse("homepage"))
        self.assertIn("XSESSIONID", post_resp.cookies)
        self.assertTrue(User.objects.filter(username="janedoe").exists())

    def test_login_with_email_and_username_and_logout(self):
        login_events = []
        logout_events = []

        def on_in(sender, **kwargs):
            login_events.append(kwargs["user"])

        def on_out(sender, **kwargs):
            logout_events.append(kwargs["user"])

        user_logged_in.connect(on_in)
        user_logged_out.connect(on_out)

        try:
            resp = self.client.post(reverse("accounts:login"), {
                "identifier": "john@example.com",
                "password": "password123",
            })
            self.assertRedirects(resp, reverse("homepage"))
            self.assertIn("XSESSIONID", resp.cookies)
            self.assertEqual(len(login_events), 1)

            logout_resp = self.client.get(reverse("accounts:logout"))
            self.assertRedirects(logout_resp, reverse("homepage"))
            self.assertEqual(len(logout_events), 1)
        finally:
            user_logged_in.disconnect(on_in)
            user_logged_out.disconnect(on_out)

    def test_login_invalid_credentials_logs_failed_attempt(self):
        resp = self.client.post(reverse("accounts:login"), {
            "identifier": "john",
            "password": "wrongpassword",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Invalid credentials")
        self.user.refresh_from_db()
        self.assertEqual(self.user.faildedLoginAttempts, 1)
        self.assertEqual(faildedLoginAttempt.objects.filter(user=self.user).count(), 1)

    def test_login_nonexistent_user(self):
        resp = self.client.post(reverse("accounts:login"), {
            "identifier": "ghost@example.com",
            "password": "password123",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Invalid credentials")

    def test_login_frozen_account_blocked(self):
        self.user.freeze_account(300)
        resp = self.client.post(reverse("accounts:login"), {
            "identifier": "john@example.com",
            "password": "password123",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "temporarily frozen")