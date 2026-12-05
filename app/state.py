import json
import os
from pathlib import Path

STATE_FILE = Path(os.getenv("STATE_FILE", "bot_state.json"))

DEFAULT_STATE = {
    "trade": None,
    "current_trade": None,
    "sp2l_trade": None,

    "last_signal_key": None,
    "last_sp2l_signal_key": None,

    "last_alert_level": 0,
    "last_tp": 0,

    "current_last_alert_level": 0,
    "current_last_tp": 0,
    "sp2l_last_alert_level": 0,
    "sp2l_last_tp": 0,

    "last_processed_bar_time": None,
    "last_processed_1m_time": None,
    "last_processed_5m_time": None,

    "current_last_1m_time": None,
    "current_last_5m_time": None,
    "sp2l_last_1m_time": None,
    "sp2l_last_5m_time": None,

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
        return state

    # انتقال معامله قدیمی به بخش استراتژی اصلی
    if state.get("current_trade") is None and state.get("trade"):
        state["current_trade"] = state["trade"]

    if state.get("current_last_tp", 0) == 0:
        state["current_last_tp"] = state.get("last_tp", 0)

    if state.get("current_last_alert_level", 0) == 0:
        state["current_last_alert_level"] = state.get(
            "last_alert_level", 0
        )

    if state.get("current_last_5m_time") is None:
        state["current_last_5m_time"] = state.get(
            "last_processed_5m_time"
        )

    if state.get("current_last_1m_time") is None:
        state["current_last_1m_time"] = state.get(
            "last_processed_1m_time"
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
