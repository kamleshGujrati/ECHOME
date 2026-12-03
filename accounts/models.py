from django.db import models
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.utils import timezone


class CustomUserManager(BaseUserManager):
    def create_user(self, email, username, full_name="", password=None, **extra_fields):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email)
        user = self.model(email=email, username=username, full_name=full_name, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user


class User(AbstractBaseUser):
    username = models.CharField(max_length=50, unique=True)
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    faildedLoginAttempts = models.IntegerField(default=0)
    freezed_till = models.DateTimeField(default=timezone.now)
    user_type = models.CharField(max_length=20, default="regular")

    objects = CustomUserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["username", "full_name"]

    class Meta:
        db_table = "Users"

    def increment_attempts(self):
        self.faildedLoginAttempts += 1
        self.save(update_fields=["faildedLoginAttempts"])
        if self.faildedLoginAttempts >= 3:
            backoff = min(10 * (2 ** (self.faildedLoginAttempts - 3)), 3600)
            self.freeze_account(backoff)

    def freeze_account(self, seconds):
        self.freezed_till = timezone.now() + timezone.timedelta(seconds=seconds)
        self.save(update_fields=["freezed_till"])

    def reset_attempts(self):
        self.faildedLoginAttempts = 0
        self.save(update_fields=["faildedLoginAttempts"])

    def is_frozen(self):
        return timezone.now() < self.freezed_till