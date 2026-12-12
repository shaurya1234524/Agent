import logging

from django.conf import settings
from django.db import transaction
from django.db.models import Avg, Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .diagnostics import diagnose
from .engine import run_task
from .memory import search_memories
from .models import AgentConfiguration, AgentEvaluation, AgentTask, Conversation, Message, TaskStep, Tool, ToolExecution, UserMemory
from .serializers import ConfigurationSerializer, ConversationSerializer, MemorySerializer, TaskSerializer, ToolSerializer

logger = logging.getLogger(__name__)


def _config(user):
    config, created = AgentConfiguration.objects.get_or_create(user=user)
    if created:
        config.enabled_tools = list(Tool.objects.filter(enabled=True).values_list("name", flat=True))
        config.model = settings.OPENROUTER_MODEL
        config.max_iterations = min(max(settings.AGENT_MAX_ITERATIONS, 1), 20)
        config.max_retries = min(max(settings.AGENT_MAX_RETRIES, 0), 3)
        config.save(update_fields=["enabled_tools", "model", "max_iterations", "max_retries"])
    return config


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def chat(request):
    goal = request.data.get("message")
    if not isinstance(goal, str) or not goal.strip():
        return Response({"error": "message is required."}, status=status.HTTP_400_BAD_REQUEST)
    if len(goal) > 5000:
        return Response({"error": "message must be at most 5,000 characters."}, status=status.HTTP_400_BAD_REQUEST)
    conversation_id = request.data.get("conversation_id")
    with transaction.atomic():
        if conversation_id:
            conversation = get_object_or_404(Conversation, id=conversation_id, user=request.user)
        else:
            conversation = Conversation.objects.create(user=request.user, title=goal.strip()[:120])
        Message.objects.create(conversation=conversation, role="user", content=goal.strip())
        task = AgentTask.objects.create(user=request.user, conversation=conversation, goal=goal.strip())
    try:
        result = run_task(task.id)
    except Exception:
        logger.exception("Unexpected chat execution failure")
        return Response({"error": "The task could not be started. Please inspect server logs.", "task_id": task.id}, status=500)
    return Response({"conversation_id": conversation.id, "task": TaskSerializer(result).data})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def task_list(request):
    tasks = AgentTask.objects.filter(user=request.user).prefetch_related("steps")[:50]
    return Response(TaskSerializer(tasks, many=True).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def task_detail(request, task_id):
    task = get_object_or_404(AgentTask.objects.prefetch_related("steps"), id=task_id, user=request.user)
    return Response(TaskSerializer(task).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def cancel_task(request, task_id):
    task = get_object_or_404(AgentTask, id=task_id, user=request.user)
    if task.status in {"queued", "running"}:
        task.cancel_requested = True
        if task.status == "queued":
            task.status = "cancelled"
            task.completed_at = timezone.now()
        task.save(update_fields=["cancel_requested", "status", "completed_at"])
    return Response({"id": task.id, "status": task.status, "cancel_requested": task.cancel_requested})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def conversation_list(request):
    recent = Message.objects.order_by("-created_at")[:30]
    rows = Conversation.objects.filter(user=request.user).prefetch_related(
        Prefetch("messages", queryset=recent, to_attr="recent_messages")
    )[:50]
    return Response(ConversationSerializer(rows, many=True).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def conversation_detail(request, conversation_id):
    row = get_object_or_404(
        Conversation.objects.prefetch_related(
            Prefetch("messages", queryset=Message.objects.order_by("-created_at")[:30], to_attr="recent_messages")
        ), id=conversation_id, user=request.user
    )
    return Response(ConversationSerializer(row).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def memory_list(request):
    queryset = UserMemory.objects.filter(user=request.user)
    query = request.query_params.get("q", "").strip()
    if query:
        queryset = queryset.filter(content__icontains=query)
    return Response(MemorySerializer(queryset[:100], many=True).data)


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def memory_detail(request, memory_id):
    memory = get_object_or_404(UserMemory, id=memory_id, user=request.user)
    memory.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def tool_list(request):
    return Response(ToolSerializer(Tool.objects.all().order_by("name"), many=True).data)


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def configuration(request):
    config = _config(request.user)
    if request.method == "GET":
        data = ConfigurationSerializer(config).data
        data["provider"] = settings.AGENT_PROVIDER
        data["api_key_configured"] = bool(settings.OPENROUTER_API_KEY)
        data["available_models"] = [settings.OPENROUTER_MODEL]
        data["available_tools"] = ToolSerializer(Tool.objects.filter(enabled=True), many=True).data
        return Response(data)
    serializer = ConfigurationSerializer(config, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    requested = serializer.validated_data.get("enabled_tools", config.enabled_tools)
    permitted = set(Tool.objects.filter(enabled=True).values_list("name", flat=True))
    if not isinstance(requested, list) or not set(requested).issubset(permitted):
        return Response({"enabled_tools": "Only currently registered, globally enabled tools can be selected."}, status=400)
    serializer.save()
    return Response(serializer.data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def dashboard(request):
    tasks = AgentTask.objects.filter(user=request.user)
    total = tasks.count()
    completed = tasks.filter(status="completed").count()
    values = {
        "total": total,
        "completed": completed,
        "failed": tasks.filter(status="failed").count(),
        "running": tasks.filter(status="running").count(),
        "success_rate": round(completed * 100 / total, 1) if total else 0,
        "recent": TaskSerializer(tasks[:8], many=True).data,
        "average_duration_ms": tasks.filter(status="completed").aggregate(value=Avg("duration_ms"))["value"] or 0,
    }
    return Response(values)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def diagnostics(request):
    failed = AgentTask.objects.filter(user=request.user, status="failed").prefetch_related("steps", "tool_executions")[:20]
    return Response([{"task_id": task.id, "goal": task.goal, "created_at": task.created_at,
                      "diagnostic": task.diagnostic or diagnose(task)} for task in failed])


EVALUATION_CASES = [
    {"name": "Direct question", "category": "simple", "goal": "Explain what a task execution trace is in one sentence."},
    {"name": "Arithmetic", "category": "calculation", "goal": "Calculate 144 / 12." , "expected_tool": "calculator"},
    {"name": "Memory recall", "category": "memory", "goal": "What do you remember about memory token agentos-test-7f3a?", "expected_tool": "memory_search"},
    {"name": "Web lookup", "category": "multi_tool", "goal": "Search the web for current information about Django REST Framework.", "expected_tool": "web_search"},
    {"name": "Multi-tool task", "category": "multi_tool", "goal": "Calculate 144 / 12 and search the web for current information about Django REST Framework.", "expected_tool": "calculator,web_search"},
    {"name": "Missing details", "category": "missing_information", "goal": "Do the thing we discussed."},
    {"name": "Tool failure handling", "category": "tool_failure", "goal": "Calculate 1 / 0.", "expected_tool": "calculator", "expected_status": "failed"},
]


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def evaluations(request):
    records = AgentEvaluation.objects.filter(task__user=request.user).order_by("-created_at")[:50]
    qs = AgentEvaluation.objects.filter(task__user=request.user)
    total = qs.count()
    passed = qs.filter(passed=True).count()
    task_ids = list(qs.exclude(task__isnull=True).values_list("task_id", flat=True))
    tool_stats = ToolExecution.objects.filter(task_id__in=task_ids).aggregate(total=Count("id"), success=Count("id", filter=Q(success=True)))
    task_stats = AgentTask.objects.filter(id__in=task_ids).aggregate(
        failures=Count("id", filter=Q(status="failed")), duration=Avg("duration_ms"),
    )
    evaluated = list(qs.filter(category="memory").values_list("metrics", flat=True))
    memory_scores = [item["memory_retrieval_accuracy"] for item in evaluated if "memory_retrieval_accuracy" in item]
    step_counts = [item.get("steps", 0) for item in qs.values_list("metrics", flat=True)]
    return Response({
        "items": [{"id": row.id, "name": row.name, "category": row.category, "passed": row.passed, "metrics": row.metrics, "created_at": row.created_at} for row in records],
        "summary": {"total": total, "passed": passed, "completion_rate": round(passed * 100 / total, 1) if total else 0,
                    "tool_success_rate": round(tool_stats["success"] * 100 / tool_stats["total"], 1) if tool_stats["total"] else 0,
                    "memory_retrieval_accuracy": round(sum(memory_scores) * 100 / len(memory_scores), 1) if memory_scores else 0,
                    "average_steps": round(sum(step_counts) / len(step_counts), 1) if step_counts else 0,
                    "average_duration_ms": round(task_stats["duration"] or 0),
                    "failure_rate": round(task_stats["failures"] * 100 / total, 1) if total else 0},
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def run_evaluations(request):
    config = _config(request.user)
    results = []
    evaluation_memory = UserMemory.objects.create(
        user=request.user, kind="fact", content="Evaluation fixture token agentos-test-7f3a is stored correctly."
    )
    try:
        memory_search_ok = any(
            item["kind"] == evaluation_memory.kind and item["content"] == evaluation_memory.content
            for item in search_memories(request.user, "memory token agentos-test-7f3a", limit=5)
        )
    finally:
        evaluation_memory.delete()
    for case in EVALUATION_CASES:
        conversation = Conversation.objects.create(user=request.user, title=f"Evaluation: {case['name']}"[:120])
        Message.objects.create(conversation=conversation, role="user", content=case["goal"])
        task = AgentTask.objects.create(user=request.user, conversation=conversation, goal=case["goal"])
        try:
            task = run_task(task.id)
        except Exception as exc:
            logger.exception("Evaluation case failed: %s", case["name"])
            task.status, task.final_output = "failed", f"Evaluation runner failed: {exc}"
            task.save(update_fields=["status", "final_output"])
        used = list(task.steps.exclude(tool_name="").values_list("tool_name", flat=True))
        expected_status = case.get("expected_status", "completed")
        expected_tools = [name.strip() for name in case.get("expected_tool", "").split(",") if name.strip()]
        passed = task.status == expected_status and all(name in used for name in expected_tools)
        row = AgentEvaluation.objects.create(
            name=case["name"], category=case["category"], goal=case["goal"],
            expected_tool=case.get("expected_tool", ""), task=task, passed=passed,
            metrics={"status": task.status, "steps": task.steps.count(), "duration_ms": task.duration_ms,
                     "tool_calls": len(used), "expected_tools_used": all(name in used for name in expected_tools),
                     **({"memory_retrieval_accuracy": 1.0 if memory_search_ok else 0.0} if case["category"] == "memory" else {})},
        )
        results.append({"id": row.id, "name": row.name, "passed": row.passed, "metrics": row.metrics})
    return Response({"results": results}, status=201)
