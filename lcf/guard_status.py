"""Return an allowlisted, non-sensitive view of the independent guard's status."""
import json
import time
from pathlib import Path


def read_status(data_dir, now=None):
    now=time.time() if now is None else now
    try:
        status=json.loads((Path(data_dir)/'opera-settings-status.json').read_text(encoding='utf-8'))
        stamp=status.get('checked_at')
        if type(stamp) not in (int,float) or not 0 <= now-stamp <= 15:
            return {'state':'unknown','reason':'Guard status is stale; open setup help.','mode':'unknown'}
        return {k:status.get(k) for k in ('state','reason','mode','last_close_reason','profiles_checked','profile_warning')}
    except (OSError,ValueError,TypeError):
        return {'state':'unknown','reason':'Opera guard status unavailable. Run Opera enrollment after setup.','mode':'unknown'}
