"""Ask the environment's own lookup command about files that were never committed."""
import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main(root):
    async with stdio_client(StdioServerParameters(command='code-lookup', args=[root])) as streams:
        async with ClientSession(*streams) as session:
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            assert tools == {'find_symbol', 'find_referencing_symbols', 'get_symbols_overview'}, tools
            for name, path, caller in (('price', 'shop.py', 'total'), ('Price', 'shop.go', 'Total')):
                found = await session.call_tool('find_referencing_symbols', {'name_path': name, 'relative_path': path})
                text = ''.join(c.text for c in found.content)
                assert caller in text, text
                print('found the caller of', name, 'in', path)


asyncio.run(asyncio.wait_for(main(sys.argv[1]), 120))
