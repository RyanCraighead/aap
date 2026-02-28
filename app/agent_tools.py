"""
Agent Tools — Register your app's capabilities here.

Each tool is a function the agent can invoke based on natural language.
Use the @tool decorator to register functions.

Example:
    @tool(
        name="greet_user",
        description="Greet the user by name",
        parameters={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
        examples=["Say hello to Ryan", "Greet me"],
    )
    def greet_user(name):
        return {"greeting": f"Hello, {name}!"}
"""

TOOLS = {}


def tool(name, description, parameters=None, examples=None):
    """Decorator to register a function as an agent tool."""
    def decorator(fn):
        TOOLS[name] = {
            "fn": fn,
            "name": name,
            "description": description,
            "parameters": parameters or {},
            "examples": examples or [],
        }
        return fn
    return decorator


# ============ YOUR TOOLS GO HERE ============

@tool(
    name="hello",
    description="A simple greeting tool to test the agent",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Name to greet"},
        },
    },
    examples=["Say hello", "Greet me"],
)
def hello(name="World"):
    return {"message": f"Hello, {name}! The agent is working."}


@tool(
    name="get_app_info",
    description="Get information about this application",
    parameters={},
    examples=["What is this app?", "Tell me about yourself"],
)
def get_app_info():
    return {
        "name": "My Agentic App",
        "description": "A template for building agentic software",
        "version": "1.0.0",
        "protocol": "AAP/1.0",
    }


@tool(
    name="send_to_peer",
    description="Send a message to a connected peer agent app",
    parameters={
        "type": "object",
        "properties": {
            "peer_name": {"type": "string"},
            "message": {"type": "string"},
        },
        "required": ["peer_name", "message"],
    },
    examples=["Tell my other app to do something", "Send a message to the calendar"],
)
def send_to_peer(peer_name, message):
    return {"delegated": True, "peer": peer_name, "message": message}


@tool(
    name="request_peer_action",
    description="Request a connected peer agent to perform a specific action (goes through their permission system)",
    parameters={
        "type": "object",
        "properties": {
            "peer_name": {"type": "string", "description": "Name or ID of the peer agent"},
            "tool": {"type": "string", "description": "The tool/capability to request"},
            "parameters": {"type": "object", "description": "Parameters for the tool"},
            "reason": {"type": "string", "description": "Why this action is being requested"},
        },
        "required": ["peer_name", "tool"],
    },
    examples=[
        "Ask the calendar app to create an event",
        "Request the task manager to create tasks",
    ],
)
def request_peer_action(peer_name, tool, parameters=None, reason=""):
    return {"delegated": True, "peer": peer_name, "tool": tool, "parameters": parameters or {}, "reason": reason}


# ============ HELPERS ============

def execute_tool(name, parameters):
    """Execute a registered tool by name."""
    if name not in TOOLS:
        return {"success": False, "error": f"Unknown tool: {name}"}
    try:
        result = TOOLS[name]["fn"](**parameters)
        return {"success": True, "result": result}
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_tool_definitions():
    """Return tool definitions for the manifest."""
    return [
        {"name": t["name"], "description": t["description"],
         "parameters": t["parameters"], "examples": t["examples"]}
        for t in TOOLS.values()
    ]
