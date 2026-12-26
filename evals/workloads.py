"""Programs with known costs. SPEED[name] = 0.5 makes that function really take half the time."""

import asyncio
import contextlib
import time

from headroom import progress

SPEED = {}
LATENCY = []


def burn(name, ms):
    end = time.perf_counter() + ms / 1000 * SPEED.get(name, 1)
    while time.perf_counter() < end:
        pass


async def pause(name, ms):
    await asyncio.sleep(ms / 1000 * SPEED.get(name, 1))


async def query():
    await pause("query", 60)


async def remote_api():
    await pause("remote_api", 100)


def render():
    burn("render", 30)


def parse():
    burn("parse", 12)


async def one_after_another():
    for _ in range(3):
        await query()
        render()


async def two_at_once():
    await asyncio.gather(query(), remote_api())
    render()


async def cpu_in_every_task():
    async def handle():
        await query()
        render()

    async with asyncio.TaskGroup() as group:
        for _ in range(8):
            group.create_task(handle())


async def limited_connections():
    pool = asyncio.Semaphore(2)

    async def handle():
        async with pool:
            await query()
        parse()

    await asyncio.gather(*(handle() for _ in range(10)))


async def save():
    await pause("save", 40)


async def producer_consumer():
    queue = asyncio.Queue(maxsize=2)

    async def produce():
        for i in range(10):
            await pause("produce", 25)
            await queue.put(i)
        await queue.put(None)

    async def consume():
        while await queue.get() is not None:
            parse()
            await save()

    await asyncio.gather(produce(), consume())


async def background_refresh():
    async def refresh():
        while True:
            burn("refresh", 10)
            await asyncio.sleep(0.02)

    task = asyncio.create_task(refresh())
    for _ in range(4):
        await query()
        render()
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


def shrink_image():
    time.sleep(0.08 * SPEED.get("shrink_image", 1))


async def work_in_threads():
    async def upload():
        await asyncio.to_thread(shrink_image)
        await save()

    await asyncio.gather(upload(), upload(), remote_api())


async def first_answer_wins():
    async def primary():
        await pause("primary", 120)

    async def replica():
        await pause("replica", 90)

    done, pending = await asyncio.wait([asyncio.create_task(primary()), asyncio.create_task(replica())])
    render()
    return done, pending


async def requests_over_time():
    async def request():
        start = time.perf_counter()
        with progress("request"):
            await asyncio.gather(query(), save())
            render()
        LATENCY.append(time.perf_counter() - start)

    async with asyncio.TaskGroup() as group:
        for _ in range(12):
            group.create_task(request())
            await asyncio.sleep(0.035)


async def fetch(ms):
    reader, writer = await asyncio.open_connection("127.0.0.1", 8793)
    writer.write(f"{ms * SPEED.get('fetch', 1)}\n".encode())
    await reader.readline()
    writer.close()


async def real_sockets():
    """A server in another process answers after a delay."""

    async def handle(ms):
        start = time.perf_counter()
        with progress("request"):
            await fetch(ms)
            parse()
            await fetch(ms)
        LATENCY.append(time.perf_counter() - start)

    await asyncio.gather(*(handle(20 + 9 * i) for i in range(8)))


ALL = {
    one_after_another: ["query", "render"],
    two_at_once: ["query", "remote_api", "render"],
    cpu_in_every_task: ["query", "render"],
    limited_connections: ["query", "parse"],
    producer_consumer: ["produce", "save", "parse"],
    background_refresh: ["query", "render", "refresh"],
    work_in_threads: ["shrink_image", "save", "remote_api"],
    first_answer_wins: ["primary", "replica", "render"],
    requests_over_time: ["query", "save", "render"],
    real_sockets: ["fetch", "parse"],
}
