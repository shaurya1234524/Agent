from django.urls import path
from . import web

urlpatterns = [
    path("", web.dashboard, name="dashboard"),
    path("chat/", web.chat_page, name="chat"),
    path("workspace/", web.workspace_page, name="workspace"),
    path("memory/", web.memory_page, name="memory"),
    path("traces/", web.traces_page, name="traces"),
    path("diagnostics/", web.diagnostics_page, name="diagnostics"),
    path("settings/", web.settings_page, name="settings"),
    path("evaluations/", web.evaluations_page, name="evaluations"),
]
