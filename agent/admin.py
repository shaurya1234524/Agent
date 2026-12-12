from django.contrib import admin
from .models import AgentConfiguration, AgentEvaluation, AgentTask, Conversation, Message, TaskStep, Tool, ToolExecution, UserMemory

admin.site.register([AgentConfiguration, AgentEvaluation, AgentTask, Conversation, Message, TaskStep, Tool, ToolExecution, UserMemory])
