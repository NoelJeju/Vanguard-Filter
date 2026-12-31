import sys

import uvicorn

from . import config

if __name__ == "__main__":
    if "--installed" in sys.argv[1:]:
        from .windows_identity import check_control, check_current_token
        check_current_token(check_control)
    uvicorn.run("lcf.app:app", host="127.0.0.1", port=config.PORT, log_level="warning")
