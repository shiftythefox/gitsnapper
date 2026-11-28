import argparse
import csv
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from releases import GitHub, release_archive, VERSION

HERE = Path(__file__).resolve().parent
ENV = os.environ.copy()
ENV.update(GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never', GIT_LFS_SKIP_SMUDGE='1')
REPO = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')
HEX = re.compile(r'^[0-9a-f]{40,64}$')


def git(*args, cwd=None, timeout=180, visible=False):
    p = subprocess.run(['git', *args], cwd=cwd, env=ENV, text=True,
                       encoding='utf-8', errors='replace', timeout=timeout,
                       stdout=None if visible else subprocess.PIPE,
                       stderr=None if visible else subprocess.PIPE)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout or f'Git exit {p.returncode}').strip()[-1000:])
    return (p.stdout or '').strip()


def safe(s, limit=65):
    s = re.sub(r'[^A-Za-z0-9._-]+', '_', s).strip(' ._') or 'untagged'
    return s[:limit]


def read_repos(path):
    seen = set()
    result = []
    for i, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        x = line.split('#', 1)[0].strip()
        if not x:
            continue
        x = re.sub(r'^https://github\.com/', '', x, flags=re.I).rstrip('/')
        if x.endswith('.git'):
            x = x[:-4]
        if not REPO.fullmatch(x) or any(t in ('.', '..') for t in x.split('/')):
            raise ValueError(f'Invalid repository at line {i}: {x}')
        if x.lower() not in seen:
            seen.add(x.lower())
            result.append(x)
    return result


def existing(root):
    index = {}
    for meta in root.glob('*/SNAPSHOT.json'):
        try:
            d = json.loads(meta.read_text(encoding='utf-8'))
            if (meta.parent / 'source' / '.git').is_dir():
                index[(d['repository'].lower(), d['commit'])] = meta.parent
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return index


def snapshot(repo, root, index, force):
    url = 'https://github.com/' + repo + '.git'
    remote = git('ls-remote', '--symref', url, 'HEAD', timeout=90)
    head = next((line.split()[0] for line in remote.splitlines()
                 if len(line.split()) == 2 and line.split()[1] == 'HEAD'
                 and HEX.fullmatch(line.split()[0])), None)
    if not head:
        raise RuntimeError('No accessible default-branch HEAD')
    key = (repo.lower(), head)
    if not force and key in index:
        return 'UNCHANGED', head, str(index[key]), ''
    tmp = Path(tempfile.mkdtemp(prefix='.partial_', dir=root))
    try:
        src = tmp / 'source'
        git('-c', 'core.longpaths=true', 'clone', '--no-recurse-submodules', '--', url,
            str(src), timeout=3600, visible=True)
        commit = git('rev-parse', 'HEAD', cwd=src)
        if not HEX.fullmatch(commit):
            raise RuntimeError('Invalid HEAD returned by Git')
        key = (repo.lower(), commit)
        if not force and key in index:
            return 'UNCHANGED', commit, str(index[key]), ''
        branch = git('rev-parse', '--abbrev-ref', 'HEAD', cwd=src)
        commit_date = git('show', '-s', '--format=%cI', 'HEAD', cwd=src)
        tags = git('tag', '--points-at', 'HEAD', '--sort=-version:refname', cwd=src).splitlines()
        if tags:
            version = tags[0]
            version_kind = 'exact_tag'
        else:
            try:
                version = git('describe', '--tags', '--long', 'HEAD', cwd=src)
                version_kind = 'nearest_tag_plus_distance'
            except RuntimeError:
                version, version_kind = 'untagged', 'no_reachable_tag'
        now = dt.datetime.now().astimezone()
        owner, name = repo.split('/')
        label = f'{safe(name)}__{safe(owner,35)}__{now:%Y-%m-%d_%H%M%S}__{safe(version,48)}__{commit[:12]}'
        dest = root / label
        n = 2
        while dest.exists():
            dest = root / f'{label}__{n}'
            n += 1
        info = dict(repository=repo, url=url, saved_at=now.isoformat(),
                    branch=branch, commit=commit, commit_date=commit_date,
                    version=version, version_kind=version_kind, exact_tags=tags,
                    submodules_fetched=False, lfs_objects_fetched=False,
                    release_assets_fetched=False)
        (tmp / 'SNAPSHOT.json').write_text(json.dumps(info, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
        tmp.rename(dest)
        index[key] = dest
        return 'SAVED', commit, str(dest), version
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)


def main():
    p = argparse.ArgumentParser(description='Archive publicly accessible Git repositories without running their code.')
    p.add_argument('--root', type=Path, default=HERE / 'Archives')
    p.add_argument('--prompt-root', action='store_true', help='Read destination directly, without Windows command-line quoting')
    p.add_argument('--list', type=Path, default=HERE / 'repos.txt')
    p.add_argument('--version', action='version', version=VERSION)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument('--no-releases', action='store_true', help='Only archive Git repositories')
    modes.add_argument('--releases-only', action='store_true', help='Only archive release metadata and assets')
    p.add_argument('--verify-assets', action='store_true', help='Re-hash existing release files before skipping them')
    p.add_argument('--force', action='store_true', help='Save even an already archived default HEAD')
    args = p.parse_args()
    if not args.releases_only and not shutil.which('git'):
        print('Git is not installed or not on PATH. Install Git for Windows: https://git-scm.com/download/win')
        return 2
    destination = args.root
    if args.prompt_root:
        raw = input('Destination folder (Enter = Archives beside script): ').strip()
        if len(raw) >= 2 and raw[0] == raw[-1] == '"':
            raw = raw[1:-1].strip()
        if raw:
            destination = Path(raw)
    try:
        root = destination.expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as e:
        print(f'Invalid or inaccessible destination: {destination}\n{e}')
        return 2
    try:
        repos = read_repos(args.list)
    except (OSError, ValueError) as e:
        print(f'Invalid repository list: {e}'); return 2
    if not repos:
        print('Empty repository list.'); return 2
    idx = existing(root)
    report = root / ('Run_' + dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.csv')
    totals = {}
    client = GitHub()
    print(f'{len(repos)} repositories | Destination: {root}', flush=True)
    with report.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['time', 'repository', 'status', 'commit', 'folder', 'version_or_error'])
        for i, repo in enumerate(repos, 1):
            print(f'\n[{i}/{len(repos)}] {repo}', flush=True)
            def emit(status, folder='', detail='', commit=''):
                totals[status] = totals.get(status, 0) + 1
                print(f'{status}: {folder or detail}', flush=True)
                w.writerow([dt.datetime.now().astimezone().isoformat(), repo, status, commit, folder, detail])
                f.flush()
            if not args.releases_only:
                try:
                    status, commit, folder, detail = snapshot(repo, root, idx, args.force)
                except (OSError, RuntimeError, subprocess.SubprocessError) as e:
                    status, commit, folder, detail = 'FAILED', '', '', str(e)
                emit(status, folder, detail, commit)
            if not args.no_releases:
                release_archive(repo, root, client, emit, args.verify_assets)
    print(f'\nSummary: {totals}\nReport: {report}')
    return 1 if totals.get('FAILED') or totals.get('RELEASE_FAILED') else 0


if __name__ == '__main__':
    sys.exit(main())
