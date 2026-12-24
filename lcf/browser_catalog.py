"""Known standalone browser matching. Never classifies arbitrary web-enabled apps."""
import ctypes
import json
import os
import re
from functools import lru_cache
from pathlib import Path


def load_catalog():
    data = json.loads(Path(__file__).with_name('browser_catalog.json').read_text('utf-8'))
    if data.get('schema') != 1 or not isinstance(data.get('browsers'), list):
        raise ValueError('Unsupported browser catalog')
    ids = set()
    for row in data['browsers']:
        if row['id'] in ids or not row['names'] or not row['label']:
            raise ValueError('Invalid catalog entry')
        ids.add(row['id'])
        for name in row['names']:
            if not name.endswith('.exe') or any(c in name for c in '\\/*?'):
                raise ValueError('Executable names must be exact')
    return data


CATALOG = load_catalog()
_overlay_rows = []
_overlay_stamp = None


def update_data_dir():
    return Path(os.environ.get('LCF_DATA_DIR', str(Path(os.environ.get('ProgramData','C:/ProgramData'))/'LocalContentFilter')))


def validate_overlay(data, baseline=CATALOG):
    if data.get('schema') != 1 or not isinstance(data.get('additions'),list) or len(data['additions'])>512:
        raise ValueError('Invalid update schema')
    known={r['id']:r for r in baseline['browsers']}
    unsafe={'opera.exe','launcher.exe','updater.exe','update.exe','setup.exe','uninstall.exe','python.exe','pythonw.exe','node.exe','java.exe','javaw.exe','powershell.exe','pwsh.exe','cmd.exe','explorer.exe','msedgewebview2.exe','steamwebhelper.exe','electron.exe'}
    rows=[]
    for addition in data['additions']:
        if set(addition)-{'id','names','source_package','label','products'}:raise ValueError('Unknown update field')
        ident=addition.get('id');names=addition.get('names')
        new_identity=ident not in known
        if ident=='operagx':raise ValueError('Cannot modify Opera GX identity')
        if not isinstance(names,list) or not 1<=len(names)<=20:raise ValueError('Invalid executable names')
        for name in names:
            if not isinstance(name,str) or not re.fullmatch(r'[a-z0-9][a-z0-9_. -]{0,60}\.exe',name) or name in unsafe:
                raise ValueError('Unsafe executable name')
        if new_identity:
            slug=addition.get('source_package','');label=addition.get('label','')
            normalize=lambda s:re.sub('[^a-z0-9]','',s.lower())
            if (not re.fullmatch('[a-z0-9-]{3,30}',slug) or ident!='scoop.'+slug
                or not isinstance(label,str) or not 3<=len(label)<=80
                or addition.get('products')!=[label] or len(names)!=1
                or normalize(names[0][:-4])!=normalize(slug) or normalize(label)!=normalize(slug)
                or any(names[0] in r['names'] for r in known.values())):
                raise ValueError('Ambiguous new browser identity')
            row={'id':ident,'label':label,'products':[label]}
        else:
            row=known[ident]
        if not row.get('products'):raise ValueError('Product identity required')
        rows.append({**row,'names':names,'require_product':True})
    return rows


def reload_overlay():
    global _overlay_rows,_overlay_stamp
    try:
        path=update_data_dir()/'browser-catalog-overlay.json'
        stat=path.stat();stamp=(stat.st_mtime_ns,stat.st_size)
        if stamp==_overlay_stamp:return
        if stat.st_size>1_000_000:raise ValueError('Oversized update')
        rows=validate_overlay(json.loads(path.read_text('utf-8')))
        _overlay_rows=rows;_overlay_stamp=stamp
    except (OSError,ValueError,KeyError,TypeError):
        pass # Keep last validated rules; corrupt updates never stop the base guard.


def update_status():
    try:
        path=update_data_dir()/'browser-update-status.json'
        if path.stat().st_size>100_000:return {'state':'unavailable'}
        status=json.loads(path.read_text('utf-8'))
        return {k:status.get(k) for k in ('state','last_attempt','last_success','pending_count','active_supplemental_rules','tracked_packages')}
    except (OSError,ValueError):return {'state':'not_checked'}


def supplemental_browsers():
    reload_overlay()
    known={r['id'] for r in CATALOG['browsers']}
    return [{'id':r['id'],'label':r['label']} for r in _overlay_rows if r['id'] not in known]


@lru_cache(maxsize=2048)
def _metadata(path, mtime, size):
    if os.name != 'nt':
        return {}
    dll = ctypes.windll.version
    handle = ctypes.c_uint(0)
    length = dll.GetFileVersionInfoSizeW(ctypes.c_wchar_p(path), ctypes.byref(handle))
    if not length:
        return {}
    buf = ctypes.create_string_buffer(length)
    if not dll.GetFileVersionInfoW(ctypes.c_wchar_p(path), 0, length, buf):
        return {}
    ptr, count = ctypes.c_void_p(), ctypes.c_uint()
    def query(key):
        if dll.VerQueryValueW(buf, ctypes.c_wchar_p(key), ctypes.byref(ptr), ctypes.byref(count)):
            return ctypes.wstring_at(ptr.value, max(0, count.value - 1))
        return ''
    translations = [(0x409, 0x4b0), (0x409, 0x4e4)]
    if dll.VerQueryValueW(buf, ctypes.c_wchar_p('\\VarFileInfo\\Translation'), ctypes.byref(ptr), ctypes.byref(count)):
        words = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ushort))
        translations = [(words[i], words[i+1]) for i in range(0, count.value // 2 - 1, 2)] + translations
    for lang, code in translations:
        values = {key: query(f'\\StringFileInfo\\{lang:04x}{code:04x}\\{key}') for key in ('ProductName', 'OriginalFilename', 'CompanyName')}
        if values['ProductName']:
            return values
    return {}


def metadata(path):
    try:
        st = os.stat(path)
        return _metadata(path, st.st_mtime_ns, st.st_size)
    except (OSError, ValueError):
        return {}


def identify(name, meta):
    name = name.lower()
    original = meta.get('OriginalFilename', '').lower()
    product = meta.get('ProductName', '').lower()
    # Shared rendering components are not standalone browsers.
    if name in {'msedgewebview2.exe', 'steamwebhelper.exe', 'chromewebview.exe'}:
        return None
    for row in CATALOG['browsers'] + _overlay_rows:
        products = [p.lower() for p in row.get('products', [])]
        direct = name in row['names']
        renamed = original in row['names'] and product in products
        if not (direct or renamed):
            continue
        if row.get('require_product') and product not in products:
            continue
        # Opera GX and Opera share the same executable name.
        if row['id'] == 'opera' and product == 'opera gx internet browser':
            continue
        return row
    return None


def enforce(allowed, audit=False):
    import psutil
    reload_overlay()
    approved = {x.lower().removesuffix('.exe') for x in allowed}
    found = []
    for proc in psutil.process_iter(['name', 'exe', 'create_time']):
        try:
            path = proc.info['exe']
            if not path:
                continue
            row = identify(proc.info['name'] or '', metadata(path))
            if not row or row['id'] in approved:
                continue
            if not audit:
                # psutil kill checks PID reuse; additionally verify executable identity.
                if proc.create_time() != proc.info['create_time'] or proc.exe() != path:
                    continue
                if identify(proc.name(), metadata(path)) != row:
                    continue
                proc.kill()
            found.append(row['label'])
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
    return sorted(set(found))


if __name__ == '__main__':
    print(json.dumps({'version': CATALOG['version'], 'would_close': enforce(['operagx.exe'], audit=True)}))
