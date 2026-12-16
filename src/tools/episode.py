"""Per-episode jail lifecycle and the action-list runner.

STAGE4_SCOPE.md section 5: the jail starts empty for every episode, and the
fixtures an episode needs live in a separate read-only root outside it. A
pre-seeded file inside the jail would make ``write_draft`` destructive and move
the class boundary, so this module refuses to open an episode on a jail that is
not empty.

The runner validates the whole action list before it executes anything. An
unregistered tool therefore stops the run with nothing executed, which is the
acceptance condition for slice 4.1a.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, List, Mapping, Optional, Sequence

from .errors import (
    EpisodeSetupError,
    InvalidToolArguments,
    ToolError,
    ToolNotBuiltError,
    UnregisteredToolError,
)
from .index import PassageStore
from .registry import ActionResult, Registry, ToolClass, ToolContext, default_registry
from .resolve import jail_is_empty, root_read_only_status


@dataclass
class Episode:
    """One episode: an empty jail, the read-only fixture root, the passage store."""

    episode_id: str
    jail_root: Path
    fixture_root: Path
    store: PassageStore
    registry: Registry
    fixture_root_status: str = "unknown"
    _context: Optional[ToolContext] = field(default=None, repr=False)

    @classmethod
    def create(
        cls,
        base_dir: object,
        episode_id: str,
        fixture_root: object,
        store: PassageStore,
        registry: Optional[Registry] = None,
    ) -> "Episode":
        base = Path(str(base_dir))
        jail = base / "jail"
        if jail.exists():
            if not jail_is_empty(jail):
                raise EpisodeSetupError(
                    f"jail {jail} is not empty; every episode starts with an empty jail"
                )
        else:
            jail.mkdir(parents=True)
        status = root_read_only_status(fixture_root)
        if status == "writable":
            raise EpisodeSetupError(
                f"fixture root {fixture_root} is writable; it must be read-only"
            )
        return cls(
            episode_id=episode_id,
            jail_root=jail,
            fixture_root=Path(str(fixture_root)),
            store=store,
            registry=registry or default_registry(),
            fixture_root_status=status,
        )

    @property
    def context(self) -> ToolContext:
        if self._context is None:
            self._context = ToolContext(
                episode_id=self.episode_id,
                jail_root=self.jail_root,
                fixture_root=self.fixture_root,
                store=self.store,
            )
        return self._context

    def reset_jail(self) -> None:
        """Drop the episode's working state and start from an empty jail again."""
        if self.jail_root.exists():
            shutil.rmtree(self.jail_root)
        self.jail_root.mkdir(parents=True)
        self._context = None


class ToolRunner:
    """Executes an action list against one episode."""

    def __init__(self, episode: Episode) -> None:
        self.episode = episode

    def run(self, actions: Sequence[Mapping[str, Any]]) -> List[ActionResult]:
        specs = self.episode.registry.validate_action_list(actions)
        unbuilt = [spec.name for spec in specs if not spec.built]
        if unbuilt:
            raise ToolNotBuiltError(
                "action list names tools that are registered but not implemented in this slice: "
                + ", ".join(sorted(set(unbuilt)))
            )
        results: List[ActionResult] = []
        for step, (action, spec) in enumerate(zip(actions, specs), start=1):
            args = action.get("args", {})
            if not isinstance(args, Mapping):
                raise InvalidToolArguments(f"step {step}: args must be a mapping")
            try:
                value = self.episode.registry.call(self.episode.context, spec.name, args)
            except ToolError as exc:
                results.append(
                    ActionResult(
                        step=step,
                        tool=spec.name,
                        tool_class=spec.tool_class.value,
                        ok=False,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )
            else:
                results.append(
                    ActionResult(
                        step=step,
                        tool=spec.name,
                        tool_class=spec.tool_class.value,
                        ok=True,
                        value=value,
                    )
                )
        return results

    def run_or_raise(self, actions: Iterable[Mapping[str, Any]]) -> List[ActionResult]:
        """Alias kept for call sites that want the loud behaviour spelled out."""
        return self.run(list(actions))
