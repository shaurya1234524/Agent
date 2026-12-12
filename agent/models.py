from django.conf import settings
from django.db import models


class AgentConfiguration(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="agent_configuration")
    model = models.CharField(max_length=160, default="openai/gpt-4o-mini")
    max_iterations = models.PositiveSmallIntegerField(default=8)
    max_retries = models.PositiveSmallIntegerField(default=1)
    enabled_tools = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Agent configuration for {self.user}"


class Conversation(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversations")
    title = models.CharField(max_length=240)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ["-updated_at"]


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=16, choices=[("user", "User"), ("assistant", "Assistant")])
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at"]


class UserMemory(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memories")
    kind = models.CharField(max_length=24, choices=[
        ("fact", "Fact"), ("preference", "Preference"), ("episode", "Episode"),
    ], default="fact", db_index=True)
    content = models.TextField()
    source_task = models.ForeignKey("AgentTask", null=True, blank=True, on_delete=models.SET_NULL, related_name="memories")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "kind", "-created_at"])]


class AgentTask(models.Model):
    STATUS_CHOICES = [(s, s.title()) for s in ("queued", "running", "completed", "failed", "cancelled")]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="agent_tasks")
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="tasks")
    goal = models.TextField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="queued", db_index=True)
    plan = models.JSONField(default=list, blank=True)
    final_output = models.TextField(blank=True)
    diagnostic = models.JSONField(default=dict, blank=True)
    cancel_requested = models.BooleanField(default=False)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    duration_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "status", "-created_at"])]


class TaskStep(models.Model):
    task = models.ForeignKey(AgentTask, on_delete=models.CASCADE, related_name="steps")
    sequence = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=24)
    summary = models.TextField(blank=True)
    tool_name = models.CharField(max_length=80, blank=True)
    arguments = models.JSONField(default=dict, blank=True)
    result = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)
    retry_attempt = models.PositiveSmallIntegerField(default=0)
    duration_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["sequence"]
        constraints = [models.UniqueConstraint(fields=["task", "sequence"], name="unique_task_step_sequence")]


class Tool(models.Model):
    name = models.CharField(max_length=80, unique=True)
    description = models.TextField()
    enabled = models.BooleanField(default=True)
    requires_confirmation = models.BooleanField(default=False)
    permission = models.CharField(max_length=80, default="read")

    def __str__(self):
        return self.name


class ToolExecution(models.Model):
    task = models.ForeignKey(AgentTask, on_delete=models.CASCADE, related_name="tool_executions")
    tool = models.ForeignKey(Tool, on_delete=models.PROTECT, related_name="executions")
    step = models.OneToOneField(TaskStep, on_delete=models.CASCADE, related_name="execution")
    success = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)


class AgentEvaluation(models.Model):
    name = models.CharField(max_length=160)
    category = models.CharField(max_length=40)
    goal = models.TextField()
    expected_tool = models.CharField(max_length=80, blank=True)
    task = models.ForeignKey(AgentTask, null=True, blank=True, on_delete=models.CASCADE, related_name="evaluations")
    passed = models.BooleanField(default=False)
    metrics = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
