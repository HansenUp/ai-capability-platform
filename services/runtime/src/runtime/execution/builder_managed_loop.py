"""Server-owned managed Builder tool contract; the Console Turn is the ledger.

This module grants no permission and creates no Run/state machine. Its validated
calls are executed by the human-scoped adapter, never the development tool stub.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator

from runtime.execution.builder_declarative_intent import Intent

PROTOCOL = 'managed-builder-tool-contract-v1'
MAX_STEPS = 8
MAX_NATIVE_CALLS = 6
MAX_TOTAL_TOKENS = 32768
MAX_WALL_SECONDS = 900
MAX_OBSERVATION_BYTES = 16384


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Empty(Strict):
    pass


class ToolQuery(Strict):
    query: str = Field(min_length=1, max_length=1000)

    @field_validator('query')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('nonblank query required')
        return value


class RagQuery(ToolQuery):
    query: str = Field(min_length=1, max_length=2000)


class Proposal(Strict):
    intent: Intent


class Read(Strict):
    name: Literal['read_current_draft']
    arguments: Empty


class Tools(Strict):
    name: Literal['discover_tools']
    arguments: ToolQuery


class Models(Strict):
    name: Literal['discover_models']
    arguments: Empty


class Rag(Strict):
    name: Literal['discover_rag']
    arguments: RagQuery


class Propose(Strict):
    name: Literal['propose_intent']
    arguments: Proposal


class Call(RootModel[Annotated[Read | Tools | Models | Rag | Propose, Field(discriminator='name')]]):
    pass


def check_call(value: dict) -> dict:
    """No actor/target overrides, confirmation, publication or recursion tools."""
    return Call.model_validate(value).model_dump(mode='json')


def tool_definitions() -> list[dict]:
    definitions = [
        ('read_current_draft', 'Read the currently delegated draft, without saving.', Empty),
        ('discover_tools', 'Observe current authorized tool matches; observation is not permission.', ToolQuery),
        ('discover_models', 'Observe verified local target model profiles, without executing.', Empty),
        ('discover_rag', 'Observe current authorized document templates, without indexing or generating.', RagQuery),
        ('propose_intent', 'Compile explicit semantic fields into a draft candidate; never save or confirm.', Proposal),
    ]
    return [{'name': name, 'description': description, 'input_schema': model.model_json_schema()}
            for name, description, model in definitions]


class LoopLimit(ValueError):
    code = 'BUILDER_MANAGED_BUDGET_EXCEEDED'


def wall_seconds() -> int:
    value = os.getenv('BUILDER_MANAGED_MAX_WALL_SECONDS', str(MAX_WALL_SECONDS))
    if not value.isascii() or not value.isdigit() or not 120 <= int(value) <= 1800:
        raise LoopLimit('Managed Builder wall budget configuration invalid')
    return int(value)


@dataclass
class Budget:
    """One in-flight Turn's budget, not a resumable or independent ledger.

    Caller freezes limits in its Turn and never restarts inference after an
    unknown result. Every dispatched native call counts, even if it fails.
    """
    started: float = field(default_factory=time.monotonic)
    steps: int = 0
    native_calls: int = 0
    tokens: int = 0
    native_limit: int = MAX_NATIVE_CALLS

    def __post_init__(self) -> None:
        if type(self.native_limit) is not int or self.native_limit not in {6, 8}:
            raise LoopLimit('Managed Builder native call limit configuration invalid')

    def check(self) -> None:
        if type(self.native_limit) is not int or self.native_limit not in {6, 8}:
            raise LoopLimit('Managed Builder native call limit configuration invalid')
        if (time.monotonic() - self.started >= wall_seconds() or self.steps > MAX_STEPS
                or self.native_calls > self.native_limit or self.tokens > MAX_TOTAL_TOKENS):
            raise LoopLimit('Managed Builder budget exhausted; read the original turn')

    def start_native(self) -> None:
        self.native_calls += 1
        self.check()

    def add_usage(self, input_tokens: int, output_tokens: int) -> None:
        if any(type(value) is not int or not 0 <= value <= 1000000 for value in (input_tokens, output_tokens)):
            raise LoopLimit('Managed Builder usage unavailable; no automatic retry')
        self.tokens += input_tokens + output_tokens
        self.check()

    def start_tool(self, value: dict, *, validator=None) -> dict:
        call = check_call(value) if validator is None else validator(value)
        self.steps += 1
        self.check()
        return call


def bounded_observation(value: dict) -> dict:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    if len(encoded.encode('utf-8')) > MAX_OBSERVATION_BYTES:
        raise LoopLimit('Managed Builder observation exceeds budget')
    return json.loads(encoded)
