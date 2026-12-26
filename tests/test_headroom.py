import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from headroom import Profiler, progress
from headroom.replay import replay

HERE = Path(__file__).parent


async def slow():
    await asyncio.sleep(0.05)


async def slower():
    await asyncio.sleep(0.1)


async def both():
    await asyncio.gather(slow(), slower())


def gain(profile, name, factor=0.5):
    return profile.what_if(f"test_headroom.{name}", factor)[0]


def test_the_shorter_of_two_parallel_waits_is_not_worth_it():
    profile = Profiler(HERE).run(both())
    assert gain(profile, "slow") == pytest.approx(0, abs=0.03)
    assert gain(profile, "slower") == pytest.approx(0.5, abs=0.06)
    assert gain(profile, "slower", 0.9) == pytest.approx(0.5, abs=0.06)


def test_replay_without_changes_matches_the_clock():
    profile = Profiler(HERE).run(both())
    assert replay(profile.lines)[0] == pytest.approx(profile.elapsed, rel=0.1)


async def locked():
    lock = asyncio.Lock()

    async def one():
        async with lock:
            await slow()

    await asyncio.gather(one(), one(), one())


def test_a_lock_makes_tasks_wait_for_each_other():
    assert gain(Profiler(HERE).run(locked()), "slow") == pytest.approx(0.5, abs=0.06)


async def failing():
    async def bad():
        await slow()
        raise ValueError("no")

    results = await asyncio.gather(bad(), slower(), return_exceptions=True)
    assert isinstance(results[0], ValueError)
    with progress("tail"):
        await slow()
    return results


def test_errors_and_results_are_untouched():
    profile = Profiler(HERE).run(failing())
    assert replay(profile.lines)[1]["tail"] == pytest.approx(0.05, abs=0.02)


def test_the_loop_is_left_as_it_was():
    async def check():
        loop = asyncio.get_running_loop()
        await Profiler(HERE).record(slow())
        assert loop.get_task_factory() is None
        assert type(loop.create_future()) is type(asyncio.Future())

    asyncio.run(check())


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_page_computes_the_same_as_python(tmp_path):
    profile = Profiler(HERE).run(failing())
    script = (HERE.parent / "src/headroom/page.html").read_text(encoding="utf-8").split("<script>")[1].split("</script>")[0]
    ask = f"\nconst L={json.dumps(profile.lines)};console.log(JSON.stringify([0,.5,.9].map(f=>replay(L,'test_headroom.slow',f))))"
    out = json.loads(subprocess.run(["node", "-e", script + ask], capture_output=True, text=True, check=True).stdout)
    for factor, page in zip((0, 0.5, 0.9), out, strict=True):
        total, spans = replay(profile.lines, "test_headroom.slow", factor)
        assert page["total"] == pytest.approx(total)
        assert page["spans"] == pytest.approx(spans)
