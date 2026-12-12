import json
import logging
import time

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .diagnostics import diagnose
from .llm import decide
from .memory import recent_messages, retrieve_relevant, save_episode
from .models import AgentConfiguration, AgentTask, Message, TaskStep, Tool, ToolExecution
from .tools import ToolError, available_tools, execute_tool

logger = logging.getLogger(__name__)


def _step(task, sequence, kind, summary="", **kwargs):
    return TaskStep.objects.create(task=task, sequence=sequence, kind=kind, summary=summary, **kwargs)


def run_task(task_id):
    task = AgentTask.objects.select_related("user", "conversation").get(pk=task_id)
    started = time.monotonic()
    task.status = "running"
    task.started_at = timezone.now()
    task.save(update_fields=["status", "started_at"])
    config, created = AgentConfiguration.objects.get_or_create(user=task.user)
    if created:
        config.enabled_tools = list(Tool.objects.filter(enabled=True).values_list("name", flat=True))
        config.model = settings.OPENROUTER_MODEL
        config.max_iterations = min(max(settings.AGENT_MAX_ITERATIONS, 1), 20)
        config.max_retries = min(max(settings.AGENT_MAX_RETRIES, 0), 3)
        config.save(update_fields=["enabled_tools", "model", "max_iterations", "max_retries"])
    enabled_names = config.enabled_tools
    limit = min(config.max_iterations or settings.AGENT_MAX_ITERATIONS, 20)
    retries = min(config.max_retries, 3)
    memory = retrieve_relevant(task.user, task.goal, exclude_conversation_id=task.conversation_id)
    sequence = 1
    _step(task, sequence, "memory", f"Retrieved {len(memory)} relevant memory items.", result={"items": memory})
    sequence += 1
    observations = []
    seen = set()
    status, final = "failed", ""
    try:
        for iteration in range(limit):
            task.refresh_from_db(fields=["cancel_requested"])
            if task.cancel_requested:
                status, final = "cancelled", "Task cancelled by the user."
                _step(task, sequence, "status", final)
                sequence += 1
                break
            if time.monotonic() - started > settings.AGENT_TASK_TIMEOUT_SECONDS:
                raise TimeoutError("Task exceeded its configured time limit.")
            tool_descriptions = available_tools(task.user, enabled_names)
            decision = decide(task.goal, tool_descriptions, observations, memory, recent_messages(task.conversation), config.model)
            previous_plan = task.plan
            task.plan = decision.get("plan", [])[:12]
            task.save(update_fields=["plan"])
            if iteration == 0:
                _step(task, sequence, "plan", decision.get("summary", "Plan created."), result={"plan": task.plan})
                sequence += 1
            elif task.plan != previous_plan:
                _step(task, sequence, "replan", "The execution plan changed based on the latest observation.",
                      result={"plan": task.plan})
                sequence += 1
            if decision.get("summary"):
                _step(task, sequence, "decision", decision["summary"][:1000])
                sequence += 1
            tool_name = decision.get("tool")
            if not tool_name:
                final = str(decision.get("final") or "I could not produce a final answer.")
                unrecovered_error = bool(observations and observations[-1].get("error"))
                status = "failed" if unrecovered_error or not decision.get("final") else "completed"
                _step(task, sequence, "final", "Final response generated.", result={"output": final})
                sequence += 1
                break
            signature = json.dumps([tool_name, decision.get("arguments", {})], sort_keys=True, ensure_ascii=True)
            if signature in seen:
                raise RuntimeError("Repeated tool call detected; stopping to prevent an execution loop.")
            seen.add(signature)
            failure = None
            for attempt in range(retries + 1):
                tool_start = time.monotonic()
                try:
                    result = execute_tool(tool_name, decision.get("arguments", {}), task.user, task, enabled_names)
                    step = _step(task, sequence, "tool", f"Executed {tool_name}.", tool_name=tool_name,
                        arguments=decision.get("arguments", {}), result=result, retry_attempt=attempt,
                        duration_ms=int((time.monotonic() - tool_start) * 1000))
                    try:
                        tool_record = Tool.objects.get(name=tool_name)
                        ToolExecution.objects.create(task=task, tool=tool_record, step=step, success=True)
                    except Tool.DoesNotExist:
                        logger.error("Executed tool missing registry record: %s", tool_name)
                    sequence += 1
                    observations.append({"tool": tool_name, "result": result})
                    failure = None
                    break
                except (ToolError, RuntimeError, TimeoutError, ValueError) as exc:
                    failure = str(exc)
                    step = _step(task, sequence, "tool_error", f"{tool_name} failed.", tool_name=tool_name,
                        arguments=decision.get("arguments", {}), error=failure, retry_attempt=attempt,
                        duration_ms=int((time.monotonic() - tool_start) * 1000))
                    try:
                        ToolExecution.objects.create(task=task, tool=Tool.objects.get(name=tool_name), step=step, success=False)
                    except Tool.DoesNotExist:
                        pass
                    sequence += 1
                    logger.warning("Task %s tool %s failed: %s", task.id, tool_name, failure)
                    if attempt < retries:
                        _step(task, sequence, "retry", f"Retrying {tool_name} (attempt {attempt + 2}).", retry_attempt=attempt + 1)
                        sequence += 1
            if failure:
                observations.append({"tool": tool_name, "error": failure})
                # Give the reasoning engine one opportunity to explain or recover with another registered tool.
                if iteration + 1 < limit:
                    continue
                final = f"I couldn't complete the request: {failure}"
                break
        else:
            final = f"Stopped safely after reaching the {limit}-step limit."
        if status == "failed" and final and not task.steps.filter(kind="final").exists():
            _step(task, sequence, "final", "Execution stopped before successful completion.", result={"output": final})
            sequence += 1
    except Exception as exc:
        logger.exception("Agent task %s failed", task.id)
        final = f"I couldn't complete the request: {exc}"
        status = "failed"
        _step(task, sequence, "error", "Execution stopped because of an unexpected error.", error=str(exc))
        sequence += 1
    duration = int((time.monotonic() - started) * 1000)
    task.status = status
    task.final_output = final
    task.duration_ms = duration
    task.completed_at = timezone.now()
    if status == "failed":
        task.diagnostic = diagnose(task)
    with transaction.atomic():
        task.save(update_fields=["status", "final_output", "duration_ms", "completed_at", "diagnostic"])
        Message.objects.create(conversation=task.conversation, role="assistant", content=final)
        if not task.conversation.title.startswith("Evaluation:"):
            save_episode(task)
    return task
