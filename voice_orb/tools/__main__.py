"""
Test the tools without Claude:
    python -m voice_orb.tools                        list tools + run get_time
    python -m voice_orb.tools set_volume level=30    run one tool
"""

import sys

from voice_orb.tools import TOOLS, get_tool_definitions, run_tool

if len(sys.argv) > 1:
    args = {}
    for pair in sys.argv[2:]:
        k, v = pair.split("=", 1)
        args[k] = int(v) if v.isdigit() else v
    print(run_tool(sys.argv[1], args))
else:
    print("Registered tools:")
    for d in get_tool_definitions():
        print(f"  - {d['name']}: {d['description']}")
    print("\nget_time ->", run_tool("get_time", {}))
    print("fake tool ->", run_tool("make_coffee", {}))
    from voice_orb import config
    expected = {"set_volume", "get_time"} | ({"open_app", "lock_screen", "media_control"} if config.WINDOWS else set())
    assert expected <= set(TOOLS), expected - set(TOOLS)
