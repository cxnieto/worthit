"""Plays a recording again on a simulated event loop, with one function faster."""

import heapq
from collections import defaultdict


def replay(lines, faster=None, factor=0.0):
    """Returns (total seconds, {span: seconds}). `factor` 0.5 means that function takes half the time."""
    clock, position = [0.0] * len(lines), [0] * len(lines)
    reached, waiting = {}, defaultdict(list)
    ready, order, busy_until, spans, begun, stopped = [], 0, 0.0, {}, {}, set()
    started = {s[1] for steps in lines for s in steps if s[0] == "start"}

    def wake(number, at):
        nonlocal order
        clock[number] = max(clock[number], at)
        order += 1
        heapq.heappush(ready, (clock[number], order, number))

    def arrive(key, at):
        reached[key] = at
        for number in waiting.pop(key, ()):
            wake(number, at)

    for number in range(len(lines)):
        if number not in started:
            wake(number, 0.0)
    while ready:
        at, _, number = heapq.heappop(ready)
        if number in stopped:
            continue
        now, steps = max(at, busy_until), lines[number]
        while position[number] < len(steps):
            step = steps[position[number]]
            kind = step[0]
            if kind == "cpu":
                now += step[1] * (1 - factor if faster in step[2] else 1)
            elif kind in ("wait", "yield"):
                seconds = 0.0
                if kind == "wait":
                    seconds = step[1] * (1 - factor) if faster in step[2] else step[1] - factor * min(step[3].get(faster, 0), step[1])
                position[number] += 1
                busy_until = max(busy_until, now)
                wake(number, now + seconds)
                break
            elif kind == "start":
                wake(step[1], now)
            elif kind == "mark":
                arrive((number, position[number]), now)
            elif kind in ("after", "join"):
                keys = [(step[1], step[2])] if kind == "after" else [(n, "end") for n in step[1]]
                missing = [k for k in keys if k not in reached]
                if missing:
                    waiting[missing[0]].append(number)
                    busy_until = max(busy_until, now)
                    clock[number] = now
                    break
                now = max([now, *(reached[k] for k in keys)])
            elif kind == "at":
                if now < step[1]:
                    position[number] += 1
                    wake(number, step[1])
                    break
            elif kind == "begin":
                begun[step[2]] = (step[1], now)
            elif kind == "finish" and step[1] in begun:
                name, start = begun.pop(step[1])
                spans.setdefault(name, []).append(now - start)
            elif kind == "cancel":
                stopped.add(step[1])
                arrive((step[1], "end"), now)
            elif kind == "end":
                arrive((number, "end"), now)
            position[number] += 1
        else:
            busy_until = max(busy_until, now)
    return reached.get((0, "end"), busy_until), {name: sum(v) / len(v) for name, v in spans.items()}
