# -*- coding: utf-8 -*-
"""Нейросетевые маски человека: MediaPipe и RVM (Robust Video Matting).

Модуль намеренно не импортирует mediapipe/numpy/cv2 при импорте: программа
должна запускаться и без AI. Всё нужное подгружается в момент работы.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
import urllib.request
from pathlib import Path

MODEL_FILENAME = "selfie_segmenter_landscape.tflite"
MODEL_SIZE = 250177
MODEL_SHA256 = "490e9ea734313e0de10fa0cd9e3c6133e36ea4db2b7a49bde9ef019f72796b8e"
# Зеркало litert-community; проверено 15.12.2026, модель 244 КБ.
MODEL_URL = ("https://huggingface.co/litert-community/"
             "MediaPipe-ImageSegmenter-Selfie-Landscape/resolve/main/"
             "selfie_segmenter_landscape.tflite")
MODEL_TITLE = "MediaPipe Selfie Segmenter (landscape)"

# RVM: медленная, но устойчивая нейросеть для видео. ONNX-модель считается
# через OpenCV DNN, который уже есть в сборке; отдельный PyTorch не нужен.
RVM_FILENAME = "rvm_mobilenetv3_fp32.onnx"
RVM_SIZE = 14975696
RVM_SHA256 = "88d4531297118f595bf2fd60f6f566aec2e559393802d1f436c380f0cbbd2828"
RVM_URL = ("https://github.com/PeterL1n/RobustVideoMatting/releases/download/"
           "v1.0.0/rvm_mobilenetv3_fp32.onnx")
RVM_TITLE = "RVM MobileNetV3"
RVM_RESNET_FILENAME = "rvm_resnet50_fp32.onnx"
RVM_RESNET_SIZE = 107479165
RVM_RESNET_SHA256 = "25db300fcb6ee27f941a1b52c97856e8d1f13c7f35817f81a612f89af0e8a85c"
RVM_RESNET_URL = ("https://github.com/PeterL1n/RobustVideoMatting/releases/"
                  "download/v1.0.0/rvm_resnet50_fp32.onnx")
RVM_RESNET_TITLE = "RVM ResNet50"

_RUNTIME = None
_RVM_RUNTIME = None


def models_dir() -> Path:
    """Папка для скачанных моделей (LocalAppData, вне папки программы)."""
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "СделайКрасиво" / "models"


def model_path() -> Path:
    return models_dir() / MODEL_FILENAME


def rvm_model_path() -> Path:
    return models_dir() / RVM_FILENAME


def rvm_resnet_model_path() -> Path:
    return models_dir() / RVM_RESNET_FILENAME


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def runtime_status() -> tuple[bool, str]:
    """Есть ли mediapipe и удаётся ли его импортировать (результат кэшируется)."""
    global _RUNTIME
    if _RUNTIME is None:
        try:
            import mediapipe  # noqa: F401
            from mediapipe.tasks.python import vision  # noqa: F401
            _RUNTIME = (True, "")
        except Exception as exc:                     # noqa: BLE001
            _RUNTIME = (False, f"{type(exc).__name__}: {exc}")
    return _RUNTIME


def status() -> dict:
    """Состояние AI-режима для интерфейса.

    code: ready / no_lib / no_model / corrupt / error.
    """
    runtime_ok, runtime_error = runtime_status()
    path = model_path()
    result = {"ready": False, "code": "error", "path": path,
              "detail": runtime_error, "runtime": runtime_ok}
    if not runtime_ok:
        result["code"] = "no_lib"
        return result
    if not path.exists():
        result["code"] = "no_model"
        result["detail"] = ""
        return result
    try:
        if path.stat().st_size != MODEL_SIZE:
            result["code"] = "corrupt"
            result["detail"] = f"ожидается {MODEL_SIZE} байт"
            return result
        if _sha256(path) != MODEL_SHA256:
            result["code"] = "corrupt"
            result["detail"] = "не совпала контрольная сумма"
            return result
    except OSError as exc:
        result["detail"] = str(exc)
        return result
    result["ready"] = True
    result["code"] = "ready"
    result["detail"] = ""
    return result


def _download_model_file(url: str, path: Path, filename: str, size: int,
                         checksum: str, progress=None, cancel=None) -> Path:
    """Скачать файл с проверкой размера и SHA-256.

    progress(done, total) вызывается по мере загрузки; cancel() -> bool
    позволяет прервать. Недокачанный файл никогда не считается моделью.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=filename + ".", suffix=".part",
                                     dir=str(path.parent))
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "KeyFlows"})
        with urllib.request.urlopen(request, timeout=60) as response, \
                open(temp_path, "wb") as fh:
            total = int(response.headers.get("Content-Length") or size)
            done = 0
            while True:
                if cancel is not None and cancel():
                    raise RuntimeError("Скачивание отменено")
                chunk = response.read(1 << 16)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
        if temp_path.stat().st_size != size:
            raise RuntimeError(
                f"Скачался файл неверного размера: {temp_path.stat().st_size} байт "
                f"вместо {size}.")
        if _sha256(temp_path) != checksum:
            raise RuntimeError("Контрольная сумма скачанной модели не совпала.")
        os.replace(temp_path, path)
        return path
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def download_model(progress=None, cancel=None) -> Path:
    """Скачать модель MediaPipe с проверкой размера и SHA-256."""
    return _download_model_file(MODEL_URL, model_path(), MODEL_FILENAME,
                                MODEL_SIZE, MODEL_SHA256, progress, cancel)


def download_rvm_model(progress=None, cancel=None) -> Path:
    """Скачать модель RVM с проверкой размера и SHA-256."""
    return _download_model_file(RVM_URL, rvm_model_path(), RVM_FILENAME,
                                RVM_SIZE, RVM_SHA256, progress, cancel)


def download_rvm_resnet_model(progress=None, cancel=None) -> Path:
    """Скачать модель RVM ResNet50 с проверкой размера и SHA-256."""
    return _download_model_file(RVM_RESNET_URL, rvm_resnet_model_path(),
                                RVM_RESNET_FILENAME, RVM_RESNET_SIZE,
                                RVM_RESNET_SHA256, progress, cancel)


def rvm_runtime_status() -> tuple[bool, str]:
    """Есть ли OpenCV с DNN, через который работает RVM (результат кэшируется)."""
    global _RVM_RUNTIME
    if _RVM_RUNTIME is None:
        try:
            import cv2  # noqa: F401
            if not hasattr(cv2, "dnn") or not hasattr(cv2.dnn, "readNetFromONNX"):
                raise RuntimeError("в OpenCV нет DNN")
            import numpy  # noqa: F401
            _RVM_RUNTIME = (True, "")
        except Exception as exc:                     # noqa: BLE001
            _RVM_RUNTIME = (False, f"{type(exc).__name__}: {exc}")
    return _RVM_RUNTIME


def _rvm_status_for(path: Path, size: int, checksum: str) -> dict:
    runtime_ok, runtime_error = rvm_runtime_status()
    result = {"ready": False, "code": "error", "path": path,
              "detail": runtime_error, "runtime": runtime_ok}
    if not runtime_ok:
        result["code"] = "no_lib"
        return result
    if not path.exists():
        result["code"] = "no_model"
        result["detail"] = ""
        return result
    try:
        if path.stat().st_size != size:
            result["code"] = "corrupt"
            result["detail"] = f"ожидается {size} байт"
            return result
        if _sha256(path) != checksum:
            result["code"] = "corrupt"
            result["detail"] = "не совпала контрольная сумма"
            return result
    except OSError as exc:
        result["detail"] = str(exc)
        return result
    result["ready"] = True
    result["code"] = "ready"
    result["detail"] = ""
    return result


def rvm_status() -> dict:
    """Состояние RVM MobileNetV3 для интерфейса."""
    return _rvm_status_for(rvm_model_path(), RVM_SIZE, RVM_SHA256)


def rvm_resnet_status() -> dict:
    """Состояние RVM ResNet50 для интерфейса."""
    return _rvm_status_for(rvm_resnet_model_path(), RVM_RESNET_SIZE,
                           RVM_RESNET_SHA256)


class MediaPipeMasker:
    """Обёртка над ImageSegmenter: возвращает маску «человек» 0/1."""

    def __init__(self):
        self._segmenter = None
        self._mp = None

    def open(self):
        if self._segmenter is not None:
            return self
        runtime_ok, runtime_error = runtime_status()
        if not runtime_ok:
            raise RuntimeError(f"MediaPipe не установлен: {runtime_error}")
        state = status()
        if not state["ready"]:
            if state["code"] == "no_model":
                raise RuntimeError("Модель AI MediaPipe не скачана.")
            if state["code"] == "corrupt":
                raise RuntimeError("Файл модели AI MediaPipe повреждён.")
            raise RuntimeError(f"AI MediaPipe недоступен: {state['detail']}")
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        options = vision.ImageSegmenterOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(state["path"])),
            output_category_mask=False,
            output_confidence_masks=True,
        )
        self._segmenter = vision.ImageSegmenter.create_from_options(options)
        self._mp = mp
        return self

    def person_confidence(self, rgb):
        """Вероятность человека в каждом пикселе, 0…1."""
        self.open()
        import numpy as np

        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB,
                               data=np.ascontiguousarray(rgb))
        result = self._segmenter.segment(image)
        masks = result.confidence_masks or []
        if not masks:
            raise RuntimeError("MediaPipe не вернул маску человека.")
        # У выбранной модели одна confidence-маска — вероятность человека.
        return np.squeeze(masks[0].numpy_view()).astype(np.float32)

    def person_mask(self, rgb, threshold: float = 0.5):
        """Булева маска человека (True — человек)."""
        return self.person_confidence(rgb) > threshold

    def close(self) -> None:
        if self._segmenter is not None:
            try:
                self._segmenter.close()
            except Exception:                        # noqa: BLE001
                pass
            self._segmenter = None
            self._mp = None

    def __enter__(self):
        return self.open()

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


class RVMMasker:
    """Обёртка над RVM ONNX через OpenCV DNN.

    RVM рекуррентная: кадры одного куска надо обрабатывать последовательно,
    вызывая person_confidence на каждом. После перерыва/нового куска — reset().
    """

    def __init__(self, ratio: float = 0.4, variant: str = "mobilenetv3"):
        self._net = None
        self._np = None
        self._rec = None
        self._ratio = float(ratio)
        self._variant = variant

    def open(self):
        if self._net is not None:
            return self
        runtime_ok, runtime_error = rvm_runtime_status()
        if not runtime_ok:
            raise RuntimeError(f"OpenCV DNN не установлен: {runtime_error}")
        resnet = self._variant == "resnet50"
        state = rvm_resnet_status() if resnet else rvm_status()
        title = "AI RVM ResNet50" if resnet else "AI RVM"
        if not state["ready"]:
            if state["code"] == "no_model":
                raise RuntimeError(f"Модель {title} не скачана.")
            if state["code"] == "corrupt":
                raise RuntimeError(f"Файл модели {title} повреждён.")
            raise RuntimeError(f"{title} недоступен: {state['detail']}")
        import cv2
        import numpy as np

        self._net = cv2.dnn.readNetFromONNX(str(state["path"]))
        self._np = np
        self._rec = [np.zeros((1, 1, 1, 1), np.float32) for _ in range(4)]
        return self

    def reset(self) -> None:
        self.open()
        self._rec = [self._np.zeros((1, 1, 1, 1), self._np.float32)
                     for _ in range(4)]

    def person_confidence(self, rgb, ratio: float | None = None):
        """Вероятность человека в каждом пикселе, 0…1 (один кадр)."""
        self.open()
        if ratio is not None:
            self._ratio = float(ratio)
        np = self._np
        src = (np.ascontiguousarray(rgb, dtype=np.float32) / 255.0)
        src = src.transpose(2, 0, 1)[None, ...]
        self._net.setInput(src, "src")
        for index, state in enumerate(self._rec, 1):
            self._net.setInput(state, f"r{index}i")
        self._net.setInput(np.array([self._ratio], np.float32),
                           "downsample_ratio")
        _fgr, pha, *rec = self._net.forward(
            ["fgr", "pha", "r1o", "r2o", "r3o", "r4o"])
        self._rec = rec
        return np.squeeze(pha).astype(np.float32, copy=False)

    def person_mask(self, rgb, threshold: float = 0.5):
        """Булева маска человека (True — человек)."""
        return self.person_confidence(rgb) > threshold

    def close(self) -> None:
        self._net = None
        self._np = None
        self._rec = None

    def __enter__(self):
        return self.open()

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def rvm_selftest(variant: str = "mobilenetv3") -> str:
    """Проверка RVM для --selftest: OpenCV DNN, модель, один кадр."""
    runtime_ok, runtime_error = rvm_runtime_status()
    if not runtime_ok:
        raise RuntimeError(f"OpenCV DNN не импортируется: {runtime_error}")
    resnet = variant == "resnet50"
    state = rvm_resnet_status() if resnet else rvm_status()
    label = "AI RVM ResNet50" if resnet else "AI RVM"
    if not state["ready"]:
        return f"{label}: OpenCV DNN на месте, модель ещё не скачана"
    import numpy as np

    frame = np.zeros((180, 320, 3), np.uint8)
    frame[:, :, 1] = 160
    with RVMMasker(variant=variant) as masker:
        mask = masker.person_mask(frame)
    return f"{label}: модель загружена, кадр обработан ({mask.shape[0]}×{mask.shape[1]}) — OK"


def selftest() -> str:
    """Проверка AI-компонента для --selftest: модуль, модель, один кадр."""
    runtime_ok, runtime_error = runtime_status()
    if not runtime_ok:
        raise RuntimeError(f"AI MediaPipe не импортируется: {runtime_error}")
    state = status()
    if not state["ready"]:
        lines = ["AI MediaPipe: модуль на месте, модель ещё не скачана"]
    else:
        import numpy as np

        frame = np.zeros((180, 320, 3), np.uint8)
        frame[:, :, 1] = 160                     # условно зелёный фон
        with MediaPipeMasker() as masker:
            mask = masker.person_mask(frame)
        lines = [f"AI MediaPipe: модель загружена, кадр обработан "
                 f"({mask.shape[0]}×{mask.shape[1]}) — OK"]
    try:
        lines.append(rvm_selftest())
    except Exception as exc:                       # noqa: BLE001
        lines.append(f"AI RVM: ОШИБКА ({exc})")
    try:
        lines.append(rvm_selftest("resnet50"))
    except Exception as exc:                       # noqa: BLE001
        lines.append(f"AI RVM ResNet50: ОШИБКА ({exc})")
    return "\n".join(lines)
