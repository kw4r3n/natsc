"""User preference shared by the panel and its small native settings dialog."""
import math
import os
from pathlib import Path
from PySide6.QtCore import QSettings, QLocale

DEFAULT_SCALE = 0.85
MIN_SCALE = 0.25
MAX_SCALE = 1.40
DEFAULT_CANDIDATE_WIDTH = 232
MIN_CANDIDATE_WIDTH = 160
MAX_CANDIDATE_WIDTH = 400
DEFAULT_DESCRIPTION_WIDTH = 260
MIN_DESCRIPTION_WIDTH = 160
MAX_DESCRIPTION_WIDTH = 640
DEFAULT_MOVE_DELAY = 80
MIN_MOVE_DELAY = 0
MAX_MOVE_DELAY = 500


def _config_root():
    configured = Path(os.environ.get('XDG_CONFIG_HOME', ''))
    return configured if configured.is_absolute() else Path.home() / '.config'


def _file_stamp(path):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return None


def config_stamp():
    root = _config_root()
    ui_path = root / 'natsc/ui.ini'
    cand_path = root / 'natsc/candidate-ui.ini'
    return ((str(ui_path), _file_stamp(ui_path)), (str(cand_path), _file_stamp(cand_path)))


def settings():
    return QSettings(str(_config_root() / 'natsc/candidate-ui.ini'), QSettings.Format.IniFormat)


def japanese_ui():
    config = QSettings(str(_config_root() / 'natsc/ui.ini'), QSettings.Format.IniFormat)
    language = config.value('UI/Language', 'system')
    return language == 'ja' or (language not in ('ja', 'en')
        and QLocale.system().language() == QLocale.Language.Japanese)


def read_scale(config=None):
    try:
        value = float((config or settings()).value('Appearance/Scale', DEFAULT_SCALE))
        return max(MIN_SCALE, min(MAX_SCALE, value)) if math.isfinite(value) else DEFAULT_SCALE
    except (ValueError, TypeError):
        return DEFAULT_SCALE


def read_candidate_width(config=None):
    try:
        value = float((config or settings()).value('Appearance/CandidateWidth', DEFAULT_CANDIDATE_WIDTH))
        return round(max(MIN_CANDIDATE_WIDTH, min(MAX_CANDIDATE_WIDTH, value))) if math.isfinite(value) else DEFAULT_CANDIDATE_WIDTH
    except (ValueError, TypeError):
        return DEFAULT_CANDIDATE_WIDTH


def read_description_width(config=None):
    try:
        value = float((config or settings()).value('Appearance/DescriptionWidth', DEFAULT_DESCRIPTION_WIDTH))
        return round(max(MIN_DESCRIPTION_WIDTH, min(MAX_DESCRIPTION_WIDTH, value))) if math.isfinite(value) else DEFAULT_DESCRIPTION_WIDTH
    except (ValueError, TypeError):
        return DEFAULT_DESCRIPTION_WIDTH


def read_move_delay(config=None):
    try:
        value = float((config or settings()).value('Appearance/MoveDelayMs', DEFAULT_MOVE_DELAY))
        return round(max(MIN_MOVE_DELAY, min(MAX_MOVE_DELAY, value))) if math.isfinite(value) else DEFAULT_MOVE_DELAY
    except (ValueError, TypeError):
        return DEFAULT_MOVE_DELAY


def read_appearance():
    config = settings()
    return (
        read_scale(config),
        read_candidate_width(config),
        read_description_width(config),
        read_move_delay(config),
    )


def save_appearance(scale, candidate_width, description_width=None, move_delay=None):
    if move_delay is None:
        move_delay = read_move_delay()
    if not isinstance(move_delay, int) or not MIN_MOVE_DELAY <= move_delay <= MAX_MOVE_DELAY:
        raise ValueError('Cursor tracking delay must be between 0 and 500 ms')
    if description_width is None:
        description_width = read_description_width()
    if not isinstance(description_width, int) or not MIN_DESCRIPTION_WIDTH <= description_width <= MAX_DESCRIPTION_WIDTH:
        raise ValueError('Description width must be between 160 and 640')
    if not math.isfinite(scale) or not MIN_SCALE <= scale <= MAX_SCALE:
        raise ValueError('Display scale must be between 25% and 140%')
    if not isinstance(candidate_width, int) or not MIN_CANDIDATE_WIDTH <= candidate_width <= MAX_CANDIDATE_WIDTH:
        raise ValueError('Candidate column width must be between 160 and 400')
    config = settings()
    config.setAtomicSyncRequired(True)
    config.setValue('Appearance/Scale', scale)
    config.setValue('Appearance/CandidateWidth', candidate_width)
    config.setValue('Appearance/DescriptionWidth', description_width)
    config.setValue('Appearance/MoveDelayMs', move_delay)
    config.sync()
    if config.status() != QSettings.Status.NoError:
        raise OSError('Could not save candidate display settings')


def save_scale(value):
    save_appearance(value, read_candidate_width())
