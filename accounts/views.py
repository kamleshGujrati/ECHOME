import logging
from django.shortcuts import render, redirect
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from .models import User
from .forms import RegisterForm, LoginForm

logger = logging.getLogger(__name__)
BACKEND = "accounts.auth_backend.EmailOrUsernameBackend"


def signup(request):
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            user = User.objects.create_user(
                username=cd["username"],
                email=cd["email"],
                full_name=cd["full_name"],
                password=cd["password"],
            )
            login(request, user, backend=BACKEND)
            logger.info(f"New user {user.email} signed up and logged in.")
            return redirect("homepage")
    else:
        form = RegisterForm()
    return render(request, "accounts/signup.html", {"form": form})


def login_view(request):
    if request.method == "POST":
        form = LoginForm(request.POST)
        if form.is_valid():
            identifier = form.cleaned_data["identifier"]
            password = form.cleaned_data["password"]

            user = (
                User.objects.filter(email__iexact=identifier).first()
                or User.objects.filter(username__iexact=identifier).first()
            )
            if not user:
                form.add_error(None, "Invalid credentials")
                return render(request, "accounts/login.html", {"form": form})

            if user.is_frozen():
                form.add_error(
                    None,
                    "Account is temporarily frozen due to multiple failed login attempts. Please try again later.",
                )
                return render(request, "accounts/login.html", {"form": form})

            if not user.check_password(password):
                user.increment_attempts()
                faildedLoginAttempt.objects.create(
                    user=user,
                    user_agent=request.META.get("HTTP_USER_AGENT", ""),
                    ip_address=request.META.get("REMOTE_ADDR", ""),
                )
                form.add_error(None, "Invalid credentials")
                return render(request, "accounts/login.html", {"form": form})

            user.reset_attempts()
            login(request, user, backend=BACKEND)
            logger.info(f"User {user.email} logged in successfully.")
            return redirect(request.GET.get("next") or "homepage")
    else:
        form = LoginForm()
    return render(request, "accounts/login.html", {"form": form})


@login_required
def logout_view(request):
    logout(request)
    return redirect("homepage")