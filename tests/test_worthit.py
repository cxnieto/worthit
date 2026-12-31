import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from worthit import Profiler, progress
from worthit.recorder import Recorder
from worthit.replay import replay

HERE = Path(__file__).parent


async def slow():
    await asyncio.sleep(0.05)


async def slower():
    await asyncio.sleep(0.1)


async def both():
    await asyncio.gather(slow(), slower())


def gain(profile, name, factor=0.5):
    return profile.what_if(f"test_worthit.{name}", factor)[0]


def test_the_shorter_of_two_parallel_waits_is_not_worth_it():
    profile = Profiler(HERE).run(both())
    assert gain(profile, "slow") == pytest.approx(0, abs=0.03)
    assert gain(profile, "slower") == pytest.approx(0.5, abs=0.06)
    assert gain(profile, "slower", 0.9) == pytest.approx(0.5, abs=0.06)


async def long_enough():
    await asyncio.gather(slow(), asyncio.sleep(0.4))  # a Windows timer can be 20 ms late, which is not the app's time


def test_replay_without_changes_matches_the_clock():
    profile = Profiler(HERE).run(long_enough())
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
    script = (HERE.parent / "src/worthit/page.html").read_text(encoding="utf-8").split("<script>")[1].split("</script>")[0]
    ask = f"\nconst L={json.dumps(profile.lines)};console.log(JSON.stringify([0,.5,.9].map(f=>replay(L,'test_worthit.slow',f))))"
    out = json.loads(subprocess.run(["node", "-e", script + ask], capture_output=True, text=True, check=True).stdout)
    for factor, page in zip((0, 0.5, 0.9), out, strict=True):
        total, spans = replay(profile.lines, "test_worthit.slow", factor)
        assert page["total"] == pytest.approx(total)
        assert page["spans"] == pytest.approx(spans)


def test_libraries_and_neighbor_folders_are_not_your_code(tmp_path):
    mine, library, neighbor = tmp_path / "app", tmp_path / "app/.venv/lib/site-packages/lib", tmp_path / "app2"
    for folder in (mine, library, neighbor):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "code.py").write_text("def f(): pass\nf()")
    recorder = Recorder(mine)
    names = [
        recorder.name_of(compile("x = 1", str(f / "code.py"), "exec").replace(co_name="f", co_qualname="f"))
        for f in (mine, library, neighbor)
    ]
    assert names == ["code.f", None, None]
