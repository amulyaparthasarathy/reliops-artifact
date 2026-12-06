"""Reuse a completed archived-source admission replay only with identical inputs.

The new candidate still traverses the complete production gate. This avoids
repeating the unchanged historical milestone while correcting local preparation.
"""
import json
from pathlib import Path
from m12_plan import bound,need,digest,ROOT
from production_preactivation import save


def replay(plan,old,history,output):
    reference=plan['m2_recovery'].get('verified_historical_replay')
    if reference is None:
        from m2_doc_history import replay as original
        return original(plan['m2_doc']['historical_source'],history['anchors']['plan'],output)
    receipt=json.loads(bound(reference).read_bytes())
    need(receipt['version']=='m2-doc-recovery-historical-replay-v1'
         and receipt['source']==plan['m2_doc']['historical_source']
         and receipt['plan']==history['anchors']['plan'] and receipt['inventory']==history['anchors']['inventory']
         and receipt['reader']=={'path':str(ROOT/'scripts/p5/m2_doc_history.py'),
                                'sha256':digest((ROOT/'scripts/p5/m2_doc_history.py').read_bytes())}
         and receipt['execution']=='actual archived source and runtime; network disabled',
         'historical replay input/reader substituted')
    from m2_doc_history import verify_sources
    verify_sources(receipt['source'],old)
    inventory=json.loads(bound(receipt['inventory']).read_bytes())
    need(inventory['stage_retired'] is True and inventory['admitted_cells']==12,
         'historical replay requires the original retired cohort inventory')
    for name,item in inventory['files'].items():
        file=Path(name)
        need(file.is_absolute() and not file.is_symlink() and file.stat().st_size==item['bytes']
             and digest(file.read_bytes())==item['sha256'],'historical replay evidence changed')
    actual=json.loads(bound(receipt['result']).read_bytes())
    need(actual['admission']==json.loads(bound(history['anchors']['admission']).read_bytes()),
         'historical replay admission differs')
    # The source qualification which produced this result may itself have failed
    # later. Only its completed historical replay is reused, never its candidate.
    bound(receipt['command_log'])
    save(output,actual)
    return actual
