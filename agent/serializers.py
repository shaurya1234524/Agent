from rest_framework import serializers
from .models import AgentConfiguration, AgentTask, Conversation, Message, TaskStep, Tool, UserMemory


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Message
        fields = ["id", "role", "content", "created_at"]


class TaskStepSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaskStep
        fields = ["id", "sequence", "kind", "summary", "tool_name", "arguments", "result", "error", "retry_attempt", "duration_ms", "created_at"]


class TaskSerializer(serializers.ModelSerializer):
    steps = TaskStepSerializer(many=True, read_only=True)

    class Meta:
        model = AgentTask
        fields = ["id", "goal", "status", "plan", "final_output", "diagnostic", "duration_ms", "created_at", "started_at", "completed_at", "steps"]


class ConversationSerializer(serializers.ModelSerializer):
    messages = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = ["id", "title", "created_at", "updated_at", "messages"]

    def get_messages(self, obj):
        messages = list(getattr(obj, "recent_messages", obj.messages.order_by("-created_at")[:30]))
        messages.reverse()
        return MessageSerializer(messages, many=True).data


class MemorySerializer(serializers.ModelSerializer):
    class Meta:
        model = UserMemory
        fields = ["id", "kind", "content", "created_at", "updated_at"]


class ConfigurationSerializer(serializers.ModelSerializer):
    class Meta:
        model = AgentConfiguration
        fields = ["model", "max_iterations", "max_retries", "enabled_tools", "updated_at"]

    def validate_max_iterations(self, value):
        if not 1 <= value <= 20:
            raise serializers.ValidationError("Must be between 1 and 20.")
        return value

    def validate_max_retries(self, value):
        if value > 3:
            raise serializers.ValidationError("Must be between 0 and 3.")
        return value


class ToolSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tool
        fields = ["name", "description", "enabled", "permission", "requires_confirmation"]
