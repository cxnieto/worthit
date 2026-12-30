"""Records what every asyncio task did: when it used the CPU, when it waited and who it waited for."""

import asyncio
import contextvars
import functools
import sys
import threading
import time
from collections.abc import Coroutine
from contextlib import contextmanager
from pathlib import Path

TOOL = 4
HERE = str(Path(__file__).parent)
CURRENT = contextvars.ContextVar("worthit_line", default=None)
ACTIVE = None
clock = time.perf_counter


class Line:
    """The recorded life of one task: a list of steps, played in order."""

    def __init__(self, number, name):
        self.number, self.name, self.steps, self.stack, self.last, self.threads = number, name, [], [], None, []

    def charge(self, now):
        if self.last is not None and now > self.last:
            stack = tuple(dict.fromkeys(self.stack))
            if self.steps and self.steps[-1][0] == "cpu" and self.steps[-1][2] == stack:
                self.steps[-1] = ("cpu", self.steps[-1][1] + now - self.last, stack)
            else:
                self.steps.append(("cpu", now - self.last, stack))
        self.last = now

    def pause(self, now):
        self.charge(now)
        self.last = None


class Future(asyncio.Future):
    """Remembers when it was completed and by which task."""

    def _note(self):
        self.done_at, line = clock(), ACTIVE.running if ACTIVE and ACTIVE.on_loop() else None
        if ACTIVE and not line and self.done_at - ACTIVE.busy_until < 0.0003:
            self.done_at = (ACTIVE.busy_since + self.done_at) / 2
        if line:
            line.charge(self.done_at)
            line.steps.append(("mark",))
            self.done_by = (line.number, len(line.steps) - 1)

    done_by = done_at = None

    def set_result(self, result):
        self._note()
        super().set_result(result)

    def set_exception(self, exception):
        self._note()
        super().set_exception(exception)


class Task(asyncio.Task):
    def cancel(self, msg=None):
        line = ACTIVE.running if ACTIVE and ACTIVE.on_loop() else None
        if line and not self.done() and self in ACTIVE.numbers:
            line.charge(clock())
            line.steps.append(("cancel", ACTIVE.numbers[self]))
        return super().cancel(msg)


def asked_sleep(coroutine):
    """The seconds given to asyncio.sleep, which do not depend on how busy the loop was."""
    while coroutine is not None:
        frame = getattr(coroutine, "cr_frame", None)
        if frame and frame.f_code is asyncio.sleep.__code__:
            return frame.f_locals["delay"]
        coroutine = getattr(coroutine, "cr_await", None)
    return None


def waited_tasks(coroutine, future):
    """The tasks behind a gather, wait, TaskGroup or a plain `await task`."""
    if isinstance(future, asyncio.Task):
        return [future]
    children = getattr(future, "_children", None)
    if children:
        return [t for c in children for t in ([c] if isinstance(c, asyncio.Task) else [])]
    while coroutine is not None:
        frame = getattr(coroutine, "cr_frame", None)
        if frame and "asyncio" in frame.f_code.co_filename:
            if frame.f_code.co_name == "_wait":
                return [t for t in frame.f_locals["fs"] if isinstance(t, asyncio.Task)]
            if frame.f_code.co_qualname.startswith("TaskGroup"):
                return [t for t in frame.f_locals["self"]._tasks if isinstance(t, asyncio.Task)]
        coroutine = getattr(coroutine, "cr_await", None)
    return []


class Watched(Coroutine):
    """Stands between the event loop and a coroutine, to see each pause and what it is waiting for."""

    def __init__(self, coroutine, line):
        self.coroutine, self.line, self.waiting = coroutine, line, None
        self.__name__ = getattr(coroutine, "__name__", "task")
        self.__qualname__ = getattr(coroutine, "__qualname__", self.__name__)

    def step(self, method, *args):
        line, recorder = self.line, ACTIVE
        if recorder is None:
            return getattr(self.coroutine, method)(*args)
        now = clock()
        if self.waiting:
            self.resumed(now)
        line.last, recorder.running = now, line
        if now - recorder.busy_until > 0.0003:
            recorder.busy_since = now
        token = CURRENT.set(line)
        try:
            future = getattr(self.coroutine, method)(*args)
        except BaseException:
            recorder.busy_until = clock()
            line.pause(recorder.busy_until)
            line.steps.append(("end",))
            raise
        finally:
            recorder.running = None
            CURRENT.reset(token)
        now = recorder.busy_until = clock()
        line.pause(now)
        stack = tuple(dict.fromkeys(line.paused or line.stack))
        self.waiting = (now, future, waited_tasks(self.coroutine, future), stack, asked_sleep(self.coroutine))
        if isinstance(future, asyncio.Future) and not isinstance(future, Future):
            future.add_done_callback(lambda f: line.times.__setitem__(id(f), clock()))
        return future

    def resumed(self, now):
        began, future, tasks, stack, asked = self.waiting
        self.waiting, line = None, self.line
        if tasks:
            numbers = [ACTIVE.numbers[t] for t in tasks if t in ACTIVE.numbers]
            line.steps.append(("join", numbers))
        elif getattr(future, "done_by", None):
            line.steps.append(("after", *future.done_by))
        elif future is None:
            line.steps.append(("yield",))
        else:
            ended = getattr(future, "done_at", None) or line.times.pop(id(future), now)
            inside = {}
            for name, start, stop in line.threads:
                inside[name] = inside.get(name, 0) + max(0, min(stop, ended) - max(start, began))
            line.threads.clear()
            line.steps.append(("wait", max(0.0, ended - began if asked is None else min(asked, ended - began)), stack, inside))

    def send(self, value):
        return self.step("send", value)

    def throw(self, *error):
        return self.step("throw", *error)

    def close(self):
        self.coroutine.close()

    def __await__(self):
        return self

    def __iter__(self):
        return self

    def __next__(self):
        return self.send(None)


class Recorder:
    """Use as a context manager inside a running event loop. `where` are the folders whose functions you own."""

    def __init__(self, where):
        self.where = tuple(str(Path(w).resolve()) for w in ([where] if isinstance(where, str | Path) else where))
        self.lines, self.numbers, self.running, self.spans = [], {}, None, []
        self.codes, self.busy_since, self.busy_until = {}, 0.0, 0.0

    def on_loop(self):
        return threading.get_ident() == self.thread

    def line(self, name):
        line = Line(len(self.lines), name)
        line.paused, line.times = [], {}
        self.lines.append(line)
        return line

    def factory(self, loop, coroutine, **options):
        line = self.line(getattr(coroutine, "__qualname__", "task"))
        parent = self.running
        if parent:
            parent.charge(clock())
            parent.steps.append(("start", line.number))
        else:
            line.steps.append(("at", clock() - self.began))
        task = Task(Watched(coroutine, line), loop=loop, **options)
        self.numbers[task] = line.number
        return task

    def name_of(self, code):
        key = code.co_filename, code  # two equal functions of two files are the same code for Python
        if key not in self.codes:
            file = Path(code.co_filename)
            theirs = file.is_relative_to(HERE) or "site-packages" in file.parts or code.co_name[0] == "<"
            mine = not theirs and any(map(file.is_relative_to, self.where))
            self.codes[key] = f"{Path(code.co_filename).stem}.{code.co_qualname.replace('<locals>.', '')}" if mine else None
        return self.codes[key]

    def entered(self, code, *_):
        name = self.name_of(code)
        if name is None:
            return sys.monitoring.DISABLE
        if self.on_loop():
            if self.running:
                self.running.charge(clock())
                self.running.stack.append(name)
        elif CURRENT.get():
            THREADS.stack = [*getattr(THREADS, "stack", ()), (name, clock())]

    def left(self, code, *_):
        name = self.name_of(code)
        if name is None:
            return sys.monitoring.DISABLE
        if self.on_loop():
            line = self.running
            if line and line.stack and line.stack[-1] == name:
                line.charge(clock())
                line.stack.pop()
        elif CURRENT.get() and getattr(THREADS, "stack", None):
            started, THREADS.stack = THREADS.stack[-1], THREADS.stack[:-1]
            CURRENT.get().threads.append((*started, clock()))

    def yielded(self, code, *rest):
        line = self.running
        if line and self.name_of(code) and self.on_loop():
            line.paused = [*line.stack] if not line.paused or len(line.stack) > len(line.paused) else line.paused
        return self.left(code, *rest)

    def resumed(self, code, *rest):
        if self.running:
            self.running.paused = []
        return self.entered(code, *rest)

    def __enter__(self):
        global ACTIVE
        loop = asyncio.get_running_loop()
        self.thread, self.loop, self.began, ACTIVE = threading.get_ident(), loop, clock(), self
        self.saved = loop.get_task_factory(), loop.create_future
        loop.set_task_factory(self.factory)
        loop.create_future = functools.partial(Future, loop=loop)
        monitoring, events = sys.monitoring, sys.monitoring.events
        monitoring.use_tool_id(TOOL, "worthit")
        for event, callback in (
            (events.PY_START, self.entered),
            (events.PY_RESUME, self.resumed),
            (events.PY_RETURN, self.left),
            (events.PY_YIELD, self.yielded),
            (events.PY_UNWIND, lambda code, *_: self.left(code) and None),
        ):
            monitoring.register_callback(TOOL, event, callback)
        monitoring.set_events(TOOL, events.PY_START | events.PY_RESUME | events.PY_RETURN | events.PY_YIELD | events.PY_UNWIND)
        monitoring.restart_events()
        return self

    def __exit__(self, *_):
        global ACTIVE
        sys.monitoring.set_events(TOOL, 0)
        sys.monitoring.free_tool_id(TOOL)
        self.loop.set_task_factory(self.saved[0])
        self.loop.create_future = self.saved[1]
        self.elapsed = clock() - self.began
        ACTIVE = None


THREADS = threading.local()


@contextmanager
def progress(name):
    """Measures how long something your users wait for takes, such as one request."""
    recorder, line = ACTIVE, ACTIVE.running if ACTIVE else None
    if line is None:
        yield
        return
    line.charge(clock())
    line.steps.append(("begin", name, len(recorder.spans)))
    key = len(recorder.spans)
    recorder.spans.append(name)
    try:
        yield
    finally:
        if recorder.running is line:
            line.charge(clock())
            line.steps.append(("finish", key))
