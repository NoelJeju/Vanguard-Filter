"""The only settings visible to the media worker."""
import json
import os
from pathlib import Path


def publish(path: Path, settings: dict):
    policy = {key: settings[key] for key in ("enabled", "strictness", "threshold")}
    policy.update(schema_version=1, revision=f"{policy['enabled']}-{policy['strictness']}-{policy['threshold']}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(policy), encoding="utf-8")
    os.replace(tmp, path)


def read(path: Path):
    policy = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(policy, dict) or policy.get("schema_version") != 1
            or type(policy.get("enabled")) is not bool
            or policy.get("strictness") not in ("relaxed", "standard", "strict")
            or type(policy.get("threshold")) not in (float, int)
            or not 0.2 <= policy["threshold"] <= 0.95
            or not isinstance(policy.get("revision"), str)):
        raise ValueError("invalid media policy")
    return policy
