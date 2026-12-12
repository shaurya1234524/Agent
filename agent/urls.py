from django.urls import path
from . import api

urlpatterns = [
    path("chat/", api.chat, name="api-chat"),
    path("tasks/", api.task_list, name="api-tasks"),
    path("tasks/<int:task_id>/", api.task_detail, name="api-task-detail"),
    path("tasks/<int:task_id>/cancel/", api.cancel_task, name="api-cancel-task"),
    path("conversations/", api.conversation_list, name="api-conversations"),
    path("conversations/<int:conversation_id>/", api.conversation_detail, name="api-conversation-detail"),
    path("memories/", api.memory_list, name="api-memories"),
    path("memories/<int:memory_id>/", api.memory_detail, name="api-memory-detail"),
    path("tools/", api.tool_list, name="api-tools"),
    path("configuration/", api.configuration, name="api-configuration"),
    path("dashboard/", api.dashboard, name="api-dashboard"),
    path("evaluations/", api.evaluations, name="api-evaluations"),
    path("evaluations/run/", api.run_evaluations, name="api-run-evaluations"),
    path("diagnostics/", api.diagnostics, name="api-diagnostics"),
]
