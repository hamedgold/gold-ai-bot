
import json
import os
from pathlib import Path

STATE_FILE = Path(os.getenv("STATE_FILE", "bot_state.json"))

DEFAULT_STATE = {
    "trade": None,
    "last_signal_key": None,
    "last_alert_level": 0,
    "last_tp": 0,
    "last_processed_bar_time": None,
    "last_processed_1m_time": None,
    "last_processed_5m_time": None,
    "last_range_alert_key": None,
    "last_range_alert_time": None,
    "data_error_sent": False,
}


def load_state():
    state = DEFAULT_STATE.copy()

    if not STATE_FILE.exists():
        return state

    try:
        saved = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            state.update(saved)
    except (OSError, json.JSONDecodeError):
        return DEFAULT_STATE.copy()

    if state.get("last_processed_5m_time") is None:
        state["last_processed_5m_time"] = state.get(
            "last_processed_bar_time"
        )

    return state


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp_file = STATE_FILE.with_suffix(".tmp")

    temp_file.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    os.replace(temp_file, STATE_FILE)
