"""Read a server's tools/list over stdio with a plain MCP client and print it as wire JSON."""
import asyncio, json, os, sys
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

async def main(spec):
    p = StdioServerParameters(command=spec["cmd"][0], args=spec["cmd"][1:], env=spec["env"], cwd=spec["cwd"])
    async with stdio_client(p, errlog=open("/dev/null", "w")) as (r, w):
        async with ClientSession(r, w) as s:
            init = await asyncio.wait_for(s.initialize(), 40)
            tools, cursor = [], None
            while True:
                res = await asyncio.wait_for(s.list_tools(cursor=cursor) if cursor else s.list_tools(), 40)
                tools += [t.model_dump(by_alias=True, mode="json", exclude_none=True) for t in res.tools]
                cursor = res.nextCursor
                if not cursor:
                    break
            # print and leave at once: some servers (everything) keep sending notifications, and a
            # normal teardown can then raise after the list was already read
            sys.stdout.write(json.dumps({"protocol": init.protocolVersion, "tools": tools}) + "\n"); sys.stdout.flush()
            os._exit(0)

asyncio.run(main(json.loads(sys.argv[1])))
