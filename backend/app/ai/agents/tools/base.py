from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(slots=True)
class ToolResult:
    """
    Result returned by a tool after execution.
    """

    success: bool

    output: str

    data: dict | None = None


class BaseTool(ABC):
    """
    Base class for all agent tools.

    Each tool defines:
    - name: unique identifier
    - description: what the tool does (used by LLM)
    - parameters: JSON schema for function parameters
    - execute(): the actual implementation

    Write tools (those that store an approval draft) set `action_type`. Their
    execute() is wrapped once per class so it first checks the caller's role
    (`self.role`, set from the server-side membership) against
    tools/authz.py; a refused call returns a ToolResult with the reason and
    never reaches the tool's own code.
    """

    # AgentAction.action_type this tool drafts; None = read-only tool.
    action_type: str | None = None

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        execute = cls.__dict__.get("execute")
        if execute is None or getattr(execute, "_role_guarded", False):
            return

        def guarded(self, **kw):
            if self.action_type is not None and not self.permitted():
                from app.ai.agents.tools.authz import denial_message

                return ToolResult(
                    success=False,
                    output=denial_message(getattr(self, "role", None), self.action_type),
                    data={"access_denied": True},
                )
            return execute(self, **kw)

        guarded._role_guarded = True
        guarded.__doc__ = execute.__doc__
        guarded.__wrapped__ = execute
        cls.execute = guarded

    def permitted(self) -> bool:
        """May the caller use this tool? Read-only tools: always."""
        if self.action_type is None:
            return True
        from app.ai.agents.tools.authz import may_create_draft

        return may_create_draft(getattr(self, "role", None), self.action_type)

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique tool name."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Tool description for the LLM."""
        ...

    @property
    @abstractmethod
    def parameters(self) -> dict:
        """
        JSON Schema for the tool parameters.

        Example:
        {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query"
                }
            },
            "required": ["query"]
        }
        """
        ...

    @abstractmethod
    def execute(self, **kwargs) -> ToolResult:
        """
        Execute the tool with the given arguments.
        """
        ...

    def to_openai_schema(self) -> dict:
        """
        Convert this tool to OpenAI function calling format.
        """

        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }
