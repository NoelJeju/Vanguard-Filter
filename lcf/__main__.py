import uvicorn

from . import config

if __name__ == "__main__":
    uvicorn.run("lcf.app:app", host="127.0.0.1", port=config.PORT, log_level="warning")
