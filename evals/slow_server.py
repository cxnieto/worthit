"""Answers each line after the milliseconds it asks for."""

import asyncio


async def answer(reader, writer):
    await asyncio.sleep(float(await reader.readline()) / 1000)
    writer.write(b"done\n")
    await writer.drain()
    writer.close()


async def main():
    server = await asyncio.start_server(answer, "127.0.0.1", 8793)
    print("ready", flush=True)
    await server.serve_forever()


asyncio.run(main())
