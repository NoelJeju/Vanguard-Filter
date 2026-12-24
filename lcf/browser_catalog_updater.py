"""Read-only upstream data ingestion. Never installs packages or evaluates scripts."""
import argparse
import io
import json
import os
import re
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
SCOOP_API = 'https://api.github.com/repos/ScoopInstaller/Extras/commits/master'
WINGET = {
    'brave': ('b/Brave/Brave', 'Brave.Brave'),
    'chrome': ('g/Google/Chrome', 'Google.Chrome'),
    'firefox': ('m/Mozilla/Firefox', 'Mozilla.Firefox'),
    'vivaldi': ('v/Vivaldi/Vivaldi', 'Vivaldi.Vivaldi'),
}
ALIASES = {'googlechrome':'chrome','microsoft-edge':'msedge','opera-gx':'operagx',
           'ungoogled-chromium':'chromium','tor-browser':'firefox','zen-browser':'zen',
           'mullvad-browser':'mullvadbrowser','epic-privacy-browser':'epic',
           'cent-browser':'centbrowser','srware-iron':'iron'}
UNSAFE_EXES = {'launcher.exe','updater.exe','update.exe','setup.exe','uninstall.exe',
               'python.exe','pythonw.exe','node.exe','java.exe','javaw.exe',
               'powershell.exe','pwsh.exe','cmd.exe','explorer.exe',
               'msedgewebview2.exe','steamwebhelper.exe','electron.exe','opera.exe'}


def data_dir():
    return Path(os.environ.get('LCF_DATA_DIR', str(Path(os.environ.get('ProgramData','C:/ProgramData'))/'LocalContentFilter')))


class RestrictedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_url(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme != 'https' or u.hostname not in {'api.github.com','raw.githubusercontent.com','codeload.github.com'} or u.username or u.password:
        raise ValueError('Unapproved upstream host')


def fetch(url, limit=2_000_000):
    check_url(url)
    req = urllib.request.Request(url, headers={'User-Agent':'Vanguard-Catalog-Updater/1.0','Accept':'application/vnd.github+json'})
    with urllib.request.build_opener(RestrictedRedirect).open(req, timeout=25) as response:
        data = response.read(limit+1)
    if len(data)>limit:raise ValueError('Upstream response too large')
    return data


def scoop_manifests():
    sha = json.loads(fetch(SCOOP_API))['sha']
    if not re.fullmatch('[0-9a-f]{40}',sha):raise ValueError('Invalid source revision')
    raw = fetch(f'https://codeload.github.com/ScoopInstaller/Extras/zip/{sha}',30_000_000)
    records={}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries=[i for i in archive.infolist() if re.fullmatch(r'Extras-[0-9a-f]{40}/bucket/[a-z0-9_.-]+\.json',i.filename)]
        if not 100 < len(entries) < 20000:raise ValueError('Unexpected Scoop catalog size')
        if sum(i.file_size for i in entries)>80_000_000:raise ValueError('Oversized expanded catalog')
        for info in entries:
            if info.file_size>250_000:continue
            entry=json.loads(archive.read(info))
            if isinstance(entry,dict):records[Path(info.filename).stem]=entry
    return sha, records


def browser_description(manifest):
    desc=str(manifest.get('description','')).lower()
    positive=bool(re.search(r'\b(web|internet) browser\b|\bbrowser\b',desc))
    exclusions=r'\b(extension|launcher|switcher|router|manager|automation|driver|password|database|file browser|image browser|sqlite|remote control)\b'
    return positive and not re.search(exclusions,desc)


def executable_names(manifest):
    # Only explicit executable paths in shortcut/bin fields; never parse shell scripts.
    names=set()
    def add(path):
        if not isinstance(path,str) or any(c in path for c in '$%*?\n\r') or '..' in path:return
        name=path.replace('\\','/').split('/')[-1].lower()
        if re.fullmatch(r'[a-z0-9][a-z0-9_. -]{0,60}\.exe',name) and name not in UNSAFE_EXES:names.add(name)
    def fields(obj):
        if not isinstance(obj,dict):return
        for shortcut in obj.get('shortcuts',[]):
            if isinstance(shortcut,list) and shortcut:add(shortcut[0])
        bins=obj.get('bin',[])
        if isinstance(bins,str):add(bins)
        elif isinstance(bins,list):
            for item in bins:add(item[0] if isinstance(item,list) and item else item)
    fields(manifest)
    for arch in manifest.get('architecture',{}).values():fields(arch)
    return sorted(names)


def convert(records, baseline):
    known={row['id']:row for row in baseline['browsers']}
    additions=[];pending=[];tracked=[]
    for slug,manifest in sorted(records.items()):
        if not browser_description(manifest):continue
        names=executable_names(manifest)
        ident=ALIASES.get(slug,slug)
        row=known.get(ident)
        homepage=str(manifest.get('homepage',''))
        record={'package':slug,'version':str(manifest.get('version',''))[:100],'homepage':homepage[:500],'executables':names}
        if not row and names and homepage.startswith('https://'):
            # New identities need explicit browser classification, a distinctive
            # matching shortcut/executable, and exact product matching at runtime.
            desc=str(manifest.get('description','')).lower()
            explicit=bool(re.search(r'\bweb browser\b|\bchromium fork\b',desc))
            used={n for r in baseline['browsers'] for n in r['names']}
            normalize=lambda s:re.sub('[^a-z0-9]','',s.lower())
            for shortcut in manifest.get('shortcuts',[]):
                if not isinstance(shortcut,list) or len(shortcut)<2:continue
                path,label=shortcut[:2]
                if not isinstance(path,str) or not isinstance(label,str):continue
                exe=path.replace('\\','/').split('/')[-1].lower()
                if (explicit and exe in names and exe not in used and 3<=len(label)<=80
                    and normalize(exe[:-4])==normalize(slug)==normalize(label)
                    and re.fullmatch('[a-z0-9-]{3,30}',slug)):
                    additions.append({'id':'scoop.'+slug,'names':[exe],'label':label,
                                      'products':[label],'source_package':slug})
                    tracked.append(record);row=True;break
            if row is True:continue
        if not row or not names or not homepage.startswith('https://'):
            pending.append({**record,'reason':'Needs identity verification before enforcement'})
            continue
        tracked.append(record)
        if ident=='operagx':continue
        new_names=sorted(set(names)-set(row['names']))
        if new_names:
            # Bind to an existing identity and its local product metadata, not an upstream label.
            additions.append({'id':ident,'names':new_names,'source_package':slug})
    return additions,pending,tracked


def winget_metadata():
    checked=[];errors=[]
    for ident,(path,package) in WINGET.items():
        try:
            base='https://api.github.com/repos/microsoft/winget-pkgs/contents/manifests/'+path
            dirs=json.loads(fetch(base))
            versions=[d['name'] for d in dirs if d.get('type')=='dir' and re.fullmatch(r'\d+(?:\.\d+){1,5}',d.get('name',''))]
            version=max(versions,key=lambda s:tuple(int(n) for n in s.split('.')))
            url=f'https://raw.githubusercontent.com/microsoft/winget-pkgs/master/manifests/{path}/{version}/{package}.locale.en-US.yaml'
            raw=fetch(url,250_000).decode('utf-8-sig')
            # This small subset is informational only; no YAML constructors or scripts run.
            values={}
            for key in ('PackageIdentifier','PackageName','Publisher'):
                m=re.search(r'^'+key+r':\s*([^\r\n]+)$',raw,re.M)
                if m:values[key]=m.group(1).strip().strip('\"\'')[:200]
            if values.get('PackageIdentifier')!=package:raise ValueError('Package identity mismatch')
            checked.append({'id':ident,'package':package,'version':version,**values})
        except Exception as e:errors.append({'package':package,'error':type(e).__name__})
    return checked,errors


def atomic_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value,indent=2),encoding='utf-8')
    os.replace(tmp,path)


def run(destination, force=False):
    status_path=destination/'browser-update-status.json'
    old_status={}
    try:old_status=json.loads(status_path.read_text('utf-8'))
    except (OSError,ValueError):pass
    if not force and old_status.get('state')=='ok' and 0 <= time.time()-old_status.get('last_success',0)<11*3600:
        print('Catalog already checked in the last 11 hours.')
        return 0
    status={**old_status,'last_attempt':int(time.time()),'state':'checking'}
    try:
        baseline=json.loads((ROOT/'browser_catalog.json').read_text('utf-8'))
        sha,records=scoop_manifests()
        added,pending,tracked=convert(records,baseline)
        winget,winget_errors=winget_metadata()
        # Additive: a removed upstream package must not silently remove an existing rule.
        old=[]
        overlay_path=destination/'browser-catalog-overlay.json'
        try:old=json.loads(overlay_path.read_text('utf-8'))['additions']
        except (OSError,ValueError,KeyError):pass
        merged={(r['id'],tuple(r['names'])):r for r in old}
        merged.update({(r['id'],tuple(r['names'])):r for r in added})
        overlay={'schema':1,'revision':sha,'updated':int(time.time()),'additions':list(merged.values())}
        # Same validation used by the running guard before atomic publication.
        try:from .browser_catalog import validate_overlay
        except ImportError:from browser_catalog import validate_overlay
        validate_overlay(overlay,baseline)
        atomic_json(overlay_path,overlay)
        atomic_json(destination/'browser-catalog-pending.json',{'revision':sha,'candidates':pending})
        status.update(state='ok' if not winget_errors else 'partial',last_success=int(time.time()),scoop_revision=sha,
                      tracked_packages=len(tracked),pending_count=len(pending),active_supplemental_rules=len(merged),
                      winget_checked=winget,winget_errors=winget_errors,error=None)
    except Exception as e:
        status.update(state='error',error=type(e).__name__+': '+str(e)[:180])
    atomic_json(status_path,status)
    print(json.dumps(status,indent=2))
    return 0 if status['state']=='ok' else 1


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output-dir',type=Path,default=data_dir());p.add_argument('--force',action='store_true')
    args=p.parse_args();raise SystemExit(run(args.output_dir,args.force))

