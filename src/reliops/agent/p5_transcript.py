"""Offline shared-A context preparation. Not enabled by any live launcher.

The original direct request, instructions, full native history and decision
semantics remain unchanged. A separate bounded accounting/launcher bridge is
required before this transcript may be used in an evaluated model episode.
"""
from .transcript import Transcript
from reliops.gateway.p5_context import context
from reliops.gateway.contract import encode, digest

PROFILE='p6-openai-a-p5-candidate-v1'


class SharedTranscript(Transcript):
    def __init__(self,episode_id,catalog,ledger, *, profile=PROFILE):
        super().__init__(episode_id,catalog,ledger,direct=True)
        public=context(catalog)
        self.history[0]['content']+='\nCommon fixture and tool contract:\n'+encode(public).decode()
        self.profile=profile
        ledger.append('shared_context',profile=profile,common_context_sha256=public['sha256'],
                      initial_user_sha256=digest(self.history[0]),catalog_sha256=digest(catalog))


class SharedATranscript(SharedTranscript):
    """Executable bridge profile; identical context and original direct instructions."""
    def __init__(self, episode_id, catalog, ledger):
        from .shared_a_policy import PROFILE as SHARED
        super().__init__(episode_id, catalog, ledger, profile=SHARED)
