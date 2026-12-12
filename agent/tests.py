import json
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .memory import retrieve_relevant, search_memories
from .models import AgentConfiguration, AgentTask, Conversation, Message, Tool, UserMemory
from .tools import ToolError, calculator, execute_tool, file_reader


class CalculatorTests(TestCase):
    def test_arithmetic_and_division_by_zero(self):
        user = get_user_model().objects.create_user(username="calc-user", password="test-pass-12345")
        conversation = Conversation.objects.create(user=user, title="calc")
        task = AgentTask.objects.create(user=user, conversation=conversation, goal="calculate")
        self.assertEqual(calculator({"operation": "add", "values": [2, 3.5]}, user, task)["result"], 5.5)
        with self.assertRaises(ToolError):
            calculator({"operation": "divide", "values": [4, 0]}, user, task)


class SafeFileAccessTests(TestCase):
    def test_rejects_path_escape(self):
        user = get_user_model().objects.create_user(username="files-user", password="test-pass-12345")
        conversation = Conversation.objects.create(user=user, title="files")
        task = AgentTask.objects.create(user=user, conversation=conversation, goal="read")
        with tempfile.TemporaryDirectory() as directory:
            outside = Path(directory).parent / "not-approved.txt"
            with override_settings(AGENT_WORKSPACE_DIR=Path(directory)):
                with self.assertRaises(ToolError):
                    file_reader({"path": str(outside)}, user, task)

    def test_reads_approved_text_file(self):
        user = get_user_model().objects.create_user(username="safe-user", password="test-pass-12345")
        conversation = Conversation.objects.create(user=user, title="safe")
        task = AgentTask.objects.create(user=user, conversation=conversation, goal="read")
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "notes.txt").write_text("approved", encoding="utf-8")
            with override_settings(AGENT_WORKSPACE_DIR=Path(directory)):
                result = file_reader({"path": "notes.txt"}, user, task)
        self.assertEqual(result["content"], "approved")


class AgentApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="api-user", password="test-pass-12345")
        self.other = get_user_model().objects.create_user(username="other-user", password="test-pass-12345")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    @override_settings(AGENT_PROVIDER="mock", AGENT_MAX_ITERATIONS=6)
    def test_chat_runs_calculator_and_persists_trace(self):
        response = self.client.post("/api/chat/", {"message": "Calculate 144 / 12."}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        task = AgentTask.objects.get(pk=response.data["task"]["id"])
        self.assertEqual(task.status, "completed")
        self.assertIn("12", task.final_output)
        self.assertTrue(task.steps.filter(tool_name="calculator").exists())
        self.assertTrue(task.tool_executions.filter(success=True).exists())
        self.assertTrue(task.memories.exists())
        follow_up = self.client.post("/api/chat/", {"message": "Calculate 2 + 3."}, format="json")
        self.assertEqual(follow_up.status_code, 200, follow_up.data)

    def test_memory_and_task_access_are_user_scoped(self):
        memory = UserMemory.objects.create(user=self.other, kind="fact", content="private")
        response = self.client.delete(f"/api/memories/{memory.id}/")
        self.assertEqual(response.status_code, 404)
        conversation = Conversation.objects.create(user=self.other, title="private")
        task = AgentTask.objects.create(user=self.other, conversation=conversation, goal="private task")
        response = self.client.get(f"/api/tasks/{task.id}/")
        self.assertEqual(response.status_code, 404)

    def test_empty_enabled_tool_list_remains_disabled(self):
        config = AgentConfiguration.objects.create(user=self.user, enabled_tools=[])
        response = self.client.patch("/api/configuration/", {"enabled_tools": []}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        config.refresh_from_db()
        self.assertEqual(config.enabled_tools, [])

    def test_disabled_tool_is_not_executable(self):
        tool = Tool.objects.get(name="calculator")
        config = AgentConfiguration.objects.create(user=self.user, enabled_tools=[])
        conversation = Conversation.objects.create(user=self.user, title="disabled")
        task = AgentTask.objects.create(user=self.user, conversation=conversation, goal="calculate")
        with self.assertRaises(ToolError):
            execute_tool("calculator", {"operation": "add", "values": [1, 2]}, self.user, task, config.enabled_tools)

    def test_memory_retrieval_uses_relevant_owned_conversation_context(self):
        conversation = Conversation.objects.create(user=self.user, title="Preference")
        Message.objects.create(conversation=conversation, role="user", content="My preferred language is Spanish.")
        other_conversation = Conversation.objects.create(user=self.other, title="Other preference")
        Message.objects.create(conversation=other_conversation, role="user", content="My preferred language is French.")
        context = retrieve_relevant(self.user, "What is my preferred language?")
        serialized = json.dumps(context)
        self.assertIn("Spanish", serialized)
        self.assertNotIn("French", serialized)

    def test_memory_search_excludes_the_current_conversation_prompt(self):
        conversation = Conversation.objects.create(user=self.user, title="Search")
        Message.objects.create(conversation=conversation, role="user", content="Find my preferred language.")
        UserMemory.objects.create(user=self.user, kind="fact", content="Preferred language: Spanish.")
        results = search_memories(self.user, "preferred language", exclude_conversation_id=conversation.id)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["content"], "Preferred language: Spanish.")
        history = self.client.get("/api/conversations/")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.data[0]["messages"][0]["content"], "Find my preferred language.")

    @override_settings(AGENT_PROVIDER="mock")
    def test_explicit_remember_request_saves_preference_memory(self):
        response = self.client.post("/api/chat/", {"message": "Remember that I prefer Spanish."}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        memory = UserMemory.objects.filter(user=self.user, kind="preference").latest("created_at")
        self.assertEqual(memory.content, "I prefer Spanish")
