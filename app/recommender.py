from __future__ import annotations

import json
import os
import threading
import zipfile
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np
from PIL import Image

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MODEL_NAME = "vgg16-imagenet-features-v1"


class ModelUnavailable(RuntimeError):
    pass


def rank_similarities(
    query_features: np.ndarray,
    catalog_features: np.ndarray,
    limit: int,
) -> list[tuple[int, float]]:
    scores = catalog_features @ query_features
    indices = np.argsort(scores)[::-1][:limit]
    return [(int(index), float(scores[index])) for index in indices]


class FashionRecommender:
    def __init__(self, archive_path: Path, data_dir: Path) -> None:
        self.archive_path = archive_path
        self.catalog_dir = data_dir / "catalog"
        self.cache_path = data_dir / "vgg16-features.npz"
        self.metadata_path = data_dir / "vgg16-features.json"
        self._model: Any = None
        self._features: np.ndarray | None = None
        self._names: list[str] | None = None
        self._lock = threading.Lock()

    @property
    def model_loaded(self) -> bool:
        return self._model is not None

    def prepare_catalog(self) -> list[str]:
        self.catalog_dir.mkdir(parents=True, exist_ok=True)
        if not self.archive_path.is_file():
            raise FileNotFoundError(f"Fashion image archive not found: {self.archive_path}")

        with zipfile.ZipFile(self.archive_path) as archive:
            for entry in archive.infolist():
                source = PurePosixPath(entry.filename)
                filename = source.name
                if (
                    len(source.parts) != 2
                    or source.parts[0] != "women fashion"
                    or filename.startswith("._")
                    or Path(filename).suffix.lower() not in IMAGE_EXTENSIONS
                ):
                    continue
                destination = self.catalog_dir / filename
                if not destination.exists():
                    destination.write_bytes(archive.read(entry))

        return self.catalog_names()

    def catalog_names(self) -> list[str]:
        if not self.catalog_dir.exists():
            return []
        return sorted(
            path.name
            for path in self.catalog_dir.iterdir()
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
        )

    def recommend(self, image: Image.Image, limit: int = 5) -> list[dict[str, Any]]:
        names, catalog_features, model = self._get_index()
        query = self._extract_features(model, [image])[0]
        matches = rank_similarities(query, catalog_features, limit)
        return [
            {"filename": names[index], "score": score}
            for index, score in matches
        ]

    def _get_index(self) -> tuple[list[str], np.ndarray, Any]:
        if self._features is not None and self._names is not None:
            return self._names, self._features, self._get_model()

        with self._lock:
            if self._features is not None and self._names is not None:
                return self._names, self._features, self._get_model()

            names = self.catalog_names()
            if not names:
                names = self.prepare_catalog()
            if not names:
                raise FileNotFoundError("The fashion image archive contains no usable images.")

            model = self._get_model()
            fingerprint = self._archive_fingerprint()
            if self._load_cached_index(names, fingerprint):
                return self._names or names, self._features, model

            vectors: list[np.ndarray] = []
            for offset in range(0, len(names), 8):
                batch_names = names[offset : offset + 8]
                images = []
                for filename in batch_names:
                    with Image.open(self.catalog_dir / filename) as catalog_image:
                        images.append(catalog_image.convert("RGB").copy())
                vectors.append(self._extract_features(model, images))

            self._names = names
            self._features = np.concatenate(vectors).astype(np.float32, copy=False)
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(self.cache_path, features=self._features)
            self.metadata_path.write_text(
                json.dumps(
                    {"model": MODEL_NAME, "archive": fingerprint, "names": names},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            return names, self._features, model

    def _load_cached_index(self, names: list[str], fingerprint: dict[str, int]) -> bool:
        try:
            metadata = json.loads(self.metadata_path.read_text(encoding="utf-8"))
            if (
                metadata.get("model") != MODEL_NAME
                or metadata.get("archive") != fingerprint
                or metadata.get("names") != names
            ):
                return False
            with np.load(self.cache_path, allow_pickle=False) as cache:
                features = cache["features"]
            if features.ndim != 2 or features.shape[0] != len(names):
                return False
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            return False

        self._names = names
        self._features = features.astype(np.float32, copy=False)
        return True

    def _archive_fingerprint(self) -> dict[str, int]:
        stat = self.archive_path.stat()
        return {"size": stat.st_size, "modified": stat.st_mtime_ns}

    def _get_model(self) -> Any:
        if self._model is None:
            try:
                from tensorflow.keras.applications.vgg16 import VGG16
            except ImportError as error:
                raise ModelUnavailable(
                    "TensorFlow در محیط اجرای وب‌اپ نصب نیست. وابستگی‌ها را با "
                    "`python -m pip install -r requirements.txt` در همان محیط نصب "
                    "کنید و سرور را دوباره اجرا کنید."
                ) from error
            self._model = VGG16(weights="imagenet", include_top=False)
        return self._model

    @staticmethod
    def _extract_features(model: Any, images: list[Image.Image]) -> np.ndarray:
        from tensorflow.keras.applications.vgg16 import preprocess_input
        from tensorflow.keras.preprocessing.image import img_to_array

        batch = np.stack(
            [
                img_to_array(image.convert("RGB").resize((224, 224)))
                for image in images
            ]
        )
        batch = preprocess_input(batch)
        features = model.predict(batch, verbose=0).reshape(len(images), -1)
        norms = np.linalg.norm(features, axis=1, keepdims=True)
        return (features / np.maximum(norms, 1e-12)).astype(np.float32, copy=False)
