"""Opt-in private Docker and Hermes inventory. Never export raw configurations."""
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from .graph import ingest, name, project as project_graph

STATE = Path.home() / '.local/state/atlas'
STATUS = ['healthy', 'running', 'unknown', 'exited', 'unhealthy']


def node(key, kind, status='configured'):
    return dict(id=key, label=key.split(':', 1)[1], kind=kind, status=status)


def project(rows):
    nodes, members = {}, set()
    for row in rows:
        p, s = row['project'], row['service']
        key = f'svc:{name(p)}/{name(s)}' if p and s else 'container:' + name(row['name'])
        status = row['status'] if row['status'] in STATUS else 'unknown'
        if key not in nodes or STATUS.index(status) > STATUS.index(nodes[key]['status']):
            nodes[key] = node(key, 'service', status)
        for network in row['networks']:
            net = 'net:' + name(network)
            nodes[net] = node(net, 'network', 'running')
            members.add((key, net))
    return list(nodes.values()), [dict(source=a, target=b, kind='member') for a, b in sorted(members)]


def docker_rows():
    fmt = '{{.Names}}|{{.Label "com.docker.compose.project"}}|{{.Label "com.docker.compose.service"}}|{{.Networks}}|{{.Status}}'
    raw = subprocess.check_output(['docker', 'ps', '--format', fmt], text=True, timeout=20)
    for line in raw.splitlines():
        container, p, s, nets, state = line.split('|')
        status = 'running' if state.startswith('Up') else 'unknown'
        if '(unhealthy)' in state or 'Restarting' in state:
            status = 'unhealthy'
        elif '(healthy)' in state:
            status = 'healthy'
        elif '(Paused)' in state or 'starting' in state:
            status = 'unknown'
        yield dict(name=container, project=p, service=s, networks=nets.split(',') if nets else [], status=status)


def declarations(key, files):
    import yaml
    # Only simple service declarations; never evaluate Compose interpolation or includes.
    class Loader(yaml.SafeLoader):
        pass

    class Override(list):
        pass

    def override(loader, item):
        if isinstance(item, yaml.SequenceNode):
            return Override(loader.construct_sequence(item))
        if isinstance(item, yaml.MappingNode):
            return Override(loader.construct_mapping(item))
        raise ValueError('unsupported scalar override')

    Loader.add_constructor('!override', override)
    services = {}
    for file in files:
        config = yaml.load(Path(file).read_text(), Loader=Loader)
        if 'include' in config:
            raise ValueError('unsupported include')
        for service, spec in config['services'].items():
            if 'extends' in spec:
                raise ValueError('unsupported extends')
            deps = spec.get('depends_on', [])
            if isinstance(deps, Override):
                services[service] = {'depends_on': []}
            if not isinstance(deps, (dict, list)):
                raise ValueError('invalid dependencies')
            services.setdefault(service, {'depends_on': []})['depends_on'].extend(deps)
    return project_graph('compose', key, {'services': services})


def sync(state=STATE, hermes=None):
    import yaml
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    projects = json.loads((state / 'projects.json').read_text())
    rows = list(docker_rows())
    runtime, edges = project(rows)
    nodes = {n['id']: n for n in runtime}
    warnings = []
    for key in sorted({r['project'] for r in rows if r['project']}):
        try:
            graph = declarations(key, projects[key])
        except (KeyError, OSError, ValueError, TypeError, yaml.YAMLError):
            warnings.append(f'Declarations unavailable: {name(key)}')
            continue
        for ref in graph['nodes']:
            nodes.setdefault(ref, node(ref, 'service'))
        edges.extend(dict(source=a, target=b, kind='depends') for a, b in graph['edges'])
    if hermes:
        configs = {'default': hermes / 'config.yaml'}
        configs.update({f.parent.name: f for f in sorted(hermes.glob('profiles/*/config.yaml'))})
        for profile, file in configs.items():
            agent = 'agent:' + name(profile)
            nodes[agent] = node(agent, 'agent')
            try:
                servers = yaml.safe_load(file.read_text()).get('mcp_servers') or {}
                for server, spec in servers.items():
                    if not isinstance(spec, dict) or spec.get('enabled') is False or spec.get('disabled'):
                        continue
                    tool = 'tool:' + name(server)
                    nodes[tool] = node(tool, 'tool')
                    edges.append(dict(source=agent, target=tool, kind='depends'))
            except (AttributeError, OSError, ValueError, yaml.YAMLError):
                warnings.append(f'Incomplete tool inventory: {agent}')
        jobs = hermes / 'cron/jobs.json'
        if jobs.is_file():
            for job in json.loads(jobs.read_text())['jobs']:
                if not job.get('enabled') or job.get('no_agent') or job.get('state') != 'scheduled':
                    continue
                ref = 'job:' + name(job['id'])
                owner = 'agent:' + name(job.get('profile') or 'default')
                if owner in nodes:
                    nodes[ref] = node(ref, 'job')
                    edges.append(dict(source=ref, target=owner, kind='depends'))
    data = dict(updated=datetime.now(timezone.utc).isoformat(), warnings=warnings,
                nodes=[nodes[k] for k in sorted(nodes)], edges=edges)
    with NamedTemporaryFile('w', dir=state, delete=False) as tmp:
        json.dump(data, tmp)
    try:
        ingest(state / 'context.sqlite', 'snapshot', 'local', data)
        Path(tmp.name).replace(state / 'graph.json')
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return data
