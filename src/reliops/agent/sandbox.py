"""Three-role staging boundary; provider networking is fixed application code."""
from reliops.gateway.sandbox import command as gateway_command
from .credentials import inspect_path


def command(runtime, role, *, credential=None, mounts=(), module=None, profile='p6-openrouter-a-v2'):
    if role == "gateway":
        if credential is not None:
            raise ValueError("gateway_provider_credential_forbidden")
        return gateway_command(runtime, "gateway", module or "reliops.gateway.server", mounts)
    if role not in ("actor", "provider") or mounts:
        raise ValueError("role_mount_contract")
    if role == "actor":
        if credential is not None:
            raise ValueError("actor_credential_forbidden")
        return gateway_command(runtime, "client", module or "reliops.agent.actor")
    if credential is None:
        raise ValueError("designated_provider_file_required")
    if profile not in ('p6-openrouter-a-v2','p6-openai-a-v3','p6-openai-a-p5-v1','p7-no-memory-v1','m2-six-condition-v1','m2-doc-six-condition-v1'):
        raise ValueError('provider_profile_forbidden')
    path = inspect_path(credential)  # stat only; relay never reads the value
    args = gateway_command(runtime, "gateway", module or ('reliops.agent.m2_worker' if profile in ('m2-six-condition-v1','m2-doc-six-condition-v1') else 'reliops.agent.p7_worker' if profile=='p7-no-memory-v1' else 'reliops.agent.worker'))
    position = args.index("/runtime/bin/python3")
    args[position:position] = ["--dir", "/credential", "--chmod", "0700", "/credential",
                               "--ro-bind", str(path), "/credential/openai.env" if profile in ('p6-openai-a-v3','p6-openai-a-p5-v1','p7-no-memory-v1','m2-six-condition-v1','m2-doc-six-condition-v1') else "/credential/course.env",
                               "--setenv", "LITELLM_MODE", "PRODUCTION",
                               "--setenv", "LITELLM_LOCAL_MODEL_COST_MAP", "True",
                               "--setenv", "DO_NOT_TRACK", "1", "--setenv", "HF_HUB_OFFLINE", "1"]
    return args
