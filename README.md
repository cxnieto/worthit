# headroom

Tells you how much faster your asyncio program would get **before** you optimize anything.

A normal profiler says where the time goes. That is not the same question. In a page that loads orders and recommendations at once, the orders take 720 ms in total, and making them faster saves nothing: the page is waiting for the recommendations.

```
total 485 ms. If each function took 50% less:

function                        time in it  you gain       request
dashboard.load_recommendations     1120 ms        5%           26%
dashboard.request                   401 ms        6%           16%
dashboard.load_user                 200 ms        1%           10%
dashboard.build_page                200 ms        5%            9%
dashboard.load_orders               720 ms        0%            0%
dashboard.main                      321 ms       23%           -8%
```

![An interactive page: pick a function, move a slider and see the timeline shrink](docs/dashboard.png)

## Use it

Requires Python 3.12+. No dependencies.

```powershell
git clone https://github.com/cxnieto/headroom
cd headroom
pip install -e .
cd examples
headroom dashboard.main --html dashboard.html
```

`dashboard.main` is any async function without arguments. `--where src` limits the list to your own code, and `--faster 80` asks about 80% less time. To measure what your users wait for, mark it:

```python
from headroom import progress


async def handle(request):
    with progress("request"):
        ...
```

## How it works

1. It records **one** run: when each task used the CPU, when it waited, and who it waited for (`gather`, `TaskGroup`, `wait`, locks, queues, threads).
2. It plays that recording again on a simulated event loop, with one function shorter. The rest keeps its order: one task at a time on the CPU, and nobody continues before what they were waiting for.

[Coz](https://github.com/plasma-umass/coz) made this question popular ("causal profiling") by slowing down everything else in a live program. It does not support Python or JavaScript. Replaying a recording is less general but needs one run, so the page can answer any question instantly.

## Is the prediction right?

`python evals/run.py` takes ten small programs, predicts 78 speedups, then really makes each function faster and measures.

| | Mean error | Worst error |
|---|---:|---:|
| headroom | **0.5 points** | 10 points |
| Reading "50% of the time is here" from a profiler | 29 points | 75 points |

75 of 78 predictions are within 3 points. For the average time of one request (15 predictions) the mean error is 2.9 points and the worst is 14.

The bad ones have one cause: when a network answer arrives while the loop is busy, Python cannot see when it really arrived, so headroom assumes the middle of the busy period. If the CPU work gets much faster, that guess shows.

I wrote the programs. They are small, and most of their waits are `asyncio.sleep`; only one uses real sockets.

## Limits

- Python and asyncio only. CPU-heavy threads that compete for the GIL are not simulated.
- It assumes that a faster function does the same work: a cache that makes one call faster and another unnecessary is not predicted.
- Other event loops (uvloop) are not supported.
- The recording grows with the number of awaits. Record seconds, not hours.
