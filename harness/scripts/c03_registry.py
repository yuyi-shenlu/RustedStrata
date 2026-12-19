"""Immutable local Python/std-library entrant bundles and explicit dependency provenance."""
import argparse
import ast
import json
import os
import shutil
import sys
from pathlib import Path
from b09_common import ROOT, atomic, fingerprint, load, local, now, safe_name, sha

REGISTRY = ROOT / 'experiments/c-registry'


def inventory(folder):
    result = {}
    for p in sorted(Path(folder).rglob('*')):
        if p.is_symlink() or (getattr(p.lstat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('reparse_or_symlink_dependency_forbidden')
        if p.is_file():
            if p.suffix == '.pyc' or '__pycache__' in p.parts or '.git' in p.parts:
                raise ValueError('submit_clean_source_bundle_without_caches_or_git')
            result[p.relative_to(folder).as_posix()] = sha(p)
    return result


def runtime_files():
    prefix = Path(sys.base_prefix)
    files = [p for p in prefix.iterdir() if p.is_file() and p.suffix.lower() in ['.exe', '.dll', '.zip']]
    files += [p for p in (prefix / 'DLLs').rglob('*') if p.is_file()]
    files += [p for p in (prefix / 'Lib').rglob('*.py') if 'site-packages' not in p.parts]
    return {str(p): sha(p) for p in files}


def check_imports(source):
    local_names = {p.stem for p in source.glob('*.py')} | {p.name for p in source.iterdir() if p.is_dir()}
    missing = set()
    for path in source.rglob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 else []
            for name in names:
                if name and name.split('.')[0] not in sys.stdlib_module_names | local_names:
                    missing.add(name.split('.')[0])
    if missing:
        raise ValueError('vendor_or_declare_import_dependencies:' + ','.join(sorted(missing)))


def register(agent_id, version, source, entry, parent=None, known_issues=None, registry=REGISTRY):
    agent_id, version = safe_name(agent_id), safe_name(version)
    source = Path(source).resolve()
    entry_path = (source / entry).resolve()
    entry_path.relative_to(source)
    if entry_path.suffix != '.py' or not entry_path.is_file():
        raise ValueError('python_entry_required')
    files = inventory(source)
    check_imports(source)
    if parent:
        validate(parent)
    dest = local(Path(registry) / agent_id / version)
    dest.mkdir(parents=True, exist_ok=False)
    bundle = dest / 'bundle'
    shutil.copytree(source, bundle)
    if files != inventory(bundle) or files != inventory(source):
        raise ValueError('source_changed_during_registration')
    runtime = runtime_files()
    full_digest = fingerprint(files)
    code_files = {p: h for p, h in files.items() if p.endswith('.py')}
    doc = {'schema': 'pc115-agent-version/1', 'agentId': agent_id, 'version': version,
           'submittedAt': now(), 'entry': entry_path.relative_to(source).as_posix(), 'frozen': True,
           'parent': str(Path(parent).resolve().relative_to(ROOT)) if parent else None,
           'fullSourceSHA256': fingerprint(code_files), 'bundleSHA256': full_digest, 'filesSHA256': files,
           'dependenciesSHA256': {p: h for p, h in files.items() if not p.endswith('.py')},
           'runtime': {'pythonVersion': sys.version, 'executable': sys.executable, 'filesSHA256': runtime,
                       'SHA256': fingerprint(runtime), 'scope': 'Python executable/DLLs/stdlib; external packages must be vendored in bundle'},
           'knownIssues': known_issues or [], 'testRecords': 'append-only records/ outside immutable manifest',
           'dependencyContract': 'all runtime-read strategy/config/data files must be in bundle; dynamic undeclared access is outside trusted-local contract; not OS isolation'}
    atomic(dest / 'version.json', doc)
    atomic(dest / 'freeze.json', {'versionSHA256': sha(dest / 'version.json'), 'bundleSHA256': full_digest})
    for p in bundle.rglob('*'):
        if p.is_file():
            p.chmod(0o444)
    return dest


def validate(version_path, verify_runtime=True):
    path = local(version_path)
    doc = load(path / 'version.json')
    freeze = load(path / 'freeze.json')
    if not doc['frozen'] or sha(path / 'version.json') != freeze['versionSHA256']:
        raise ValueError('version_manifest_changed')
    files = inventory(path / 'bundle')
    if files != doc['filesSHA256'] or fingerprint(files) != doc['bundleSHA256'] or doc['bundleSHA256'] != freeze['bundleSHA256']:
        raise ValueError('frozen_bundle_changed')
    if verify_runtime:
        for p, h in doc['runtime']['filesSHA256'].items():
            if sha(p) != h:
                raise ValueError('frozen_runtime_changed:' + p)
    return doc


def entrant(version_path, entrant_id):
    path = local(version_path)
    doc = validate(path)
    return {'id': safe_name(entrant_id), 'version': doc['version'],
            'script': (path / 'bundle' / doc['entry']).relative_to(ROOT).as_posix(),
            'sourceDir': (path / 'bundle').relative_to(ROOT).as_posix(),
            'registeredVersion': path.relative_to(ROOT).as_posix(), 'versionSHA256': sha(path / 'version.json'),
            'bundleSHA256': doc['bundleSHA256']}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('command', choices=['register', 'verify', 'list'])
    p.add_argument('--agent-id')
    p.add_argument('--version')
    p.add_argument('--source')
    p.add_argument('--entry', default='main.py')
    p.add_argument('--parent')
    p.add_argument('--path')
    p.add_argument('--known-issue', action='append', default=[])
    a = p.parse_args()
    if a.command == 'register':
        path = register(a.agent_id, a.version, a.source, a.entry, a.parent, a.known_issue)
        result = {'registered': str(path), 'versionSHA256': sha(path / 'version.json')}
    elif a.command == 'verify':
        d = validate(a.path)
        result = {'valid': True, 'agentId': d['agentId'], 'version': d['version'], 'bundleSHA256': d['bundleSHA256']}
    else:
        result = [{'agentId': load(p)['agentId'], 'version': load(p)['version'], 'path': str(p.parent)} for p in REGISTRY.glob('*/*/version.json')]
    print(json.dumps(result))


if __name__ == '__main__':
    main()
