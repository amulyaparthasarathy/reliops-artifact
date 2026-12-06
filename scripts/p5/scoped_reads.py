"""Exact native read forms for the two new finite publication collectors."""
from urllib.parse import urlsplit,parse_qs
import readiness_policy as p


def check(plan,label,args):
    sub=plan['subscription_id'];forms={'account':['az','account','show'],
        'user':['az','ad','signed-in-user','show'],
        'aks-before':['az','aks','show','--subscription',sub,'-g',p.GROUPS[0],'-n',p.CLUSTER]}
    for group,prefix in zip(p.GROUPS,('', 'node-')):
        forms[prefix+'rg']=['az','group','show','--subscription',sub,'-n',group]
        forms[prefix+'resources']=['az','resource','list','--subscription',sub,'-g',group]
        forms[prefix+'locks']=['az','lock','list','--subscription',sub,'-g',group]
    for name,cmd in [('vmss',['vmss','list']),('lb',['network','lb','list']),('public-ip',['network','public-ip','list'])]:
        forms[name]=['az',*cmd,'--subscription',sub,'-g',p.GROUPS[1]]
    rows=[x for values in plan['resource_inventory'].values() for x in values]
    nsgs=sorted(x['id'] for x in rows if x['type'].lower()=='microsoft.network/networksecuritygroups')
    for i,rid in enumerate(nsgs):forms['nsg-'+str(i)]=['az','network','nsg','show','--ids',rid]
    if label in forms:p.need(args==forms[label],'publication read differs from scoped form');return
    p.need(args[:5]==['az','rest','--method','get','--url'] and len(args)==6,'publication REST read form')
    url=args[-1];u=urlsplit(url);q=parse_qs(u.query)
    p.need(u.scheme=='https' and u.netloc=='management.azure.com' and not u.fragment,'publication REST endpoint')
    if label.startswith(('activity-','node-activity-')):
        group=p.GROUPS[1] if label.startswith('node-') else p.GROUPS[0]
        import re
        match=re.fullmatch(r"eventTimestamp ge '([^']+)' and eventTimestamp le '([^']+)' and resourceGroupName eq '([^']+)'",q.get('$filter',[''])[0])
        p.need(match is not None,'publication Activity Log filter')
        start,end,target=match.groups()
        if 'shared_a' in plan or 'm12' in plan:
            from reliops.agent.shared_a_calendar import history
            history(plan.get('m12',plan.get('shared_a',{}))['calendar'],p.epoch(start),p.epoch(end))
        else:p.need(0<p.epoch(end)-p.epoch(start)<=10*86400,'publication Activity Log scope/window')
        p.need(target==group and p.epoch(start)==plan['prospective']['history_start'] and
               u.path==f'/subscriptions/{sub}/providers/Microsoft.Insights/eventtypes/management/values' and
               q.get('api-version')==['2015-04-01'] and set(q)<= {'api-version','$filter','$skiptoken','$skipToken'},
               'publication Activity Log scope/window')
    else:
        vm,=[x['id'] for x in rows if x['type'].lower()=='microsoft.compute/virtualmachinescalesets']
        options={'children-page-':('virtualMachines','2025-04-01'),'nics-page-':('networkInterfaces','2018-10-01')}
        matches=[v for k,v in options.items() if label.startswith(k)]
        p.need(len(matches)==1,'unrecognized publication read label')
        suffix,api=matches[0]
        p.need(u.path==vm+'/'+suffix and q.get('api-version')==[api] and
               set(q)<= {'api-version','$skiptoken','$skipToken'},'publication child read scope')
