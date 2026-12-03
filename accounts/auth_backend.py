from django.db.models import Q
from .models import User


class EmailOrUsernameBackend:
    def authenticate(self, request, username=None, password=None, **kwargs):
        if not username or not password:
            return None

        user = User.objects.filter(
            Q(email__iexact=username) | Q(username__iexact=username)
        ).first()

        if user and user.is_active and user.check_password(password):
            return user
        return None

    def get_user(self, user_id):
        try:
            return User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return None