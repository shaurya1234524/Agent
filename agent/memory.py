from django.db.models import Q
from .models import AgentTask, Message, UserMemory

STOP_WORDS = {
    "about", "after", "again", "calculate", "could", "current", "find", "from",
    "have", "help", "please", "search", "that", "task", "tell", "this", "what",
    "when", "where", "which", "with", "would", "your",
}


def retrieve_relevant(user, query, limit=8, exclude_conversation_id=None):
    terms = [term.strip(".,?!:;()[]{}\"'").lower() for term in query.split()]
    terms = [term for term in terms if len(term) > 3 and term not in STOP_WORDS][:8]
    memories = UserMemory.objects.filter(user=user)
    if terms:
        filter_query = Q()
        for term in terms:
            filter_query |= Q(content__icontains=term)
        memories = memories.filter(filter_query)
    else:
        memories = memories.none()
    selected = list(memories.order_by("-created_at").values("id", "kind", "content", "created_at")[:limit])
    episodes = AgentTask.objects.filter(user=user, status__in=["completed", "failed"]).order_by("-created_at")
    if terms:
        query_filter = Q()
        for term in terms:
            query_filter |= Q(goal__icontains=term) | Q(final_output__icontains=term)
        episodes = episodes.filter(query_filter)
    else:
        episodes = episodes.none()
    for task in episodes[:max(0, limit - len(selected))]:
        selected.append({"id": task.id, "kind": "episode", "content": f"Task: {task.goal}\nOutcome ({task.status}): {task.final_output[:700]}"})
    if terms and len(selected) < limit:
        message_filter = Q()
        for term in terms:
            message_filter |= Q(content__icontains=term)
        history = Message.objects.filter(conversation__user=user).filter(message_filter)
        if exclude_conversation_id is not None:
            history = history.exclude(conversation_id=exclude_conversation_id)
        history = history.order_by("-created_at")
        for item in history[:max(0, limit - len(selected))]:
            selected.append({"id": item.id, "kind": "conversation", "content": f"Earlier {item.role} message: {item.content[:700]}"})
    selected = selected[:limit]
    for item in selected:
        if hasattr(item.get("created_at"), "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
    return selected


def search_memories(user, query, limit=5, exclude_conversation_id=None):
    words = [word.strip(".,?!:;()[]{}\"'") for word in query.split()
             if len(word.strip(".,?!:;()[]{}\"'")) > 2 and word.strip(".,?!:;()[]{}\"'").lower() not in STOP_WORDS]
    qs = UserMemory.objects.filter(user=user)
    if words:
        condition = Q()
        for word in words[:10]:
            condition |= Q(content__icontains=word)
        qs = qs.filter(condition)
    results = [{"kind": item.kind, "content": item.content} for item in qs.order_by("-created_at")[:limit]]
    if words and len(results) < limit:
        condition = Q()
        for word in words[:10]:
            condition |= Q(content__icontains=word)
        messages = Message.objects.filter(conversation__user=user).filter(condition)
        if exclude_conversation_id is not None:
            messages = messages.exclude(conversation_id=exclude_conversation_id)
        messages = messages.order_by("-created_at")
        results.extend({"kind": "conversation", "content": f"Earlier {row.role} message: {row.content[:700]}"}
                       for row in messages[:max(0, limit - len(results))])
    return results[:limit]


def save_episode(task):
    outcome = f"Task {task.status}: {task.goal}\nOutcome: {task.final_output[:1500]}"
    UserMemory.objects.create(user=task.user, kind="episode", content=outcome, source_task=task)


def recent_messages(conversation, limit=8):
    return list(conversation.messages.order_by("-created_at").values("role", "content")[:limit])[::-1]
