from django.conf import settings
from django.db.models.signals import post_migrate
from django.dispatch import receiver


@receiver(post_migrate)
def register_default_tools(sender, **kwargs):
    if sender.name != "agent":
        return
    from .models import Tool
    definitions = [
        ("calculator", "Evaluate safe arithmetic: add, subtract, multiply, divide.", "compute"),
        ("web_search", "Search the web and return concise source-linked results.", "external_read"),
        ("memory_search", "Search the authenticated user's stored memories and past tasks.", "memory_read"),
        ("file_reader", "Read text files located under the configured approved workspace.", "workspace_read"),
        ("database", "Read or save approved user memory records.", "database_access"),
        ("task_manager", "Create and update the user's tracked tasks.", "task_write"),
    ]
    for name, description, permission in definitions:
        Tool.objects.update_or_create(name=name, defaults={"description": description, "permission": permission})
