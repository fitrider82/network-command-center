import json
import os
import tempfile
from pathlib import Path

from agent.config import DATA_DIR, LIVE_STATE_PATH


def write_live_state(state):
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)

    descriptor, temporary_name = tempfile.mkstemp(
        dir=DATA_DIR,
        prefix=f".{LIVE_STATE_PATH.name}.",
        text=True
    )

    try:
        # No fsync: this is rebuilt every few seconds, and forcing it to an
        # SD card would only add wear and stalls.
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(state, stream, separators=(",", ":"))

        os.chmod(temporary_name, 0o600)
        os.replace(temporary_name, LIVE_STATE_PATH)
    except BaseException:
        try:
            Path(temporary_name).unlink()
        except FileNotFoundError:
            pass
        raise


def read_live_state():
    try:
        with LIVE_STATE_PATH.open(encoding="utf-8") as stream:
            state = json.load(stream)
    except FileNotFoundError:
        return None

    if not isinstance(state, dict) or not isinstance(
        state.get("devices"), list
    ):
        raise RuntimeError("Live monitoring state is invalid")

    return state
