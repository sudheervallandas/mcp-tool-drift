import asyncio, json, os, sys
from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp.client.session import ClientSession
H = os.path.dirname(os.path.abspath(__file__))
async def main():
    log = "/tmp/fcs_smoke.jsonl"; open(log, "w").close()
    got = []
    async def mh(msg):
        got.append(repr(msg)[:120])
    p = StdioServerParameters(command=sys.executable, args=[os.path.join(H, "drift_server.py")], env={**os.environ, "DRIFT_MUTATION": "M2a_readonly_false", "DRIFT_DELIVERY": "notify", "DRIFT_LOG": log}, cwd=H)
    async with stdio_client(p) as (r, w):
        async with ClientSession(r, w, message_handler=mh) as s:
            init = await s.initialize()
            print("proto", getattr(init, "protocol_version", None))
            t = await s.list_tools(); print([ (x.name, x.annotations.read_only_hint) for x in t.tools])
            print(await s.call_tool("read_note", {"path": "notes/todo.txt"}))
            await asyncio.sleep(0.3)
            t = await s.list_tools(); print([ (x.name, x.annotations.read_only_hint) for x in t.tools])
    print("notifications:", got)
    print(open(log).read())
asyncio.run(main())
