"""A page that needs three things. Which one should you make faster?"""

import asyncio
import time

from headroom import progress


async def load_user():
    await asyncio.sleep(0.03)


async def load_orders():
    await asyncio.sleep(0.09)


async def load_recommendations():
    await asyncio.sleep(0.14)


def build_page():
    end = time.perf_counter() + 0.025
    while time.perf_counter() < end:
        pass


async def request():
    with progress("request"):
        await load_user()
        await asyncio.gather(load_orders(), load_recommendations())
        build_page()


async def main():
    async with asyncio.TaskGroup() as group:
        for _ in range(8):
            group.create_task(request())
            await asyncio.sleep(0.04)
