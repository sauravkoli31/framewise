import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MlServiceSettings:
    token: str
    model_root: Path


def load_ml_service_settings() -> MlServiceSettings:
    model_root = os.getenv("FRAMEWISE_MODEL_ROOT", "").strip()
    return MlServiceSettings(
        token=os.getenv("FRAMEWISE_ML_REMOTE_TOKEN", ""),
        model_root=(Path(model_root).expanduser()
                    if model_root else Path.home() / ".insightface"),
    )
