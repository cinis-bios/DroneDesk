"""Several tools for one request, run as a bounded plan: "найди мой последний документ по маркетингу, открой его и
напомни мне завтра закончить".

A plan is a short list of steps (at most MAX_STEPS). A step may take a value from an earlier step's `Result.data`
(`uses={"path": (0, "path")}`), which makes it depend on that step. Steps that depend on nothing still to run and only
read (Access.READ) may run side by side; everything else runs in order. The first failure stops the plan. A step whose
result offers several choices (`data["choices"]`) pauses the plan with a question, and the answer resumes it. There is no
recursion: a step cannot add steps.

The plan never asks for permission itself. The caller checks `needs_confirmation` for every step before running it, and
asks once for the whole plan.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from ..tools.base import Access, Registry, Result

log = logging.getLogger("dronedesk.plan")

MAX_STEPS = 6
MAX_PARALLEL = 3


@dataclass
class Step:
    tool: str
    params: dict[str, Any] = field(default_factory=dict)
    uses: dict[str, tuple[int, str]] = field(default_factory=dict)  # param -> (earlier step, key in its data)
    optional: bool = False  # its failure is said but does not stop the plan (searching two places at once)


@dataclass
class Choice:
    """The plan stopped at a step with several possible answers: ask, then `resume(index)`."""
    question: str
    options: list[str]
    resume: Callable[[int], "PlanResult"]


@dataclass
class PlanResult:
    ok: bool
    results: list[Result]
    choice: Choice | None = None

    @property
    def say(self) -> str:
        if self.choice is not None:
            return self.choice.question
        done = [r.say for r in self.results if r.ok and r.say]
        if not self.ok:
            if not done:
                return " ".join(dict.fromkeys(r.say for r in self.results if r.say)).strip()
            failed = next((r for r in reversed(self.results) if not r.ok), None)
            return " ".join(done + ([failed.say] if failed else [])).strip()
        return " ".join(done).strip()  # an optional step that failed is not said when another one found something


class PlanError(ValueError):
    pass


def check(steps: list[Step]) -> None:
    """Refuses a plan that is too long or that refers forward or to a missing step."""
    if not steps:
        raise PlanError("empty plan")
    if len(steps) > MAX_STEPS:
        raise PlanError(f"more than {MAX_STEPS} steps")
    for index, step in enumerate(steps):
        for _param, (source, _key) in step.uses.items():
            if not 0 <= source < index:
                raise PlanError(f"step {index} uses step {source}")


class Executor:
    def __init__(self, registry: Registry) -> None:
        self.registry = registry

    def run(self, steps: list[Step], cancel: threading.Event | None = None, start: int = 0,
            results: list[Result] | None = None) -> PlanResult:
        check(steps)
        cancel = cancel or threading.Event()
        results = list(results or [])
        index = start
        while index < len(steps):
            if cancel.is_set():
                return PlanResult(False, results + [Result.fail("Отменено.")])
            batch = self._batch(steps, index)
            outcomes = self._run_batch([(i, steps[i]) for i in batch], results, cancel)
            for i, result in zip(batch, outcomes):
                results.append(result)
                if not result.ok and not steps[i].optional:
                    return PlanResult(False, results)
                choices = (result.data or {}).get("choices")
                if choices and i + 1 < len(steps) and any(src == i for s in steps[i + 1:] for src, _ in s.uses.values()):
                    return PlanResult(True, results, self._choice(steps, i, results, cancel))
            index = batch[-1] + 1
        return PlanResult(any(r.ok for r in results), results)

    def _batch(self, steps: list[Step], index: int) -> list[int]:
        """The steps from `index` that may run together: read-only ones that need nothing from each other."""
        batch = [index]
        if not self._reads(steps[index]):
            return batch
        for j in range(index + 1, min(len(steps), index + MAX_PARALLEL)):
            if not self._reads(steps[j]) or any(src >= index for src, _ in steps[j].uses.values()):
                break
            batch.append(j)
        return batch

    def _reads(self, step: Step) -> bool:
        tool = self.registry.get(step.tool)
        return tool is not None and tool.access is Access.READ

    def _params(self, step: Step, results: list[Result]) -> dict[str, Any] | Result:
        params = dict(step.params)
        for name, (source, key) in step.uses.items():
            data = results[source].data or {}
            if key not in data:
                return Result.fail("Не хватило данных от предыдущего шага.", f"step needs {key!r}")
            params[name] = data[key]
        return params

    def _run_batch(self, batch: list[tuple[int, Step]], results: list[Result], cancel: threading.Event) -> list[Result]:
        prepared = [(i, s, self._params(s, results)) for i, s in batch]
        if len(prepared) == 1:
            _i, step, params = prepared[0]
            return [params if isinstance(params, Result) else self.registry.execute(step.tool, params, cancel)]
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
            futures = [pool.submit(self.registry.execute, s.tool, p, cancel) if not isinstance(p, Result) else None
                       for _i, s, p in prepared]
            return [f.result() if f is not None else p for f, (_i, _s, p) in zip(futures, prepared)]  # type: ignore[misc]

    def _choice(self, steps: list[Step], index: int, results: list[Result], cancel: threading.Event) -> Choice:
        """Pause after step `index`; the answer replaces that step's data with the chosen option and the plan goes on."""
        result = results[index]
        before = list(results[:index])  # later steps refer to steps by position, so these stay where they are
        choices = list((result.data or {})["choices"])
        labels = [str(c.get("label", c)) if isinstance(c, dict) else str(c) for c in choices]

        def resume(picked: int) -> PlanResult:
            if not 0 <= picked < len(choices):
                return PlanResult(False, before + [Result.fail("Такого варианта нет.")])
            chosen = choices[picked]
            data = {k: v for k, v in (result.data or {}).items() if k != "choices"}
            data.update(chosen if isinstance(chosen, dict) else {"value": chosen})
            return self.run(steps, cancel, index + 1, before + [Result(True, "", result.detail, data)])

        return Choice(result.say or "Какой именно?", labels, resume)
