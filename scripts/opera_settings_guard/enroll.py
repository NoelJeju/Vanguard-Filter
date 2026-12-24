"""Enroll locally verified Opera extension settings without reading browsing data."""
import argparse,json,os,subprocess
from pathlib import Path
from opera_settings_guard import inspect_document


def candidates(document,profile):
    settings=document.get('extensions',{}).get('opsettings',{})
    if not isinstance(settings,dict):return []
    found=[]
    for eid,entry in settings.items():
        if not isinstance(entry,dict):continue
        manifest=entry.get('manifest',{})
        path=entry.get('path')
        if not manifest and isinstance(path,str):
            extension=Path(path)
            if not extension.is_absolute():extension=profile/'Extensions'/extension
            try:manifest=json.loads((extension/'manifest.json').read_text(encoding='utf-8'))
            except (OSError,ValueError):continue
        if manifest.get('name') in ('Vanguard Filter','Local Content Filter'):
            found.append(eid)
    return found


def enroll(data_dir):
    roots=[Path(os.environ['APPDATA'])/'Opera Software'/name for name in ('Opera GX Stable','Opera Stable')]
    profiles=[];warnings=[]
    for root in roots:
        if not root.is_dir():continue
        for profile in [root]+[p for p in root.iterdir() if p.is_dir()]:
            p=profile/'Secure Preferences'
            if not p.is_file():continue
            try:
                before=p.stat();document=json.loads(p.read_text(encoding='utf-8'));after=p.stat()
                if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('Settings changed while reading; retry')
                ids=candidates(document,profile)
                if len(ids)!=1:
                    warnings.append(root.name+'/'+profile.name+': no unique Vanguard extension; not enrolled')
                    continue
                state,reason=inspect_document(document,ids[0])
                if state!='protected':raise ValueError(root.name+'/'+profile.name+': '+reason)
                profiles.append({'preferences':str(p),'extension_id':ids[0],'label':root.name+'/'+profile.name})
            except (OSError,ValueError) as e:
                raise RuntimeError('Enrollment stopped: '+str(e)) from e
    if not profiles:raise RuntimeError('No enabled Vanguard extension with private-window access found. Enable both switches first.')
    data=Path(data_dir)
    cfg={'profiles':profiles,'preferences':profiles[0]['preferences'],'extension_id':profiles[0]['extension_id'],
         'owner':subprocess.check_output(['whoami'],text=True).strip(),'baseline_verified':True,
         'log':str(data/'opera-settings-guard.log'),'status_file':str(data/'opera-settings-status.json')}
    destination=data/'opera-settings-guard.json'
    tmp=destination.with_suffix('.tmp');tmp.write_text(json.dumps(cfg,indent=2),encoding='utf-8');tmp.replace(destination)
    print(json.dumps({'enrolled_profiles':len(profiles),'warnings':warnings}))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--data-dir',required=True)
    enroll(parser.parse_args().data_dir)
