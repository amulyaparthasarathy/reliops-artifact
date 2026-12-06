"""Nonsecret development profiles. Resolution never imports an SDK or reads env."""
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from reliops.gateway.contract import decode, digest, encode


class Record(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)


class Model(Record):
    origin: str | None
    family: str | None
    wire_id: str | None
    revision: str | None = None
    sdk_route: str | None
    accepted_returned_ids: list[str]


class Provider(Record):
    host: Literal['openai', 'openrouter', 'tinker', 'gemini', 'bedrock']
    upstream: str | None
    endpoint: str | None
    region: str | None
    credential_ref: str
    credential_path: str | None
    auth: Literal['bearer', 'x-api-key', 'explicit-aws-context']
    routing: dict


class Capability(Record):
    name: str
    supported: bool | None
    evidence: Literal['unknown', 'documented', 'historical-contract', 'synthetic']
    source: str


class Limits(Record):
    output_tokens: int = Field(gt=0, le=4096)
    timeout_seconds: int = Field(gt=0, le=45)
    input_bytes: int = Field(gt=0, le=512*1024-1024)
    output_bytes: int = Field(gt=0, le=256*1024)
    retries: Literal[0]
    redirects: Literal[False]
    fallback: Literal[False]


class Accounting(Record):
    source: str | None
    date: str | None
    price_status: Literal['unverified']  # No paid execution in this revision.
    mapping: dict[str, str | None]


class Status(Record):
    configuration: Literal['configured', 'unconfigured']
    adapter: Literal['implemented', 'planned']
    validation: Literal['offline-tested', 'not-established']
    live: Literal['not-established']
    study: Literal['not-admitted']


class Profile(Record):
    id: str = Field(pattern=r'^[a-z0-9][a-z0-9-]{1,79}$')
    version: Literal[1]
    model: Model
    provider: Provider
    protocol: Literal['responses', 'messages', 'chat-completions', 'unselected']
    adapter_version: str
    generation: dict
    limits: Limits
    retention: str
    history: Literal['full-native-profile-bound']
    required: list[str]
    capabilities: list[Capability]
    accounting: Accounting
    status: Status
    missing: list[str]

    @model_validator(mode='after')
    def reviewed_contract(self):
        host = self.provider.host
        endpoints = {
            'openai': ('responses', 'https://api.openai.com/v1/responses', 'OPENAI_API_KEY', 'bearer'),
            'openrouter': ('responses', 'https://openrouter.ai/api/v1/responses', 'OPENROUTER_API_KEY', 'bearer'),
            'tinker': ('messages', 'https://tinker.thinkingmachines.dev/services/tinker-prod/anthropic/api/v1/messages', 'TINKER_API_KEY', 'x-api-key'),
            'gemini': ('chat-completions', 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', 'GEMINI_API_KEY', 'bearer'),
            'bedrock': ('unselected', None, 'AWS_PROFILE', 'explicit-aws-context'),
        }
        if (self.protocol, self.provider.endpoint, self.provider.credential_ref, self.provider.auth) != endpoints[host]:
            raise ValueError('unreviewed_destination_protocol_or_auth')
        if self.adapter_version != {'responses': 'responses-v1', 'messages': 'tinker-messages-v1'}.get(self.protocol, 'planned'):
            raise ValueError('unsupported_adapter')
        names = [c.name for c in self.capabilities]
        if len(names) != len(set(names)) or len(self.required) != len(set(self.required)):
            raise ValueError('ambiguous_capability')
        if any(c.supported is True and c.evidence == 'unknown' for c in self.capabilities):
            raise ValueError('unknown_is_not_supported')
        for value in [self.model.wire_id, *self.model.accepted_returned_ids]:
            if value is not None and (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./:-]{0,255}', value) or '..' in value):
                raise ValueError('invalid_model_identity')
        if self.model.wire_id and self.model.wire_id not in self.model.accepted_returned_ids:
            raise ValueError('requested_identity_not_accepted')
        route = (('openrouter/' if host == 'openrouter' else 'openai/') + self.model.wire_id
                 if self.protocol == 'responses' and self.model.wire_id else None)
        if self.model.sdk_route != route:
            raise ValueError('sdk_route_mismatch')
        if host == 'openrouter':
            from .protocol import ROUTING
            if self.provider.routing != ROUTING or self.provider.upstream != 'OpenAI':
                raise ValueError('strict_router_contract_changed')
        elif self.provider.routing or self.provider.upstream != ('OpenAI' if host == 'openai' else None):
            raise ValueError('routing_not_supported')
        if self.protocol == 'responses':
            from .protocol import SETTINGS
            if self.generation != SETTINGS or self.limits.output_tokens != SETTINGS['max_output_tokens']:
                raise ValueError('responses_settings_not_reviewed')
        elif self.protocol == 'messages':
            # Deliberately reject silently ignored cache_control/budget_tokens.
            if self.generation != {'max_tokens': self.limits.output_tokens, 'stream': False, 'thinking': {'type': 'disabled'}, 'temperature': 1, 'top_p': 1}:
                raise ValueError('messages_settings_not_reviewed')
        elif self.status.configuration != 'unconfigured' or self.generation:
            raise ValueError('adapter_not_implemented')
        if self.status.configuration == 'configured' and (not self.model.wire_id or not self.model.origin or not self.model.family):
            raise ValueError('model_required')
        return self


@dataclass(frozen=True)
class Resolved:
    """Immutable canonical bytes, not a shallow-frozen mutable dictionary."""
    canonical: bytes

    @property
    def profile(self):
        return Profile.model_validate(decode(self.canonical))

    @property
    def sha256(self):
        return digest(self.canonical)

    def inspect(self):
        return {'profile': decode(self.canonical), 'sha256': self.sha256,
                'offline_blockers': self.blockers(), 'paid_dispatch': 'disabled', 'scored_episode': 'disabled'}

    def blockers(self):
        p = self.profile
        issues = []
        if p.status.configuration != 'configured':
            issues.append('model_profile_unconfigured')
        if p.status.adapter != 'implemented':
            issues.append('adapter_not_implemented')
        caps = {c.name: c for c in p.capabilities}
        issues += ['capability:' + n for n in p.required if n not in caps or caps[n].supported is not True]
        return issues

    def require_offline(self):
        if self.blockers():
            raise ValueError('profile_not_ready_for_offline_request')


def resolve(path: str | Path, profile_id: str, *, overrides=None) -> Resolved:
    if overrides:
        raise ValueError('profile_overrides_forbidden')
    document = decode(Path(path).read_bytes())
    if not isinstance(document, dict) or set(document) != {'version', 'profiles'} or document['version'] != 1:
        raise ValueError('invalid_profile_document')
    profiles = [Profile.model_validate(x) for x in document['profiles']]
    ids = [p.id for p in profiles]
    if len(ids) != len(set(ids)):
        raise ValueError('ambiguous_profile')
    matches = [p for p in profiles if p.id == profile_id]
    if len(matches) != 1:
        raise ValueError('unknown_profile')
    return Resolved(encode(matches[0].model_dump()))


def list_profiles(path):
    document = decode(Path(path).read_bytes())
    return [resolve(path, p['id']).inspect() for p in document['profiles']]
