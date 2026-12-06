"""Explicit request selection; no inference from model-produced content."""
HISTORICAL = 'm2-six-condition-v1'
DOCUMENTED = 'm2-doc-six-condition-v1'
PROFILES = (HISTORICAL, DOCUMENTED)


def protocol(profile):
    if profile == HISTORICAL:
        from . import m2_protocol
        return m2_protocol
    if profile == DOCUMENTED:
        from . import m2_doc_protocol
        return m2_doc_protocol
    raise ValueError('unknown M2 request profile')


def transcript(profile):
    module = protocol(profile)
    return module.M2DocTranscript if profile == DOCUMENTED else module.M2Transcript
