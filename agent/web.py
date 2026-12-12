from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required
def dashboard(request):
    return render(request, "dashboard.html", {"page": "dashboard"})


@login_required
def chat_page(request):
    return render(request, "chat.html", {"page": "chat"})


@login_required
def workspace_page(request):
    return render(request, "workspace.html", {"page": "workspace"})


@login_required
def memory_page(request):
    return render(request, "memory.html", {"page": "memory"})


@login_required
def traces_page(request):
    return render(request, "traces.html", {"page": "traces"})


@login_required
def diagnostics_page(request):
    return render(request, "diagnostics.html", {"page": "diagnostics"})


@login_required
def settings_page(request):
    return render(request, "settings.html", {"page": "settings"})


@login_required
def evaluations_page(request):
    return render(request, "evaluations.html", {"page": "evaluations"})
