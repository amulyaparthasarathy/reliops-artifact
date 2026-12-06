"""Replay only pinned file acquisition and the application Kubernetes API, not installation."""

import json
import os
from pathlib import Path
import shutil
import uuid

import application


class ApplicationTransport:
    def __init__(self, repo, root):
        self.fixture = repo / 'infra/socialnetwork'
        self.root = root
        self.bundle = Path(os.environ['PORTABLE_PUBLIC_INPUTS'])
        self.receipt = json.loads((self.bundle / 'identities.json').read_bytes())
        self.rows = {}
        self.acquisition = []
        self.invoke = application.invoke

    def __call__(self, argv, deadline, *, env=None, body=None):
        if argv[:2] == ['bash', str(self.fixture / 'install-helm.sh')]:
            output = Path(argv[2])
            assert output.is_relative_to(self.root)
            output.mkdir()
            helm = output / 'helm'
            shutil.copy2(self.bundle / 'helm', helm)
            assert application.sha(helm) == self.receipt['helm_sha256']
            self.acquisition.append('helm')
            return ''
        if argv[:2] == ['bash', str(self.fixture / 'prepare.sh')]:
            upstream, render = map(Path, argv[2:])
            assert all(path.is_relative_to(self.root) for path in (upstream, render))
            lock = json.loads((self.fixture / 'source.lock.json').read_bytes())
            chart = upstream / lock['chart_path']
            shutil.copytree(self.bundle / 'chart', chart)
            assert application.chart_digest(chart) == self.receipt['chart_sha256']
            render.mkdir()
            rendered = render / 'rendered.yaml'
            rendered.write_text(self.invoke([env['P2_HELM'], 'template', 'reliops-dev', str(chart),
                '--namespace', application.NAMESPACE, '--kube-version', '1.36.5', '-f', str(self.fixture / 'values.yaml')],
                deadline, env=env))
            assert application.sha(rendered) == self.receipt['rendered_sha256']
            self.invoke([env['P2_PYTHON'], str(self.fixture / 'check-render.py'), str(rendered),
                        str(self.fixture / 'images.lock.json'), str(self.fixture / 'probe.yaml')], deadline, env=env)
            self.acquisition.append('chart')
            return ''
        assert argv[:4] == ['kubectl', '--kubeconfig', str(self.root / 'kubeconfig'), '--request-timeout=30s']
        args = argv[4:]
        namespace = None
        if args[0] in ('--namespace', '-n'):
            namespace, args = args[1], args[2:]
            assert namespace == application.NAMESPACE
        if args == ['get', 'namespace', application.NAMESPACE, '-o', 'json']:
            return json.dumps(self.rows['namespace/' + application.NAMESPACE])
        if args == ['get', 'deployments,services,configmaps', '-o', 'json']:
            assert namespace == application.NAMESPACE
            return json.dumps({'items': [row for row in self.rows.values() if row['kind'] != 'Namespace']})
        if args[:2] == ['get', 'deployments']:
            assert namespace and args[2] == '-l' and args[3].startswith(application.OWNER + '=')
            return json.dumps({'items': [row for row in self.rows.values() if row['kind'] == 'Deployment'
                and row['metadata']['labels'][application.OWNER] == args[3].split('=', 1)[1]]})
        if args[0] == 'get' and args[2:] == ['--ignore-not-found', '-o', 'json']:
            return json.dumps(self.rows[args[1]]) if args[1] in self.rows else ''
        assert args == ['create', '-f', '-', '-o', 'json']
        row = json.loads(body)
        kind, meta = row['kind'], row['metadata']
        ref = kind.lower() + '/' + meta['name']
        assert ref not in self.rows and (kind == 'Namespace') == (namespace is None)
        meta.update(uid=str(uuid.uuid4()), resourceVersion='1', generation=1)
        if namespace:
            meta['namespace'] = namespace
        if kind == 'Deployment':
            row['spec'].setdefault('replicas', 1)
            row['status'] = dict(availableReplicas=1, updatedReplicas=1, observedGeneration=1)
        self.rows[ref] = row
        return json.dumps(row)
