"""Assemble the graph's Dependencies from settings. Used by the CLI, the webhook server
and the benchmark, so every entry point wires the agent the same way."""

import os
from dataclasses import dataclass

from app.agents.llm_diagnosis import make_llm_diagnoser
from app.agents.model import AnthropicModel, ModelClient
from app.agents.patcher import make_patcher
from app.agents.rule_diagnosis import rule_based_diagnose
from app.github.client import GitHubClient, make_diff_fetcher, make_log_fetcher
from app.github.publish import make_publisher
from app.orchestration.graph import Dependencies
from app.policy.config import DEFAULT_MODEL
from app.sandbox.validate import make_validator
from app.storage.audit import AuditLog


@dataclass
class Settings:
    use_llm: bool = False   # False: the rule-based diagnosis (the baseline)
    fix: bool = False       # True: real patch generation and validation
    publish: bool = False   # True: real draft pull requests (after approval)
    model_name: str = DEFAULT_MODEL
    github_token: str | None = None
    anthropic_api_key: str | None = None

    @classmethod
    def from_env(cls, **overrides) -> "Settings":
        settings = cls(
            github_token=os.environ.get("GITHUB_TOKEN"),
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY"),
            model_name=os.environ.get("RECOVERY_MODEL", DEFAULT_MODEL),
        )
        for key, value in overrides.items():
            setattr(settings, key, value)
        return settings


class SettingsError(Exception):
    pass


def make_model(settings: Settings) -> ModelClient | None:
    if not settings.use_llm:
        return None
    if not settings.anthropic_api_key:
        raise SettingsError("set ANTHROPIC_API_KEY to use the LLM (or use --model rules)")
    return AnthropicModel(settings.anthropic_api_key, settings.model_name)


def build_dependencies(
    settings: Settings, audit: AuditLog | None = None, model: ModelClient | None = None
) -> Dependencies:
    if not settings.github_token:
        raise SettingsError("set GITHUB_TOKEN, for example: export GITHUB_TOKEN=$(gh auth token)")
    if settings.publish and not settings.fix:
        raise SettingsError("publishing needs a validated fix: add --fix")
    client = GitHubClient(settings.github_token)
    model = model or make_model(settings)
    deps = Dependencies(
        fetch_log=make_log_fetcher(client),
        fetch_diff=make_diff_fetcher(client),
        diagnose=make_llm_diagnoser(model) if model else rule_based_diagnose,
        audit=audit,
    )
    if settings.fix:
        deps.generate_patch = make_patcher(model)
        deps.validate_patch = make_validator()
    if settings.publish:
        deps.publish = make_publisher(client)
    return deps
