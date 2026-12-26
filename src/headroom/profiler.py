"""How much faster would the whole thing be if this function were faster?"""

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path

from .recorder import Recorder, progress
from .replay import replay

__all__ = ["Profiler", "progress"]


@dataclass
class Profile:
    lines: list = field(repr=False)
    elapsed: float

    def functions(self):
        """{function: seconds spent in it, counting what it calls}. Overlapping tasks add up."""
        out = {}
        for steps in self.lines:
            for step in steps:
                if step[0] in ("cpu", "wait"):
                    for name in step[2]:
                        out[name] = out.get(name, 0) + step[1]
                if step[0] == "wait":
                    for name, seconds in step[3].items():
                        out[name] = out.get(name, 0) + seconds
        return out

    def what_if(self, name, factor=0.5):
        """Predicted fraction of total time saved, and the same for each progress span."""
        base, spans = replay(self.lines)
        total, faster = replay(self.lines, name, factor)
        return (base - total) / base if base else 0.0, {k: (v - faster[k]) / v if v else 0.0 for k, v in spans.items()}

    def table(self, factor=0.5):
        rows = [(name, seconds, *self.what_if(name, factor)) for name, seconds in self.functions().items() if seconds > self.elapsed / 1000]
        return sorted(rows, key=lambda r: (-next(iter(r[3].values()), r[2]), -r[1]))

    def text(self, factor=0.5):
        rows = self.table(factor)
        width = max([len(r[0]) for r in rows] + [8])
        spans = sorted({k for r in rows for k in r[3]})
        head = f"{'function':{width}}  {'time in it':>10}  {'you gain':>8}" + "".join(f"  {s:>12}" for s in spans)
        lines = [f"total {self.elapsed * 1000:.0f} ms. If each function took {factor:.0%} less:", "", head]
        for name, seconds, gain, by_span in rows:
            lines.append(
                f"{name:{width}}  {seconds * 1000:7.0f} ms  {round(gain, 2) + 0.0:8.0%}"
                + "".join(f"  {round(by_span.get(s, 0), 2) + 0.0:12.0%}" for s in spans)
            )
        return "\n".join(lines)

    def html(self, path):
        page = Path(__file__).with_name("page.html").read_text(encoding="utf-8")
        data = {"lines": self.lines, "elapsed": self.elapsed, "functions": self.functions()}
        Path(path).write_text(page.replace("/*DATA*/null", json.dumps(data).replace("</", "<\\/")), encoding="utf-8")


class Profiler:
    def __init__(self, where):
        self.where = where

    async def record(self, coroutine):
        with Recorder(self.where) as recorder:
            await asyncio.get_running_loop().create_task(coroutine)
        return Profile([line.steps for line in recorder.lines], recorder.elapsed)

    def run(self, coroutine):
        return asyncio.run(self.record(coroutine))
