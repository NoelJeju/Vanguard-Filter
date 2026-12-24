"""Independent Windows guard for an explicitly enrolled Opera profile.

Starts in audit mode unless --enforce is passed. Logs states, never page data.
"""
import argparse
import json
import time
from pathlib import Path
import psutil
from opera_settings_guard import Confirmation, read_snapshot


def inspect_profiles(cfg):
    profiles=cfg.get('profiles') or [{'preferences':cfg['preferences'],'extension_id':cfg['extension_id'],'label':'Enrolled profile'}]
    results=[(read_snapshot(p['preferences'],p['extension_id']),p.get('label','Enrolled profile')) for p in profiles]
    for wanted in ('violation','unknown'):
        for (state,reason),label in results:
            if state==wanted:return state,label+': '+reason
    return 'protected','Enrolled extension settings are enabled with private-window access'


def profile_warning(cfg):
    enrolled={Path(p['preferences']).resolve() for p in cfg.get('profiles',[]) or [{'preferences':cfg['preferences']}]}
    roots={p.parent.parent for p in enrolled if p.parent.name=='Default' or p.parent.name.startswith('Profile')}
    try:
        for root in roots:
            for candidate in root.glob('*/Secure Preferences'):
                if candidate.resolve() not in enrolled:
                    return 'Another Opera profile is not enrolled. Run enrollment and check every profile before relying on protection.'
    except OSError:
        return 'Could not check for additional Opera profiles.'
    return ''


def run(config_path, enforce=False):
    cfg=json.loads(Path(config_path).read_text(encoding='utf-8-sig'))
    confirmation=Confirmation()
    confirmation.armed=cfg.get('baseline_verified') is True
    log=Path(cfg['log'])
    previous=None
    status_file=Path(cfg.get('status_file',str(log.with_name('opera-settings-status.json'))))
    last_close=''
    try:last_close=json.loads(status_file.read_text(encoding='utf-8')).get('last_close_reason','')
    except (OSError,ValueError,TypeError):pass
    def status(state,reason):
        try:
            payload={'state':state,'reason':reason,'checked_at':time.time(),'mode':'enforcing' if enforce else 'audit',
                     'last_close_reason':last_close,'profiles_checked':len(cfg.get('profiles') or [cfg]),'profile_warning':profile_warning(cfg)}
            temp=status_file.with_suffix('.tmp')
            temp.write_text(json.dumps(payload),encoding='utf-8');temp.replace(status_file)
        except OSError:pass
    def write(message):
        try:
            if log.exists() and log.stat().st_size > 1024*1024:
                log.replace(log.with_suffix('.previous.log'))
            with log.open('a',encoding='utf-8') as f:
                f.write(time.strftime('%Y-%m-%d %H:%M:%S')+' '+message+'\n')
        except OSError:
            pass
    write('Started '+('enforcement' if enforce else 'read-only audit'))
    while True:
        try:
            state,reason=inspect_profiles(cfg)
            status(state,reason)
            if (state,reason)!=previous:
                write(state+': '+reason)
                previous=(state,reason)
            confirmed=confirmation.observe(state,reason)
            if confirmed and enforce:
                # Check owner and creation time again before acting; never touch another user.
                owned=[]
                for p in psutil.process_iter(['name','username','create_time']):
                    if (p.info['name'] or '').lower()=='opera.exe' and (p.info['username'] or '').lower()==cfg['owner'].lower():
                        owned.append((p,p.info['create_time']))
                # Startup grace lets the owner restore the switch after reopening Opera.
                if owned and time.time()-min(t for _,t in owned)>=20:
                    # Require a final matching read immediately before closing anything.
                    if inspect_profiles(cfg)==(state,reason):
                        killed=0
                        for p,created in owned:
                            try:
                                if p.create_time()==created and p.username().lower()==cfg['owner'].lower():
                                    p.kill();killed+=1
                            except (psutil.NoSuchProcess,psutil.AccessDenied):
                                pass
                        if killed:
                            last_close=reason
                            write('Closed Opera after confirmed setting change: '+reason)
                            status(state,reason)
        except Exception as e:
            confirmation.observe('unknown','inspection error')
            status('unknown','Inspection error (no shutdown): '+type(e).__name__)
            write('Inspection error (no shutdown): '+type(e).__name__)
        time.sleep(2)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--config',required=True)
    p.add_argument('--enforce',action='store_true')
    a=p.parse_args()
    run(a.config,a.enforce)
