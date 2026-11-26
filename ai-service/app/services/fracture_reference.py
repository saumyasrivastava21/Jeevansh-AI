import os
from pathlib import Path
from typing import Optional, Any
from ultralytics import YOLO

# Dynamic checkpoint resolution with fallback
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_FRACTURE_PATH = _PROJECT_ROOT / "models" / "fracture.pt"

if os.environ.get("MODELS_DIR"):
    FRACTURE_MODEL_PATH = str(Path(os.environ["MODELS_DIR"]) / "fracture.pt")
elif _DEFAULT_FRACTURE_PATH.exists():
    FRACTURE_MODEL_PATH = str(_DEFAULT_FRACTURE_PATH)
else:
    FRACTURE_MODEL_PATH = r"C:\Users\saums\OneDrive\Desktop\PREP_2026\dev\Jeevansh AI\models\fracture.pt"


def get_shared_fracture_yolo(checkpoint_path: str = FRACTURE_MODEL_PATH) -> YOLO:
    """Returns a cached singleton instance of the YOLO11 fracture detector from inference_service cache."""
    try:
        from app.services.inference_service import get_shared_yolo_model
        return get_shared_yolo_model(checkpoint_path, task="detect")
    except Exception:
        # Fallback local cache if called in standalone script
        global _cached_fracture_model
        if "_cached_fracture_model" not in globals() or globals()["_cached_fracture_model"] is None:
            if not os.path.exists(checkpoint_path):
                raise FileNotFoundError(f"[Fracture Reference] Checkpint path not found: {checkpoint_path}")
            globals()["_cached_fracture_model"] = YOLO(checkpoint_path, task="detect")
        return globals()["_cached_fracture_model"]


if os.environ.get("MODELS_DIR"):
    FRACTURE_MODEL_PATH = str(Path(os.environ["MODELS_DIR"]) / "fracture.pt")
elif _DEFAULT_FRACTURE_PATH.exists():
    FRACTURE_MODEL_PATH = str(_DEFAULT_FRACTURE_PATH)
else:
    FRACTURE_MODEL_PATH = r"C:\Users\saums\OneDrive\Desktop\PREP_2026\dev\Jeevansh AI\models\fracture.pt"


def get_shared_fracture_yolo(checkpoint_path: str = FRACTURE_MODEL_PATH) -> YOLO:
    """Returns a cached singleton instance of the YOLO11 fracture detector from inference_service cache."""
    try:
        from app.services.inference_service import get_shared_yolo_model
        return get_shared_yolo_model(checkpoint_path, task="detect")
    except Exception:
        # Fallback local cache if called in standalone script
        global _cached_fracture_model
        if "_cached_fracture_model" not in globals() or globals()["_cached_fracture_model"] is None:
            if not os.path.exists(checkpoint_path):
                raise FileNotFoundError(f"[Fracture Reference] Checkpoint path not found: {checkpoint_path}")
            globals()["_cached_fracture_model"] = YOLO(checkpoint_path, task="detect")
        return globals()["_cached_fracture_model"]


class FractureReferenceModel:
    """
    Standardized inference wrapper for YOLO11 bone fracture detection.
    Reuses the shared model instance to prevent duplicate memory loading.
    """
    def __init__(self, checkpoint_path: str = FRACTURE_MODEL_PATH):
        self.checkpoint_path = os.path.abspath(checkpoint_path)
        self.model = get_shared_fracture_yolo(checkpoint_path)
        self.architecture = "YOLO11"
        self.classes = self.model.names

    def predict(self, source: Any, imgsz: int = 1024, conf: float = 0.25, iou: float = 0.45):
        """
        Runs standard Ultralytics YOLO inference.
        """
        results = self.model.predict(
            source=source,
            imgsz=imgsz,
            conf=conf,
            iou=iou,
            verbose=False
        )
        return results[0]
