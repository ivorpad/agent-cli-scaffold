"""A cap on how much damage one command can do.

The failure this exists to prevent is not an agent going rogue, it is an agent
being confidently wrong about a quantity, once, in a command that spends money
or deletes things. So the limit is set outside the model's reach (flag, env,
config) and enforced inside the tool.

Two properties matter more than the arithmetic:

It fails closed. With a cap set and no readable total, the command refuses. An
unknown amount is not a small amount.

It cannot be forgotten. A command decorated `@costly` that returns without
consulting the guard raises. That is a bug in the CLI, caught by its own test
suite, rather than a review comment someone waves through.
"""

from __future__ import annotations

import os

from pydantic import BaseModel, Field, PrivateAttr

from .errors import RefusedError


class Guard(BaseModel):
    """A resolved limit, and where it came from."""

    limit: float | None = Field(default=None, ge=0)
    unit: str = ""
    source: str = "unset"

    _consulted: bool = PrivateAttr(default=False)

    @classmethod
    def resolve(
        cls,
        *,
        flag: float | None = None,
        env_var: str | None = None,
        config: float | None = None,
        unit: str = "",
    ) -> Guard:
        """flag > env > config. Explicit beats ambient, ambient beats stored."""
        if flag is not None:
            return cls(limit=flag, unit=unit, source="--max-cost")
        if env_var and (raw := os.environ.get(env_var)):
            try:
                return cls(limit=float(raw), unit=unit, source=env_var)
            except ValueError as exc:
                raise RefusedError(
                    f"{env_var}={raw!r} is not a number; refusing rather than "
                    f"running uncapped",
                    remedy=f"set {env_var} to a number, or unset it",
                ) from exc
        if config is not None:
            return cls(limit=config, unit=unit, source="config")
        return cls(limit=None, unit=unit, source="unset")

    @property
    def active(self) -> bool:
        return self.limit is not None

    @property
    def consulted(self) -> bool:
        return self._consulted

    def amount(self, value: float) -> str:
        """Format a quantity in this guard's unit. Give `unit` unspaced: 'EUR'."""
        return f"{value:g} {self.unit}".rstrip()

    def describe(self) -> str:
        if not self.active:
            return "no limit set"
        return f"{self.amount(self.limit)} (from {self.source})"

    def check(self, amount: float | None, what: str = "this operation") -> None:
        """Allow the operation, or raise `RefusedError`.

        `amount=None` means "I could not work out the total". With a cap set
        that is a refusal, not a pass.
        """
        self._consulted = True
        if not self.active:
            return
        if amount is None:
            raise RefusedError(
                f"cannot determine the total for {what}, and a limit of "
                f"{self.describe()} is set; refusing to proceed blind",
                remedy="establish the total first, or clear the limit deliberately",
            )
        if amount > self.limit:
            raise RefusedError(
                f"{what} would be {self.amount(amount)}, over the limit of "
                f"{self.describe()}; refusing",
                remedy=(
                    f"reduce the request below {self.amount(self.limit)}, or raise "
                    f"the limit deliberately"
                ),
            )

    def waive(self, why: str) -> None:
        """Record that a costly command deliberately needs no check.

        Rare, and it should look deliberate in a diff, so `why` is required and
        stays in the source.
        """
        if not why:
            raise ValueError("waive() needs a reason")
        self._consulted = True


class GuardNotConsulted(RuntimeError):
    """A costly command finished without checking its limit. That is a CLI bug."""
