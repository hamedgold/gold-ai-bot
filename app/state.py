import json
import os
from pathlib import Path


STATE_FILE = Path(
    os.getenv("STATE_FILE", "bot_state.json")
)


DEFAULT_STATE = {
    "current_trade": None,
    "current_last_signal_key": None,
    "current_last_alert_level": 0,
    "current_last_tp": 0,
    "current_last_processed_1m_time": None,
    "current_last_processed_5m_time": None,

    "sp2l_trade": None,
    "sp2l_last_signal_key": None,
    "sp2l_last_alert_level": 0,
    "sp2l_last_tp": 0,
    "sp2l_last_processed_1m_time": None,
    "sp2l_last_processed_5m_time": None,

    "channel_trade": None,
    "channel_last_signal_key": None,
    "channel_last_alert_level": 0,
    "channel_last_tp": 0,
    "channel_last_processed_1m_time": None,
    "channel_last_processed_5m_time": None,

    "last_range_alert_key": None,
    "last_range_alert_time": None,
    "data_error_sent": False,
}


def load_state():
    state = DEFAULT_STATE.copy()

    if not STATE_FILE.exists():
        return state

    try:
        saved = json.loads(
            STATE_FILE.read_text(encoding="utf-8")
        )

        if not isinstance(saved, dict):
            return state

        state.update(saved)

        if (
            state.get("current_trade") is None
            and saved.get("trade") is not None
        ):
            state["current_trade"] = saved["trade"]

        migrations = {
            "last_signal_key": "current_last_signal_key",
            "last_alert_level": "current_last_alert_level",
            "last_tp": "current_last_tp",
            "last_processed_1m_time":
                "current_last_processed_1m_time",
            "last_processed_5m_time":
                "current_last_processed_5m_time",
        }

        for old_key, new_key in migrations.items():
            if (
                state.get(new_key) is None
                and saved.get(old_key) is not None
            ):
                state[new_key] = saved[old_key]

        if state.get(
            "current_last_processed_5m_time"
        ) is None:
            state["current_last_processed_5m_time"] = (
                saved.get("last_processed_bar_time")
            )

        return state

    except (
        OSError,
        json.JSONDecodeError,
        TypeError,
    ):
        return DEFAULT_STATE.copy()


def save_state(state):
    STATE_FILE.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_file = STATE_FILE.with_suffix(".tmp")

    temp_file.write_text(
        json.dumps(
            state,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    os.replace(
        temp_file,
        STATE_FILE,
    )
