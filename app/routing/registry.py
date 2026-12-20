from collections.abc import Mapping

from app.api.schemas import ChatRequest
from app.core.config import RouteRule
from app.core.errors import GatewayError, forbidden
from app.providers.base import Provider


def supports(rule: RouteRule, request: ChatRequest) -> bool:
    return (
        not request.stream
        and request.max_tokens <= rule.max_tokens
        and (rule.multi_turn or len(request.messages) == 1)
        and (rule.system_messages or all(m.role != "system" for m in request.messages))
    )


class Registry:
    """Rules point directly at adapters. Never follow another alias's fallback list."""

    def __init__(self, providers: Mapping[str, Provider], rules: Mapping[str, RouteRule]) -> None:
        self.providers = providers
        self.rules = {alias: RouteRule(primary=alias) for alias in providers}
        for alias, rule in rules.items():
            targets = (rule.primary, *rule.fallbacks)
            if any(target not in providers for target in targets):
                raise ValueError("Routing requires a configured provider for every target.")
            if (
                alias in {*providers, "fake-chat", "openai-chat", "ollama-chat"}
                and alias != rule.primary
            ):
                raise ValueError("Cannot redirect a built-in alias.")
            if len(set(targets)) != len(targets):
                raise ValueError("Duplicate route target.")
            self.rules[alias] = rule

    def authorized(self, alias: str, allowed: frozenset[str]) -> bool:
        return alias in allowed and alias in self.rules and self.rules[alias].primary in allowed

    def resolve(self, request: ChatRequest, allowed: frozenset[str]) -> tuple[Provider, ...]:
        if not self.authorized(request.model, allowed):
            raise forbidden()
        rule = self.rules[request.model]
        if not supports(rule, request) or not supports(self.rules[rule.primary], request):
            raise GatewayError(400, "unsupported_capability", "Unsupported model settings.")
        return (
            self.providers[rule.primary],
            *(
                self.providers[target]
                for target in rule.fallbacks
                if target in allowed and supports(self.rules[target], request)
            ),
        )
