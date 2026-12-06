"""Private source validation and byte-exact memory delivery.

Source provenance and causal assignment labels stay in trusted storage. Only
the separately reviewed UTF-8 incident narrative can enter a model request.
"""
import hashlib
from pathlib import Path

CONDITIONS = ('A', 'B', 'C+', 'C-', 'D+', 'D-')
MAX_MEMORY_BYTES = 4096


def checked_bytes(reference):
    path = Path(reference['path'])
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError('memory artifact path')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != reference['sha256']:
        raise ValueError('memory artifact changed')
    return data


def memory_bytes(reference):
    data = checked_bytes(reference)
    if not 1 <= len(data) <= MAX_MEMORY_BYTES:
        raise ValueError('memory byte bound')
    text = data.decode('utf-8', errors='strict')
    if '\x00' in text:
        raise ValueError('memory contains NUL')
    return data


def assigned_memory(assignments, target, condition):
    """Return the exact reviewed bytes, never serialize the private assignment."""
    if condition not in CONDITIONS:
        raise ValueError('unknown condition')
    if condition in ('A', 'B'):
        return b''
    relation = 'applicable' if condition.endswith('+') else 'look_alike'
    matches = [a for a in assignments if a['target_id'] == target and a['relation'] == relation]
    if len(matches) != 1:
        raise ValueError('missing or ambiguous causal assignment')
    assignment = matches[0]
    if assignment.get('causal_review_passed') is not True or not assignment.get('rationale'):
        raise ValueError('causal review missing')
    return memory_bytes(assignment['memory'])


def validate_pairing(assignments, targets):
    if len(targets) != 2 or len(set(targets)) != 2 or len(assignments) != 4:
        raise ValueError('two targets and four assignments required')
    if {a['target_id'] for a in assignments} != set(targets):
        raise ValueError('assignment target scope')
    result = {}
    for target in targets:
        delivered = {c: assigned_memory(assignments, target, c) for c in CONDITIONS}
        if delivered['C+'] != delivered['D+'] or delivered['C-'] != delivered['D-']:
            raise ValueError('paired memory bytes differ')
        if delivered['C+'] == delivered['C-']:
            raise ValueError('two causal memories required')
        result[target] = {c: {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
                          for c, data in delivered.items()}
    return result
