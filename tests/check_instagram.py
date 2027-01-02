"""Проверка поддержки Instagram в загрузчике KeyFlows.

Без аргументов проверяет только локальные данные (без сети). С `--live`
скачивает короткий публичный Reels во временную папку и удаляет его.
"""
from __future__ import annotations

import sys
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import downloader_core as dc  # noqa: E402
import i18n  # noqa: E402


def main() -> int:
    errors: list[str] = []
    if "Instagram" not in dc.SUPPORTED_NAMES:
        errors.append("Instagram отсутствует в SUPPORTED_NAMES")
    yt = dc._ytdlp()
    from yt_dlp.extractor import gen_extractor_classes
    keys = {extractor.ie_key() for extractor in gen_extractor_classes()}
    if "Instagram" not in keys:
        errors.append("в yt-dlp нет экстрактора Instagram")
    from yt_dlp.extractor.instagram import InstagramIE
    for url in (
        "https://www.instagram.com/reel/CDUMkliABpa/",
        "https://www.instagram.com/p/BQ0eAlwhDrw/",
        "https://www.instagram.com/tv/BkfuX9UB-eK/",
    ):
        if not InstagramIE.suitable(url):
            errors.append(f"ссылка не распознаётся: {url}")
    selftest = dc.selftest()
    if "Instagram" not in selftest:
        errors.append("selftest не упоминает Instagram")
    for key in (
        "Войти через браузер, где вы уже вошли в нужный сайт:",
        "Cookies читаются локально при нажатии «Скачать» и передаются только сайту этого видео; войдите на нужный сайт (YouTube, Instagram и др.) в выбранном браузере. Профиль yt-dlp выбирает автоматически.",
    ):
        if key not in i18n.TABLE:
            errors.append("нет английского перевода: " + key[:55])
    if errors:
        for error in errors:
            print("ОШИБКА:", error)
        return 1
    print("INSTAGRAM_OFFLINE_OK")

    if "--live" in sys.argv:
        url = "https://www.instagram.com/reel/CDUMkliABpa/"
        temp_dir = Path(tempfile.mkdtemp(prefix="kf-instagram-live-", dir=ROOT / "build"))
        try:
            result = dc.download(url, temp_dir, 1080, emit=lambda _event: None)
            path = Path(result["path"])
            ok = (path.is_file() and path.stat().st_size > 0
                  and result.get("video_codec") == "h264")
            if not ok:
                print("ОШИБКА: загрузка не дала готовый H.264 MP4")
                return 1
            print("INSTAGRAM_LIVE_OK", path.name, result.get("size"),
                  f'{result.get("width")}x{result.get("height")}',
                  result.get("video_codec"))
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
