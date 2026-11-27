import json
import os
from pathlib import Path

STATE_FILE = Path(os.getenv("STATE_FILE", "bot_state.json"))

def load_state():
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass

    return {
        "trade": None,
        "last_signal_key": None,
        "last_alert_level": 0,
        "last_tp": 0
    }

def save_state(state):
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
