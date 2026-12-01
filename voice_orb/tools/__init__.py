"""
Tools that Claude can call, plus the registry that collects them.

HOW THE REGISTRY WORKS
----------------------
Put @tool(...) above a normal Python function (in system.py, media.py, or a new
file in this folder) and it gets added to the TOOLS dictionary. brain.py sends
every tool's description to Claude; when Claude decides to use one, brain.py
calls run_tool(name, args).

TO ADD A NEW TOOL: copy an example from system.py, change the name,
description, parameters, and body. A new file in this folder must also be
added to the import line at the bottom of this file.

Test tools without Claude:
    python -m voice_orb.tools                       (list tools + run get_time)
    python -m voice_orb.tools open_app name=notepad
"""

# name -> {"function": the Python function, "definition": schema sent to Claude}
TOOLS = {}


def tool(description, parameters=None):
    """
    Decorator that registers a function as a Claude tool.

    parameters is a dict of  param_name -> JSON-schema type info, e.g.
        {"level": {"type": "integer", "description": "0 to 100"}}
    Every listed parameter is required.

    (A decorator is a bit like a Java annotation, except it's code that runs
    when the function is defined.)
    """
    parameters = parameters or {}

    def register(func):
        TOOLS[func.__name__] = {
            "function": func,
            "definition": {
                "name": func.__name__,
                "description": description,
                "input_schema": {
                    "type": "object",
                    "properties": parameters,
                    "required": list(parameters.keys()),
                },
            },
        }
        return func  # the function itself is unchanged

    return register


turn = 0  # counts your questions; lets a tool tell "asked earlier" from "asked just now"


def new_turn():
    """Called by the brain at the start of each question."""
    global turn
    turn += 1


def get_tool_definitions():
    """List of tool schemas in the format the Claude API expects."""
    return [t["definition"] for t in TOOLS.values()]


def run_tool(name, args):
    """
    Run a tool by name. Always returns (result_text, is_error) and never
    raises, so a broken tool can't crash the assistant.
    """
    if name not in TOOLS:
        return f"Unknown tool '{name}'. Available: {', '.join(TOOLS)}", True
    try:
        result = TOOLS[name]["function"](**args)  # **args = pass dict as keyword args
        return str(result), False
    except TypeError as e:  # wrong/missing arguments
        return f"Bad arguments for {name}: {e}", True
    except Exception as e:
        return f"{name} failed: {e}", True


# Importing these files runs their @tool decorators, which fills TOOLS.
from voice_orb.tools import home, pc, system  # noqa: E402,F401
from voice_orb import config  # noqa: E402
if config.WINDOWS:  # media keys are a Windows feature
    from voice_orb.tools import media  # noqa: E402,F401
