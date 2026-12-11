from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from .constants import ROLE_ADMIN, ROLE_MANAGER
from .decorators import role_required
from .forms import UserRegistrationForm
from .models import Profile


def register(request):
    """Регистрация нового пользователя."""
    if request.user.is_authenticated:
        return redirect('users:dashboard')

    if request.method == 'POST':
        form = UserRegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, 'Регистрация прошла успешно!')
            return redirect('users:dashboard')
    else:
        form = UserRegistrationForm()

    return render(request, 'users/register.html', {'form': form})


@login_required
def dashboard(request):
    """Главная страница личного кабинета."""
    return render(request, 'users/dashboard.html')

@login_required
def profile_edit(request):
    """Редактирование профиля."""
    user = request.user
    profile, _ = Profile.objects.get_or_create(user=user)

    if request.method == 'POST':
        user.first_name = request.POST.get('first_name', user.first_name)
        user.last_name = request.POST.get('last_name', user.last_name)
        user.email = request.POST.get('email', user.email)
        user.save()

        profile.phone = request.POST.get('phone', profile.phone)
        profile.save()

        messages.success(request, 'Профиль успешно обновлён!')
        return redirect('users:dashboard')

    return render(request, 'users/profile_edit.html', {
        'user': user,
        'profile': profile
    })


@role_required(ROLE_MANAGER, ROLE_ADMIN)
def manager_dashboard(request):
    return render(request, 'users/shop_management.html')
