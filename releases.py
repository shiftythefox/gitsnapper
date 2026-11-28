"""Incremental archive of public GitHub release metadata and uploaded assets."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request

API = 'https://api.github.com'
VERSION = '1.1.0'


def now():
    return dt.datetime.now().astimezone().isoformat()


def slug(value, limit=70):
    value = re.sub(r'[^A-Za-z0-9._-]+', '_', str(value)).strip(' .')[:limit].rstrip(' .') or 'item'
    if value.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}:
        value = '_' + value
    return value


def asset_filename(value):
    name = slug(value, 120)
    return 'file__'+name if name.lower() == 'asset.json' else name

def stamp(value):
    return slug(value or 'unknown-date', 30).replace(':','-')


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def atomic_text(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='', dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(data)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urllib.parse.urlsplit(newurl)
        if dest.scheme != 'https':
            raise RuntimeError('Refusing non-HTTPS redirect')
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and dest.netloc.lower() != urllib.parse.urlsplit(req.full_url).netloc.lower():
            new.remove_header('Authorization')
        return new


class GitHub:
    def __init__(self):
        self.token = os.environ.get('GITHUB_TOKEN') or os.environ.get('GH_TOKEN')
        self.remaining = None
        self.reset = None
        self.blocked = None
        self.opener = urllib.request.build_opener(HTTPSRedirect())

    def pages(self, endpoint):
        url = API + endpoint + '?per_page=100'
        visited = set()
        while url:
            if self.blocked:
                raise RuntimeError(self.blocked)
            if url in visited or urllib.parse.urlsplit(url).netloc != 'api.github.com':
                raise RuntimeError('Invalid GitHub pagination link')
            visited.add(url)
            headers = {'User-Agent':'GitSnapshot/'+VERSION,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'}
            if self.token:
                headers['Authorization'] = 'Bearer '+self.token
            try:
                with self.opener.open(urllib.request.Request(url,headers=headers),timeout=60) as response:
                    self.remaining = response.headers.get('X-RateLimit-Remaining')
                    self.reset = response.headers.get('X-RateLimit-Reset')
                    link = response.headers.get('Link','')
                    data = json.load(response)
            except urllib.error.HTTPError as e:
                if e.code == 429 or (e.code == 403 and e.headers.get('X-RateLimit-Remaining') == '0'):
                    self.blocked = 'GitHub API rate limit reached; retry later or supply GITHUB_TOKEN.'
                    raise RuntimeError(self.blocked) from e
                raise RuntimeError(f'GitHub API HTTP {e.code}: {endpoint}') from e
            if not isinstance(data,list):
                raise RuntimeError('Unexpected GitHub API response')
            yield from data
            m = re.search(r'<([^>]+)>\s*;\s*rel="next"',link)
            url = m.group(1) if m else None

    def download(self, asset, target):
        url = asset['browser_download_url']
        u = urllib.parse.urlsplit(url)
        if u.scheme != 'https' or u.netloc.lower() != 'github.com':
            raise RuntimeError('Unexpected public release download URL')
        digest = asset.get('digest') or ''
        expected = digest[7:].lower() if re.fullmatch(r'sha256:[0-9a-fA-F]{64}',digest) else None
        size = int(asset['size'])
        h = hashlib.sha256()
        count = 0
        with tempfile.NamedTemporaryFile(dir=target.parent,prefix='.asset_',suffix='.part',delete=False) as f:
            tmp = Path(f.name)
            try:
                # Public downloads: deliberately do not send API credentials.
                with self.opener.open(urllib.request.Request(url,headers={'User-Agent':'GitSnapshot/'+VERSION}),timeout=120) as r:
                    if urllib.parse.urlsplit(r.geturl()).scheme != 'https':
                        raise RuntimeError('Non-HTTPS asset redirect')
                    while True:
                        chunk = r.read(1024*1024)
                        if not chunk: break
                        f.write(chunk); h.update(chunk); count += len(chunk)
                        if count > size: raise RuntimeError('Download exceeds advertised size')
                if count != size: raise RuntimeError(f'Size mismatch: {count} != {size}')
                if expected and h.hexdigest() != expected: raise RuntimeError('GitHub SHA-256 digest mismatch')
                f.close()
                if target.exists(): raise RuntimeError('Refusing to overwrite an existing asset')
                tmp.rename(target)
                return h.hexdigest()
            finally:
                f.close()
                tmp.unlink(missing_ok=True)


def fingerprint(asset):
    return hashlib.sha256(json.dumps([asset.get(k) for k in ('id','name','size','updated_at','digest')],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def release_archive(repo, root, client, emit, verify=False):
    owner, name = repo.split('/')
    repo_root = root / 'Releases' / (slug(owner,39)+'__'+slug(name,65))
    counts = {'RELEASE_SAVED':0,'RELEASE_UNCHANGED':0,'ASSET_SAVED':0,'ASSET_UNCHANGED':0,'RELEASE_FAILED':0}
    def log(status, path='', detail=''):
        counts[status] += 1
        emit(status,str(path),detail)
    try:
        releases = list(client.pages('/repos/'+repo+'/releases'))
    except (OSError,ValueError,RuntimeError) as e:
        log('RELEASE_FAILED',detail=str(e)); return counts
    print(f'  Releases: {len(releases)}',flush=True)
    for rel in releases:
        try:
            if rel.get('draft'): continue
            rid = int(rel['id'])
            folder = repo_root / f"{slug(rel.get('tag_name','untagged'),48)}__{stamp(rel.get('published_at') or rel.get('created_at'))}__r{rid}"
            # Keep original release folder if the publisher renames a tag.
            if repo_root.exists():
                prior = sorted(repo_root.glob(f'*__r{rid}'))
                if prior: folder = prior[0]
            folder.mkdir(parents=True,exist_ok=True)
            assets = list(client.pages(f'/repos/{repo}/releases/{rid}/assets'))
            metadata = dict(rel,assets=assets)
            # Ignore volatile download counters when deciding if metadata changed.
            stable = dict(rel, assets=[{k:v for k,v in a.items() if k != 'download_count'} for a in assets])
            canonical = json.dumps(metadata,sort_keys=True,ensure_ascii=False,indent=2)+'\n'
            meta_hash = hashlib.sha256(json.dumps(stable,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
            meta = folder / 'metadata' / (meta_hash+'.json')
            if not meta.exists():
                atomic_text(meta,canonical)
                atomic_text(meta.with_suffix('.md'),rel.get('body') or '')
                log('RELEASE_SAVED',folder,rel.get('tag_name',''))
            else: log('RELEASE_UNCHANGED',folder,rel.get('tag_name',''))
            for asset in assets:
                try:
                    if asset.get('state','uploaded') != 'uploaded': continue
                    aid = int(asset['id']); fp = fingerprint(asset)
                    asset_dir = folder / 'assets' / f'a{aid}__{fp[:16]}'
                    asset_dir.mkdir(parents=True,exist_ok=True)
                    target = asset_dir / asset_filename(asset['name'])
                    sidecar = asset_dir / 'ASSET.json'
                    found = False
                    for candidate in [asset_dir, *sorted(asset_dir.parent.glob(f'{asset_dir.name}__retry*'))]:
                        old_file = candidate / target.name
                        old_meta = candidate / 'ASSET.json'
                        if not old_file.is_file() or not old_meta.is_file(): continue
                        try:
                            old = json.loads(old_meta.read_text(encoding='utf-8'))
                            if old.get('fingerprint') == fp and old_file.stat().st_size == int(asset['size']) and re.fullmatch('[a-f0-9]{64}',old.get('sha256','')) and (not verify or sha256(old_file)==old['sha256']):
                                log('ASSET_UNCHANGED',old_file,old['sha256']); found=True; break
                        except (OSError,ValueError,TypeError): continue
                    if found: continue
                    # Preserve damaged, unverified, or interrupted previous files.
                    if target.exists() or sidecar.exists():
                        n=2
                        while (asset_dir.parent / f'{asset_dir.name}__retry{n}').exists():
                            n+=1
                        asset_dir = asset_dir.parent / f'{asset_dir.name}__retry{n}'
                        asset_dir.mkdir()
                        target=asset_dir / asset_filename(asset['name']); sidecar=asset_dir/'ASSET.json'
                    print(f"    Downloading {asset['name']} ({asset['size']} bytes)",flush=True)
                    h=client.download(asset,target)
                    atomic_text(sidecar,json.dumps(dict(asset=asset,fingerprint=fp,filename=target.name,sha256=h,saved_at=now()),ensure_ascii=False,indent=2)+'\n')
                    log('ASSET_SAVED',target,h)
                except (OSError,ValueError,RuntimeError,KeyError,TypeError) as e:
                    log('RELEASE_FAILED',folder,f"Asset {asset.get('name','?')}: {e}")
            # Manifest contains all successfully archived historical versions.
            rows=[]
            for sidecar in sorted((folder/'assets').glob('*/ASSET.json')):
                try:
                    d=json.loads(sidecar.read_text(encoding='utf-8')); f=sidecar.parent/d['filename']
                    if f.is_file(): rows.append((d['sha256'],f.relative_to(folder).as_posix()))
                except (OSError,ValueError,KeyError): continue
            atomic_text(folder/'SHA256SUMS.txt',''.join(f'{h}  {p}\n' for h,p in rows))
        except (OSError,ValueError,RuntimeError,KeyError,TypeError) as e:
            log('RELEASE_FAILED',detail=f"Release {rel.get('id','?')}: {e}")
    return counts
