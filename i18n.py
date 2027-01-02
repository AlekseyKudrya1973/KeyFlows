"""Перевод интерфейса: русский → английский.

Строки собираются по точному совпадению; для сообщений с числами —
по шаблонам (regex), чтобы не переводить каждую комбинацию вручную.
"""
from __future__ import annotations

import re

LANG = "ru"

# точные совпадения
TABLE = {
    # окно и верхняя панель
    "Сделай красиво": "Start processing",
    "Цветокоррекция…": "Color grading…",
    "Сначала выберите видео — окно цветокоррекции работает с текущим роликом.":
        "Choose a video first — the color grading window works with the current clip.",
    "Сначала выберите видео на вкладке «Улучшение».":
        "Choose a video on the Enhance tab first.",
    "Кодеки…": "Codecs…",
    "Справка": "Help",
    "Русский": "Russian",
    "Язык": "Language",
    "Язык:": "Language:",
    "Автоконвертер": "Auto converter",
    "Автоконвертер выключен.": "Auto converter is off.",
    "Автоконвертер выключен — файлы открыты в обычном окне для ручной обработки.":
        "Auto converter is off — files are open in the main window for manual processing.",
    "Автоконвертер включён — ярлыки на рабочем столе и в «Отправить» возвращены.":
        "Auto converter enabled — desktop and Send To shortcuts restored.",
    "Автоконвертер выключен — ярлыки убраны в резерв.":
        "Auto converter disabled — shortcuts moved to backup.",
    "Не удалось изменить ярлыки автоконвертера.":
        "Could not change auto converter shortcuts.",
    "Программа для конвертации звука и видео. А также подготовки хромакея":
        "A program for converting audio and video. Also for chroma key preparation.",
    "○ свободно": "○ idle",
    "● работаю": "● working",
    "● считаю маску": "● computing mask",
    "прототип": "prototype",
    # зона перетаскивания
    "Перетащите сюда ваши видео или звуковые файлы — или папку с ними":
        "Drop your video or audio files here — or a folder with them",
    "Перемотка предпросмотра: тяните по полосе": "Preview seek: drag along the bar",
    "Звук: WAV, FLAC, MP3, M4A, OGG · видео: MP4, MOV, QT, MTS, MKV":
        "Audio: WAV, FLAC, MP3, M4A, OGG · video: MP4, MOV, QT, MTS, MKV",
    # шапки колонок
    "Файл": "File",
    "Длина": "Length",
    "Статус": "Status",
    "Убрать из списка": "Remove from list",
    # левая колонка
    "Что сделать с видео": "What to do with video",
    "МР4 для монтажа — «АР»": "MP4 for editing — «AR»",
    "MP4 для монтажа — «АР»": "MP4 for editing — «AR»",
    "Видеохостинг, до 5 ГБ — «YT»": "Video hosting, up to 5 GB — «YT»",
    "Мессенджеры, ~500 МБ (макс 1 ГБ) — «ТГ»": "Messengers, ~500 MB (max 1 GB) — «TG»",
    "Свой размер, МБ": "Custom size, MB",
    "Конвертация в другой формат": "Convert to another format",
    "Сохранить звук": "Save audio",
    # окно «О видео…»
    "О видео…": "About video…",
    "О видео — KeyFlows": "About video — KeyFlows",
    # окно «Подробнее…» для звука
    "Подробнее…": "Details…",
    "Подробнее — KeyFlows": "Details — KeyFlows",
    "Аудиофайл не выбран": "No audio selected",
    "АНАЛИЗ": "ANALYSIS",
    "ОБЛОЖКА": "COVER",
    "Анализ ещё не готов.": "Analysis is not ready yet.",
    "Анализ считается по первым 120 с или по всему файлу, если он короче.":
        "Analysis uses the first 120 seconds, or the whole file if it is shorter.",
    "Громкость": "Loudness",
    "Речь": "Speech",
    "Фон": "Noise floor",
    "Низ (20–120 Гц)": "Low end (20–120 Hz)",
    "0,5–3 кГц": "0.5–3 kHz",
    "3–6 кГц": "3–6 kHz",
    "Сибилянты": "Sibilance",
    "ВЧ": "High frequencies",
    "Основное": "General",
    "Битрейт": "Bitrate",
    "Не удалось прочитать метаданные: ": "Could not read metadata: ",
    "Режим кадров": "Frame mode",
    "CFR — постоянная частота": "CFR — constant frame rate",
    "CFR — постоянная (чересстрочная)": "CFR — constant (interlaced)",
    "VFR — переменная частота": "VFR — variable frame rate",
    "Считаю пакеты…": "Reading packets…",
    "Видео": "Video",
    "средний": "avg",
    "пик": "peak",
    "шаг": "step",
    "Ошибка анализа": "Analysis error",
    "Пакеты": "Packets",
    "ключевых кадров": "keyframes",
    "Ключевых кадров": "Keyframes",
    "Средний GOP": "Average GOP",
    "мин": "min",
    "макс": "max",
    "начало": "start",
    "длительность": "duration",
    "пакетов": "packets",
    "размер": "size",
    "ключевые кадры не найдены": "no keyframes found",
    "показаны первые": "showing first",
    "из": "of",
    "ФАЙЛ": "FILE",
    "Имя": "Name",
    "Путь": "Path",
    "Размер": "Size",
    "Длительность": "Duration",
    "Общий битрейт": "Overall bitrate",
    "Контейнер": "Container",
    "Потоков": "Streams",
    "Теги контейнера": "Container tags",
    "ВИДЕО": "VIDEO",
    "поток": "stream",
    "Кодек": "Codec",
    "Профиль": "Profile",
    "Уровень": "Level",
    "Соотношение сторон": "Aspect ratio",
    "Средняя частота кадров": "Average frame rate",
    "Базовая частота": "Base frame rate",
    "Развёртка": "Scan",
    "Видео не выбрано": "No video selected",
    "Прогрессивная": "Progressive",
    "Верхнее поле первым": "Top field first",
    "Нижнее поле первым": "Bottom field first",
    "При кодировании: прогрессивная убирает чересстрочность; "
    "верхнее/нижнее поле сохраняют развёртку. При копировании "
    "потоков развёртка остаётся как в источнике":
        "When encoding: progressive removes interlacing; "
        "top/bottom field preserve it. Stream copy keeps the source scan.",
    "Краткие параметры выбранного видео": "Short info about the selected video",
    "WebM не поддерживает чересстрочную развёртку — "
    "выберите прогрессивную.":
        "WebM does not support interlaced video — choose progressive.",
    "Пиксельный формат": "Pixel format",
    "Битность": "Bit depth",
    "Субдискретизация": "Chroma subsampling",
    "Цвет": "Color",
    "HDR": "HDR",
    "Метаданные HDR": "HDR metadata",
    "Битрейт потока": "Stream bitrate",
    "Кадров": "Frames",
    "Флаги": "Flags",
    "Теги потока": "Stream tags",
    "АУДИО": "AUDIO",
    "Каналы": "Channels",
    "Частота": "Rate",
    "Формат сэмплов": "Sample format",
    "Биты": "Bits",
    "Название": "Title",
    "СУБТИТРЫ": "SUBTITLES",
    "ДРУГИЕ ПОТОКИ": "OTHER STREAMS",
    "по умолчанию": "default",
    "принудительно": "forced",
    "обложка": "cover",
    "Размер, МБ": "Size, MB",
    "Формат:": "Format:",
    "Битрейт:": "Bitrate:",
    "Частота:": "Rate:",
    "Каналы:": "Channels:",
    "Стерео": "Stereo",
    "Моно": "Mono",
    "Без сжатия": "Lossless",
    "Улучшить видео": "Improve video",
    "Сохранить пресет": "Save preset",
    "Без изменений": "No changes",
    "Свои настройки": "Custom settings",
    "Чуть сочнее": "A bit richer",
    "Контрастнее": "More contrast",
    "Кинематографично": "Cinematic",
    "Мягкий свет для монтажа": "Soft light for editing",
    "Обработать хромакей": "Process chroma key",
    "Динамическая маска": "Dynamic mask",
    "Статическая маска": "Static mask",
    "Редактировать маску": "Edit mask",
    "Сохранить маску": "Save mask",
    "Способ:": "Mode:",
    "Способ маски": "Mask method",
    "Эвристика (цвет)": "Heuristic (color)",
    "Модель фона (выборка кадров)": "Background model (frame sampling)",
    "AI MediaPipe": "AI MediaPipe",
    "AI RVM (медленная)": "AI RVM (slow)",
    "AI RVM ResNet50 (максимальное качество)":
        "AI RVM ResNet50 (maximum quality)",
    "Как программа будет искать человека на кадре. Способ влияет только на динамическую маску; выбор запоминается.":
        "How the program finds the person in each frame. This only affects the dynamic "
        "mask; the choice is remembered.",
    "Быстро, без обучения: экран ищется по зелёному. Может ошибаться на зелёной одежде и в тенях.":
        "Fast, no training: the screen is found by green color. May fail on green "
        "clothes and in shadows.",
    "Строит модель фона по кадрам и ищет человека по движению. Лучше при неровном свете; стартует несколько секунд.":
        "Builds a background model from frames and finds the person by motion. Better "
        "with uneven light; takes a few seconds to start.",
    "Нейросеть находит человека по кадру. Не зависит от цвета экрана и теней. Модель (~244 КБ) скачивается один раз.":
        "A neural network finds the person in each frame. Does not depend on screen "
        "color or shadows. The model (~244 KB) is downloaded once.",
    "Медленная нейросеть RVM лучше держит кисти и руки; кадры считает последовательно. Модель (~15 МБ) скачивается один раз.":
        "The slow RVM neural network keeps hands and fingers better; it processes "
        "frames sequentially. The model (~15 MB) is downloaded once.",
    "Та же RVM, но ResNet50: максимальное качество и ещё медленнее. Модель (~108 МБ) скачивается один раз.":
        "The same RVM but ResNet50: maximum quality and even slower. The model "
        "(~108 MB) is downloaded once.",
    "Применить": "Apply",
    "Проверить": "Check",
    "Скачать модель": "Download model",
    "Перекачать модель": "Download again",
    "Модель уже есть": "Model is present",
    "Проверяю AI…": "Checking AI…",
    "Проверяю RVM…": "Checking RVM…",
    "Проверяю RVM ResNet50…": "Checking RVM ResNet50…",
    "Скачиваю модель…": "Downloading model…",
    "✓ AI готов: модель на месте": "✓ AI ready: model is present",
    "⚠ Нужна модель (~244 КБ) — нажмите «Скачать модель»":
        "⚠ Model needed (~244 KB) — click “Download model”",
    "✗ Модуль MediaPipe не найден в этой сборке": "✗ MediaPipe module is missing in this build",
    "⚠ Файл модели повреждён — нажмите «Перекачать модель»":
        "⚠ Model file is damaged — click “Download again”",
    "⚠ Ошибка проверки AI": "⚠ AI check failed",
    "⚠ AI недоступен": "⚠ AI is unavailable",
    "✓ RVM готов: модель на месте": "✓ RVM ready: model is present",
    "⚠ Нужна модель RVM (~15 МБ) — нажмите «Скачать модель»":
        "⚠ RVM model needed (~15 MB) — click “Download model”",
    "✗ Модуль OpenCV DNN не найден в этой сборке":
        "✗ OpenCV DNN module is missing in this build",
    "⚠ Файл модели RVM повреждён — нажмите «Перекачать модель»":
        "⚠ RVM model file is damaged — click “Download again”",
    "⚠ Ошибка проверки RVM": "⚠ RVM check failed",
    "⚠ RVM недоступен": "⚠ RVM is unavailable",
    "✓ RVM ResNet50 готов: модель на месте":
        "✓ RVM ResNet50 ready: model is present",
    "⚠ Нужна модель RVM ResNet50 (~108 МБ) — нажмите «Скачать модель»":
        "⚠ RVM ResNet50 model needed (~108 MB) — click “Download model”",
    "⚠ Файл модели RVM ResNet50 повреждён — нажмите «Перекачать модель»":
        "⚠ RVM ResNet50 model file is damaged — click “Download again”",
    "⚠ Ошибка проверки RVM ResNet50": "⚠ RVM ResNet50 check failed",
    "⚠ RVM ResNet50 недоступен": "⚠ RVM ResNet50 is unavailable",
    "Модель:": "Model:",
    "В этом окне доступ к сети нужен по кнопке «Скачать модель»; модель проверяется по SHA-256.":
        "This dialog goes online only via the “Download model” button; the model is "
        "verified by SHA-256.",
    "В этой сборке нет модуля MediaPipe — AI-режим недоступен.":
        "This build has no MediaPipe module — the AI mode is unavailable.",
    "В этой сборке нет модуля OpenCV DNN — AI RVM недоступен.":
        "This build has no OpenCV DNN module — AI RVM is unavailable.",
    "Файл модели AI MediaPipe повреждён. Перекачать сейчас?":
        "The AI MediaPipe model file is damaged. Download it again now?",
    "Модель AI MediaPipe не скачана (~244 КБ). Скачать сейчас?":
        "The AI MediaPipe model is not downloaded (~244 KB). Download it now?",
    "Файл модели AI RVM повреждён. Перекачать сейчас?":
        "The AI RVM model file is damaged. Download it again now?",
    "Модель AI RVM не скачана (~15 МБ). Скачать сейчас?":
        "The AI RVM model is not downloaded (~15 MB). Download it now?",
    "Файл модели AI RVM ResNet50 повреждён. Перекачать сейчас?":
        "The AI RVM ResNet50 model file is damaged. Download it again now?",
    "Модель AI RVM ResNet50 не скачана (~108 МБ). Скачать сейчас?":
        "The AI RVM ResNet50 model is not downloaded (~108 MB). Download it now?",
    "RVM считает кадры последовательно и медленнее MediaPipe; зато лучше держит руки.":
        "RVM processes frames sequentially and slower than MediaPipe, but keeps "
        "hands better.",
    "ResNet50 — та же RVM, но тяжелее и примерно в 2,4 раза медленнее MobileNetV3; модель ~108 МБ.":
        "ResNet50 is the same RVM but heavier and about 2.4 times slower than "
        "MobileNetV3; the model is ~108 MB.",
    "Не удалось скачать модель:": "Could not download the model:",
    "Как искать человека на кадре: эвристика, модель фона или AI MediaPipe":
        "How to find the person in a frame: heuristic, background model or AI MediaPipe",
    "Как искать человека на кадре: эвристика, модель фона, AI MediaPipe или RVM":
        "How to find the person in a frame: heuristic, background model, AI MediaPipe or RVM",
    "Пипетка": "Eyedropper",
    "Сброс": "Reset",
    # средняя колонка
    "Кто кодирует": "Encoder",
    "Разрешение": "Resolution",
    "Формат результата": "Result format",
    "Битрейт, кбит/с": "Bitrate, kbps",
    "Авто (исходник)": "Auto (source)",
    "Как в исходнике": "Same as source",
    "Целевая высота кадра. Больше или меньше исходника — масштабирование Lanczos; 2160p — 4K UHD, 1440p — 2K QHD.":
        "Target frame height. Above or below the source — Lanczos scaling; 2160p — 4K UHD, 1440p — 2K QHD.",
    "Цвет каналов": "Channel color",
    "Маска": "Mask",
    # правая колонка
    "Анализ": "Analysis",
    "Кликайте по краю экрана, ПКМ — убрать точку": "Click along the screen edge, right click — remove a point",
    # настройки изображения
    "Настройки изображения": "Image settings",
    "Яркость": "Brightness",
    "Контраст": "Contrast",
    "Насыщенность": "Saturation",
    "Света": "Highlights",
    "Тени": "Shadows",
    "Красный": "Red",
    "Зелёный": "Green",
    "Синий": "Blue",
    "Температура": "Temperature",
    "Оттенок": "Tint",
    "Насыщенность": "Saturation",
    "Экспозиция": "Exposure",
    "Контрастность": "Contrast",
    "Подсветка": "Fill light",
    "Тени": "Shadows",
    "Белые": "Whites",
    "Чёрные": "Blacks",
    "Растушёвка": "Feather",
    "Граница": "Border",
    # кнопки
    "Открыть папку": "Open folder",
    "В «Улучшение» →": "To Enhance →",
    "В «Видео» →": "To Video →",
    "Передать выбранный файл или готовый результат в «Улучшение» (Ctrl+Shift+E)":
        "Hand off the selected file or finished result to Enhance (Ctrl+Shift+E)",
    "Идёт работа — дождитесь её окончания.":
        "Work in progress — wait for it to finish.",
    "Файл не найден: ": "File not found: ",
    "Это не видеофайл.": "This is not a video file.",
    "Не удалось прочитать видео: ": "Could not read the video: ",
    "Сначала выберите видео в списке.": "Choose a video in the list first.",
    "Неизвестная вкладка для передачи видео.":
        "Unknown tab for video handoff.",
    "Передано в «Улучшение»: ": "Sent to Enhance: ",
    "Передано в «Видео»: ": "Sent to Video: ",
    "Остановить": "Stop",
    "Останавливаю…": "Stopping…",
    "Обрабатываю…": "Processing…",
    "Готово": "Done",
    "готово": "done",
    "Файлов в очереди: 0": "Files in queue: 0",
    "Файлов в очереди: 1": "Files in queue: 1",
    # статусы
    "Остановлено": "Stopped",
    "Останавливаю обработку…": "Stopping processing…",
    "Готово. Видео лежит рядом с исходником.": "Done. The video is next to the source file.",
    "Готово. Результат лежит рядом с исходником, строю кривую результата…":
        "Done. The result is next to the source file, building the curve…",
    "Обрабатываю видео…": "Processing video…",
    "обрабатываю…": "processing…",
    "до обработки": "before processing",
    "после обработки": "after processing",
    "кадр появится после выбора видео": "the frame appears after choosing a video",
    "ищу экран…": "looking for the screen…",
    # шаги
    "Читаю файл": "Reading file",
    "Считаю маску": "Building mask",
    "Извлекаю звук": "Extracting audio",
    "Кодирую видео": "Encoding video",
    "проход 1 из 2": "pass 1 of 2",
    "проход 2 из 2": "pass 2 of 2",
    "Проверяю размер": "Checking size",
    "Проходов под размер:": "Passes to fit size:",
    "1 — один проход. Если файл не уложится в размер, повтора не будет.":
        "1 — one pass. If the file is still over the target, there is no retry.",
    "До 2 проходов, чтобы уложиться в размер. Если после первого файл больше цели, будет второй проход с меньшим битрейтом. При ручном битрейте всегда один проход.":
        "Up to 2 passes to fit the target. If the first pass is still too large, a second pass uses a lower bitrate. Manual bitrate always runs one pass.",
    "«Авто» — подбор под размер. Введите число — размер станет «Авто», кодирование пойдёт одним проходом с этим битрейтом.":
        "“Auto” fits the target size. Enter a number — size becomes “Auto” and encoding runs one pass at that bitrate.",
    "Сохраняю звук…": "Saving audio…",
    "Звук сохранён рядом с исходником.": "Audio saved next to the source.",
    "Готово. Звук лежит рядом с исходником.": "Done. The audio is next to the source.",
    # сообщения ядра
    "  копирую видео и звук без перекодирования…": "  copying video and audio without re-encoding…",
    "  считаю динамическую маску по кадрам…": "  building the dynamic mask frame by frame…",
    "  считаю динамическую маску по зелёному…": "  building the dynamic mask by green color…",
    "  считаю нейросетевую маску MediaPipe…": "  building the MediaPipe neural mask…",
    "  статическая маска по контуру…": "  static mask from the outline…",
    "  длинное видео — запускаю конвейер по кускам…": "  long video — starting the segment pipeline…",
    "    маску построить не удалось — продолжаю без неё":
        "    could not build the mask — continuing without it",
    "    потоки не завелись — считаю в один поток": "    workers failed — computing in one thread",
    # диалоги
    "Сначала выберите видеофайл.": "Choose a video file first.",
    "Сначала перетащите видеофайл в окно.": "Drop a video file into the window first.",
    "Сначала перетащите звуковой файл в окно.": "Drop an audio file into the window first.",
    "Статическая маска: рисуем контур по умолчанию — правьте узлы.":
        "Static mask: default outline drawn — edit the nodes.",
    "Хромакей выключен — маски сброшены.": "Chroma key is off — masks reset.",
    "Цвет пипетки сброшен — беру средний цвет экрана.":
        "Eyedropper color reset — using the average screen color.",
    "Контур маски сохранён": "Mask outline saved",
    "Выход": "Exit",
    "Сохранить настройки и закрыть программу": "Save settings and close the program",
    "Сброс": "Reset",
    "Сбросить все настройки?": "Reset all settings?",
    # окно «Кодеки»
    "Закрыть": "Close",
    "Кодеки": "Codecs",
    "Кодеки — KeyFlows": "Codecs — KeyFlows",
    "Что умеет эта копия программы": "What this copy of the program can do",
    "Обновление FFmpeg использует сайт gyan.dev, проверка "
    "SHA-256. Встроенный ffmpeg остаётся запасным.":
        "FFmpeg updates use gyan.dev with a "
        "SHA-256 check. The built-in ffmpeg stays as a fallback.",
    "Обновление ffmpeg — только в Windows. Здесь работает встроенный ffmpeg или "
    "ffmpeg из системы.":
        "Updating ffmpeg works in Windows only. Here the built-in ffmpeg or the "
        "system ffmpeg is used.",
    "Компонент": "Component",
    "Есть": "Yes",
    "Версия": "Version",
    "Для чего": "What for",
    "Проверить обновление": "Check for updates",
    "Обновить ffmpeg": "Update ffmpeg",
    "Вернуть встроенный": "Back to built-in",
    "Отмена": "Cancel",
    "Спрашиваю gyan.dev, какой выпуск последний…": "Asking gyan.dev which release is the latest…",
    "Скачиваю ffmpeg с gyan.dev (около 100 МБ)…": "Downloading ffmpeg from gyan.dev (about 100 MB)…",
    "Не получилось: с кодеками уже идёт другая операция — дождитесь её конца":
        "Failed: another codecs operation is running — wait for it to finish",
    "Скачанный ffmpeg удалён, работает встроенный.":
        "The downloaded ffmpeg was removed, the built-in one is in use.",
    "Работает встроенный ffmpeg; часть скачанных файлов занята и будет удалена при "
    "следующем нажатии.":
        "The built-in ffmpeg is in use; some downloaded files are busy and will be "
        "removed on the next press.",
    "Скачанный ffmpeg занят и остаётся включённым. Закройте программы, которые его "
    "используют, и нажмите ещё раз.":
        "The downloaded ffmpeg is busy and stays enabled. Close the programs that use "
        "it and press again.",
    "Не удалось удалить active.json. Работает встроенный ffmpeg.":
        "Could not remove active.json. The built-in ffmpeg is in use.",
    # строки таблицы «Кодеки»
    "перетаскивание файлов в окно": "dragging files into the window",
    "расчёт маски и обработка звука": "mask computation and audio processing",
    "предпросмотр кадра, заливка маски": "frame preview, mask fill",
    "динамическая маска по кадрам": "dynamic mask frame by frame",
    "видео и звук: чтение и запись": "video and audio: reading and writing",
    "видео: MP4, MOV, MKV через видеокарту": "video: MP4, MOV, MKV via GPU",
    "видео: MP4, MOV, MKV на процессоре": "video: MP4, MOV, MKV on CPU",
    "видео: WebM": "video: WebM",
    "звук: MP4, MOV, MKV": "audio: MP4, MOV, MKV",
    "звук: WebM": "audio: WebM",
    "звук: MP3": "audio: MP3",
    "звук: OGG": "audio: OGG",
    "звук: FLAC": "audio: FLAC",
    "звук: WAV 24 бита": "audio: WAV 24 bit",
    "звук: WAV 16 бит": "audio: WAV 16 bit",
    "звук: AIFF 24 бита": "audio: AIFF 24 bit",
    "чтение: H.264 (MP4, MTS)": "reading: H.264 (MP4, MTS)",
    "чтение: H.265 (MP4, MTS)": "reading: H.265 (MP4, MTS)",
    "чтение: MPEG-4 (AVI)": "reading: MPEG-4 (AVI)",
    "чтение: AC-3 (MTS)": "reading: AC-3 (MTS)",
    "чтение: E-AC-3 (MTS)": "reading: E-AC-3 (MTS)",
    "чтение: PCM Blu-ray (MTS)": "reading: PCM Blu-ray (MTS)",
    # окно «Справка»
    "Справка — KeyFlows": "Help — KeyFlows",
    "звук → шестерёнка → кинолента: обработка звука и видео":
        "sound → gear → film strip: audio and video processing",
    "Открыть README": "Open README",
    "Файл README.md не найден рядом с программой.":
        "README.md was not found next to the program.",
}

# шаблоны: (регулярка на русское сообщение, шаблон английского)
PATTERNS = [
    (r"^маска: (\d+) кадров, потоков: (\d+)$", r"mask: \1 frames, \2 threads"),
    (r"^кодирую \((.+)\), (.+)$", r"encoding (\1), \2"),
    (r"^Обрабатываю (.+)… \((\d+) из (\d+)\)$", r"Processing \1… (\2 of \3)"),
    (r"^Готово с ошибками: (\d+) из (\d+) — подробности в журнале$",
     r"Done with errors: \1 of \2 — see the log"),
    (r"^Готово: (.+) — оранжевая кривая, как стало$",
     r"Done: \1 — orange curve shows the result"),
    (r"^Анализ готов: (.+)$", r"Analysis ready: \1"),
    (r"^Не удалось разобрать: (.+)$", r"Could not analyse: \1"),
    (r"^Не получилось: (.+)$", r"Failed: \1"),
    (r"^ОШИБКА (.+)?: (.+)$", r"ERROR \1: \2"),
    (r"^Остановлено пользователем$", r"Stopped by user"),
    (r"^вышло (\d+) МБ — многовато, пережимаю…$",
     r"result is \1 MB — too much, re-encoding…"),
    (r"^конвейер: (\d+) кусков по (.+) мин, (\d+) кбит/с$",
     r"pipeline: \1 segments of \2 min, \3 kbps"),
    (r"^(.+): белого %", r"\1: white %"),
    (r"^потоки не завелись \((.+)\) — считаю в один поток$",
     r"workers failed (\1) — computing in one thread"),
    (r"^Цвет заливки: R(\d+) G(\d+) B(\d+)$", r"Fill color: R\1 G\2 B\3"),
    (r"^Пресет «(.+)» сохранён$", r"Preset «\1» saved"),
    (r"^Не удалось сохранить контур: (.+)$", r"Could not save the outline: \1"),
    # окно «Кодеки»
    (r"^Скачано (.+) из (.+)$", r"Downloaded \1 of \2"),
    (r"^Есть новее: ffmpeg (.+) \(сейчас (.+)\)\. Нажмите «Обновить ffmpeg»\.$",
     r"Newer available: ffmpeg \1 (now \2). Press «Update ffmpeg»."),
    (r"^Обновлять не нужно: ffmpeg (.+) — последний выпуск \((.+)\)\.$",
     r"No update needed: ffmpeg \1 is the latest release (\2)."),
    (r"^Готово: включён ffmpeg (.+)\. Встроенный остаётся запасным\.$",
     r"Done: ffmpeg \1 is now in use. The built-in one stays as a fallback."),
    (r"^(.+) · встроенный$", r"\1 · built-in"),
    (r"^(.+) · скачанный$", r"\1 · downloaded"),
    (r"^Не удалось открыть файл: (.+)$", r"Could not open the file: \1"),
]

COMPILED = [(re.compile(ru), en) for ru, en in PATTERNS]

# замена отдельных слов и кусков внутри строки
SUBST = [
    ("План:", "Plan:"),
    ("Итог:", "Result:"),
    ("Улучшения:", "Improvements:"),
    ("Имя файла:", "File name:"),
    ("Файл:", "File:"),
    ("в видео нет звуковой дорожки", "the video has no audio track"),
    ("без сжатия", "lossless"),
    ("копирую потоки в MP4 — быстро, без потерь",
     "copy streams into MP4 — fast and lossless"),
    ("копирую потоки в MP4 — быстро и без потери качества",
     "copy streams into MP4 — fast and lossless"),
    ("кадр в предпросмотре — как будет", "preview frame — as it will be"),
    ("динамическая маска", "dynamic mask"),
    ("статическая маска", "static mask"),
    ("хромакей", "chroma key"),
    ("Контраст", "Contrast"),
    ("Насыщенность", "Saturation"),
    ("Яркость", "Brightness"),
    ("Света", "Highlights"),
    ("Тени", "Shadows"),
    ("Файлов в очереди:", "Files in queue:"),
    ("Программа для конвертации звука и видео. А также подготовки хромакея",
     "A program for converting audio and video. Also for chroma key preparation."),
    ("○ свободно", "○ idle"),
    ("● работаю", "● working"),
    ("● считаю маску", "● computing mask"),
    ("Частота кадров:", "Frame rate:"),
    ("интерполяция движения", "motion interpolation"),
    ("повторы кадров", "frame duplication"),
    ("отбор кадров", "frame dropping"),
    ("нужна прогрессивная развёртка", "progressive scan required"),
    ("к/с", "fps"),
    # фрагменты строки плана и итога
    ("копирую потоки в MP4 — быстро, без потерь",
     "copying streams into MP4 — fast and lossless"),
    ("копирую потоки — быстро, без потерь",
     "copying streams — fast and lossless"),
    ("копирование потоков без перекодирования",
     "stream copy without re-encoding"),
    ("перекодирую под MP4 — копирование недоступно (улучшения, маски, вырезка, уменьшение разрешения или другой кодек)",
     "re-encoding to MP4 — stream copy unavailable (improvements, masks, cuts, lower resolution, or another codec)"),
    ("Развёртка: как в источнике", "Scan: same as source"),
    ("Развёртка:", "Scan:"),
    ("прогрессивная", "progressive"),
    ("верхнее поле первым", "top field first"),
    ("нижнее поле первым", "bottom field first"),
    ("WebM не поддерживает чересстрочную", "WebM does not support interlaced"),
    ("CPU x264: NVENC не умеет", "CPU x264: NVENC does not support it"),
    ("конвертирую в", "converting to"),
    ("ручной битрейт", "manual bitrate"),
    ("битрейт задан вручную", "manual bitrate set"),
    ("один проход", "single pass"),
    ("проходов: до", "passes: up to"),
    ("проходов:", "passes:"),
    ("размер: Авто", "size: Auto"),
    ("сохранить звук —", "keep audio —"),
    ("без звука", "no audio"),
    ("звук ", "audio "),
    ("стерео", "stereo"),
    ("моно", "mono"),
    ("цветокоррекция: человек + фон", "color grading: person + background"),
    ("цветокоррекция", "color grading"),
    ("потоки скопированы", "streams copied"),
    ("перекодировано", "re-encoded"),
    ("(звук)", "(audio)"),
    ("параметры уточняются после чтения файла…",
     "parameters will be refined after reading the file…"),
    ("в этом видео нет звуковой дорожки", "this video has no audio track"),
]


TABLE.update({
    "Статическая маска включена.": "Static mask enabled.",
    "Обновить KeyFlows…": "Check for KeyFlows updates…",
    "Проверить версию FFmpeg": "Check FFmpeg version",
    "Проверяю…": "Checking…",
    "Новых версий нет.": "You are up to date.",
    "Открыть официальный выпуск на GitHub для скачивания?": "Open the official release on GitHub to download it?",
    "Не удалось проверить обновления KeyFlows. Повторите позже.": "Could not check for KeyFlows updates. Try again later.",
    "Нет читаемого видеопотока": "No readable video stream",
    "Задайте контур для файла": "Draw a mask for this file",
    "Не удалось сохранить контур. Правка осталась в памяти окна": "Mask kept in memory. Could not save it",
    "Контур маски сохранён": "Mask outline saved",
    "контур задан": "Outline set",
    "CPU (x264) — качественнее": "CPU (x264) — higher quality",
    "Скачать видео…": "Download video…",
    "Скачать видео": "Download video",
    "Скачать видео — KeyFlows": "Download video — KeyFlows",
    "Ссылка на видео": "Video URL",
    "Вставить": "Paste",
    "Очистить": "Clear",
    "Качество": "Quality",
    "Куда сохранять": "Save to",
    "Обзор…": "Browse…",
    "Выбрать…": "Choose…",
    "Скачать": "Download",
    "Отменить загрузку": "Cancel download",
    "Открыть видео": "Open video",
    "В «Улучшение» →": "To Enhance →",
    "В «Видео» →": "To Video →",
    "Вставьте ссылку и нажмите «Скачать».": "Paste a URL and click Download.",
    "Если у ролика нет выбранного качества, скачается лучшее доступное, но не выше предела.": "The best available quality up to your selected limit will be used.",
    "Cookies.txt (необязательно, если сайт требует вход):": "Cookies.txt (optional, for sign-in):",
    "Войти через браузер, где вы уже вошли в нужный сайт:": "Use a browser already signed in to the site:",
    "Частота кадров": "Frame rate",
    "Как:": "How:",
    "Повторы кадров": "Frame duplication",
    "Интерполяция движения": "Motion interpolation",
    "24 к/с": "24 fps",
    "25 к/с": "25 fps",
    "30 к/с": "30 fps",
    "50 к/с": "50 fps",
    "60 к/с": "60 fps",
    "Своя…": "Custom…",
    "Частота кадров: укажите число от 1 до 240, например 30 или 29.97.":
        "Frame rate: enter a number from 1 to 240, for example 30 or 29.97.",
    "Частота кадров: не распознан выбор. Выберите значение из списка.":
        "Frame rate: unrecognized choice. Pick a value from the list.",
    "Частота кадров: допустимо от 1 до 240 к/с.":
        "Frame rate: allowed range is 1 to 240 fps.",
    "Смена частоты кадров работает только с прогрессивной развёрткой. Выберите «Прогрессивная».":
        "Changing the frame rate works only with progressive scan. Choose «Progressive».",
    "Убрать шум (De-Noise)": "Reduce noise",
    "Приглушить вдохи и чмоки": "Reduce breaths and mouth clicks",
    "Сделать стерео": "Convert to stereo",
    "Убрать шипящие (De-Esser)": "Reduce sibilance",
    "Нормализация": "Normalization",
    "По пику (−1 дБ)": "Peak (−1 dB)",
    "Громкость (после нормализации)": "Volume after normalization",
    "Сила обработки": "Processing strength",
    "Мягко": "Light",
    "Средне": "Medium",
    "Сильно": "Strong",
    "Что сделать": "Processing options",
    "▶ До": "▶ Before",
    "▶ После": "▶ After",
    "◀ −5 с": "◀ −5 s",
    "+5 с ▶": "+5 s ▶",
    "Эквалайзер": "Equalizer",
    "Маркер 1": "Marker 1",
    "Маркер 2": "Marker 2",
    "Маска: вкл": "Mask on",
    "Маска: выкл": "Mask off",
    "−1 кадр": "−1 frame",
    "+1 кадр": "+1 frame",
    "Цвет и свет": "Color and light",
    "Баланс белого": "White balance",
    "нейтрально · можно выбрать точку": "Neutral · pick a point",
    "Температура:": "Temperature:",
    "Оттенок:": "Tint:",
    "Освещение": "Lighting",
    "Экспозиция:": "Exposure:",
    "Контрастность:": "Contrast:",
    "Подсветка:": "Fill light:",
    "Белые:": "Whites:",
    "Чёрные:": "Blacks:",
    "Перетащите файл — здесь появятся параметры и план.": "Drop a file to see its details and processing plan.",
    "Перетащите видеофайл — покажу параметры и план сжатия.": "Drop a video to see its details and compression plan.",
    "Список пуст — перетащите файл или нажмите на рамку": "Drop a file or click the frame to add one",
    "опрашиваю компьютер…": "Reading system information…",
    "0 дБ": "0 dB",
    "ЦП 0%": "CPU 0%",
    "ГП —": "GPU —",
    "Редактировать маску": "Edit mask",
    "Сохранить контур": "Save outline",
    "Сбер": "Sber",
    "Cookies читаются локально при нажатии «Скачать» и передаются только сайту этого видео; войдите на нужный сайт (YouTube, Instagram и др.) в выбранном браузере. Профиль yt-dlp выбирает автоматически.": "Cookies are read locally when you click Download. Sign in to the site (YouTube, Instagram, etc.) in the selected browser. yt-dlp selects the profile automatically.",
    "KeyFlows использует официальный yt-dlp с открытым кодом. Приватные видео и платный контент без ваших cookies не обходятся; DRM не поддерживается.": "KeyFlows uses the open-source yt-dlp downloader. Access restrictions apply. DRM is not supported.",
    "Вставьте ссылку на один публичный ролик. Плейлисты не скачиваются. Видео сохраняется локально с лучшим доступным качеством до выбранного предела; если 1080p у ролика нет — будет выбрано лучшее, что есть.": "Paste a link to a single public video. Playlists are not supported. The best quality within your limit will be saved locally.",
    "Например: https://www.youtube.com/watch?v=…  ·  https://rutube.ru/video/…  ·  https://vk.com/video…  ·  https://www.facebook.com/…/videos/…  ·  https://x.com/…/status/…  ·  https://www.reddit.com/…  ·  https://www.instagram.com/reel/…": "Examples: https://www.youtube.com/watch?v=…  ·  https://rutube.ru/video/…  ·  https://vk.com/video…  ·  https://www.facebook.com/…/videos/…  ·  https://x.com/…/status/…  ·  https://www.reddit.com/…  ·  https://www.instagram.com/reel/…",
})

# Строки, которые видны в окнах и обновляются уже после их построения.
TABLE.update({
    # язык, развёртка, пресеты и форматы
    "Русский": "Russian",
    "Авто": "Auto",
    "Прогрессивная": "Progressive",
    "Верхнее поле первым": "Top field first",
    "Нижнее поле первым": "Bottom field first",
    "прогрессивная": "progressive",
    "чересстрочная": "interlaced",
    "верхнее поле первым": "top field first",
    "нижнее поле первым": "bottom field first",
    "неизвестно": "unknown",
    "Плоско": "Flat",
    "Речь": "Speech",
    "Подкаст": "Podcast",
    "Яснее": "Clearer",
    "Мягкий верх": "Soft highs",
    "Теплее": "Warmer",
    "Телефон": "Phone",
    "WAV 24 бит": "WAV 24-bit",
    "WAV 16 бит": "WAV 16-bit",
    "MP3 320 кбит": "MP3 320 kbps",
    "AIFF 24 бит": "AIFF 24-bit",
    # подписи ползунков и каналов
    "Красный": "Red",
    "Зелёный": "Green",
    "Синий": "Blue",
    "Красный:": "Red:",
    "Зелёный:": "Green:",
    "Синий:": "Blue:",
    # очередь и холст
    "готов": "ready",
    "готово": "done",
    "ошибка": "error",
    "исходник": "source",
    "план": "plan",
    "результат": "result",
    "вход": "input",
    "до обработки": "before processing",
    "после обработки": "after processing",
    "свои настройки": "custom settings",
    # анализ звука
    "речь": "speech",
    "фон": "noise floor",
    "низ": "rumble",
    "0,5–3 кГц": "0.5–3 kHz",
    "3–6 кГц": "3–6 kHz",
    "шумодав": "denoise",
    "де-эссер": "de-esser",
    "вдохи": "breaths",
    "срез гула": "rumble cut",
    "шумодав сильнее": "stronger denoise",
    "стерео": "stereo",
    "норма −1 дБ": "normalize to −1 dB",
    "без нормализации": "no normalization",
    "Сделаю:": "Will do:",
    "с": "s",
    "громк.": "vol.",
    # состояние баланса белого и подсказки
    "Кликните по серому или белому участку кадра": "Click a gray or white area of the frame",
    "Сначала выберите видео — появится кадр для выбора точки.":
        "Select a video first — a frame will appear for picking a point.",
    "ищу экран…": "looking for the screen…",
    "Кликайте по краю экрана, ПКМ — убрать точку":
        "Click the screen edge; right-click removes a point",
    # загрузчик
    "1080p — рекомендуется (Full HD)": "1080p — recommended (Full HD)",
    "720p — легче и меньше": "720p — lighter and smaller",
    "480p — компактно": "480p — compact",
    "Оригинал — как у источника (размер и ориентация)":
        "Original — same as source (size and orientation)",
    "Не использовать": "Do not use",
    # кодеки
    "Бесплатные модели ИИ…": "Free AI models…",
    "встроенный": "built-in",
    "скачанный": "downloaded",
    # бесплатные модели
    "Бесплатные модели ИИ — KeyFlows": "Free AI models — KeyFlows",
    "Бесплатные открытые модели ИИ": "Free open-source AI models",
    "Модель": "Model",
    "Веса": "Weights",
    "Для чего": "Purpose",
    "Лицензия": "License",
    "Состояние": "State",
    "не скачана": "not downloaded",
    "✓ установлена": "✓ installed",
    "Real-ESRGAN General — универсальная": "Real-ESRGAN General — universal",
    "Real-ESRGAN Anime — рисунки 2D": "Real-ESRGAN Anime — 2D artwork",
    "Real-ESRGAN Anime Video x2 — быстрая": "Real-ESRGAN Anime Video x2 — fast",
    "Реальное видео: детали, шум; может менять буквы":
        "Real footage: detail, noise; may redraw text",
    "Только рисованная анимация 2D; не для камеры":
        "Drawn 2D animation only; not for camera footage",
    "Быстрая для аниме-видео 2D; не для людей":
        "Fast 2D anime video; not for live-action people",
    "Real-ESRGAN работает локально и НЕ требует Topaz Video. Это медленные покадровые модели; они могут менять мелкие буквы и узоры. Сначала посмотрите пробу или короткий отрезок.":
        "Real-ESRGAN runs locally and does NOT require Topaz Video. These are slow frame-by-frame models; they may redraw small letters and patterns. Preview a still or a short clip first.",
    "Веса не входят в KeyFlows.exe. Нажмите «Скачать выбранную» — архив (43.4 МБ) загрузится с официального релиза Real-ESRGAN на GitHub и будет проверен по SHA-256. Повторные модели берутся из уже скачанного архива.":
        "The weights are not included in KeyFlows.exe. Click “Download selected” — the archive (43.4 MB) will be downloaded from the official Real-ESRGAN GitHub release and verified by SHA-256. Later models are taken from the already downloaded archive.",
    "Лицензия Real-ESRGAN: BSD-3-Clause · движок ncnn-Vulkan, авторы Xintao Wang и сообщество Real-ESRGAN":
        "Real-ESRGAN license: BSD-3-Clause · ncnn-Vulkan engine, by Xintao Wang and the Real-ESRGAN community",
    "Открыть папку": "Open folder",
    "Скачать все": "Download all",
    "Скачать выбранную": "Download selected",
    "Удалить выбранную": "Delete selected",
    # пакетная очередь улучшения
    "Пакетная очередь улучшения — KeyFlows": "Enhancement batch queue — KeyFlows",
    "Пакетная очередь улучшения": "Enhancement batch queue",
    "бесплатная открытая · без Topaz": "free open model · no Topaz",
    "цвет нейтральный": "neutral color",
    "свои настройки «Цвет и свет»": "custom Color and light settings",
    "каждый файл целиком": "each file in full",
    "ожидает": "○ waiting",
    "улучшается": "● enhancing",
    "фрагмент": "✓ fragment saved",
    "не читается": "✗ unreadable",
    "остановлено": "■ stopped, not started",
    "отменено": "■ cancelled, no file",
    # окно «О видео…» и «Подробнее…»
    "Пакетов": "Packets",
    "GOP считается по ключевым пакетам; типы I/P/B не декодируются. CFR/VFR определяется по avg_frame_rate/r_frame_rate и признаку чересстрочности.":
        "GOP is calculated from key packets; I/P/B frame types are not decoded. CFR/VFR is determined from avg_frame_rate/r_frame_rate and the interlacing flag.",
    "чересстрочная, top first (tt)": "interlaced, top first (tt)",
    "чересстрочная, bottom first (bb)": "interlaced, bottom first (bb)",
    "чересстрочная, top first (tb)": "interlaced, top first (tb)",
    "чересстрочная, bottom first (bt)": "interlaced, bottom first (bt)",
    "4:0:0 (без цветности)": "4:0:0 (no chroma)",
    "CFR — постоянная частота": "CFR — constant frame rate",
    "CFR — постоянная (чересстрочная)": "CFR — constant (interlaced)",
    "VFR — переменная частота": "VFR — variable frame rate",
    "Стерео": "Stereo",
    "Моно": "Mono",
    "Низ (20–120 Гц)": "Rumble (20–120 Hz)",
    "Сибилянты": "Sibilance",
    "ВЧ": "HF",
    "Потоков": "Streams",
    "Громкость": "Loudness",
    "AI RVM (медленная)": "AI RVM (slow)",
    "AI RVM ResNet50 (максимальное качество)": "AI RVM ResNet50 (maximum quality)",
    "Б": "B",
})

TABLE.update({
    # всплывающие подсказки звуковой вкладки
    "Сила де-эссера: сколько снимать с резких «с» и «ш». 0 % — не трогать, 100 % — резать смело":
        "De-esser amount: how much to remove from harsh «s» and «sh» sounds. 0% — leave alone, 100% — cut boldly",
    "Поднимает запись так, чтобы самый громкий пик встал на −1 дБ: динамика сохраняется целиком":
        "Raises the recording so the loudest peak reaches −1 dB: dynamics are preserved",
    "Громкость уже после нормализации: 0 — как есть, вверх — громче (пики держит лимитер), вниз — тише":
        "Volume after normalization: 0 — as is, up — louder (limiter controls peaks), down — quieter",
    "В каком формате сохранить результат: WAV 24 и 16 бит, FLAC, MP3 320, M4A 256, OGG, Opus 160, AIFF 24":
        "Output format: WAV 24 and 16-bit, FLAC, MP3 320, M4A 256, OGG, Opus 160, AIFF 24",
    "Слушать исходный файл": "Play the source file",
    "Слушать готовый файл (после обработки)": "Play the processed file",
    "Остановить прослушивание": "Stop playback",
    "Уровень сигнала при прослушивании: белая черта — пик":
        "Signal level during playback: white line — peak",
    "Назад на 5 секунд": "Back 5 seconds",
    "Пауза и продолжение": "Pause and resume",
    "Вперёд на 5 секунд": "Forward 5 seconds",
    "Перемотка: тяните мышью по полосе": "Seek: drag along the bar",
    "Спектр: голубая кривая — исходник, зелёная — как будет после обработки, оранжевая — готовый файл":
        "Spectrum: blue curve — source, green — planned result, orange — finished file",
    "Анализ файла: чем дальше полоса, тем ближе разбор":
        "File analysis: the fuller the bar, the closer to completion",
    "Частоты по вертикали, время по горизонтали: ярче — громче. Показывается вход или результат":
        "Frequency vertically, time horizontally: brighter means louder. Shows input or result",
    "Метаданные звука: контейнер, кодек, частота, каналы, биты, теги и подробный анализ файла":
        "Audio metadata: container, codec, sample rate, channels, bits, tags and detailed analysis",
    "Краткая информация и анализ выбранного звука":
        "Summary and analysis of the selected audio",
    "Готовые наборы: Речь, Подкаст, Яснее, Мягкий верх, Телерее, Телефон":
        "Presets: Speech, Podcast, Clearer, Soft highs, Warmer, Phone",
    "Тяните ползунки мышью (±15 дБ), двойной клик — сбросить полосу":
        "Drag the sliders (±15 dB); double-click resets a band",
    "Насколько смело действовать: сила шумодава, эквалайзера и приглушения вдохов":
        "How strong the effect is: denoise, equalizer and breath reduction",
    "Шумоподавление: уходят гул, ветер и шипение в паузах":
        "Noise reduction: removes rumble, wind and hiss in pauses",
    "Всё, что тише речи, плавно приглушается (вдохи, чмоки). Длина файла не меняется":
        "Everything quieter than speech is gently attenuated (breaths, mouth clicks). File length unchanged",
    "Моно дублируется в оба канала; стерео остаётся стерео":
        "Mono is copied to both channels; stereo stays stereo",
    "Де-эссер смягчает резкие «с», «з», «ц» и «ш», «щ», не трогая остальной спектр: голос остаётся живым, но свист не режет слух":
        "De-esser softens harsh «s», «z», «ts», «sh», «sch» without touching the rest of the spectrum: the voice stays natural and the hiss no longer hurts",
    # всплывающие подсказки главного окна
    "Язык интерфейса / Interface language": "Interface language",
    "Что за кодировщики есть и какие использует программа":
        "Which codecs are available and which ones the program uses",
    "Загрузчик видео: YouTube, Rutube, VK Video, Facebook. По умолчанию до 1080p":
        "Video downloader: YouTube, Rutube, VK Video, Facebook. Up to 1080p by default",
    "Как пользоваться программой": "How to use the program",
    "Вернуть все настройки к заводским": "Reset all settings to defaults",
    "Процессор, число потоков, объём памяти и видеокарта":
        "CPU, thread count, memory and graphics card",
    "Загрузка процессора прямо сейчас": "Current CPU usage",
    "Загрузка видеокарты прямо сейчас (если доступна nvidia-smi)":
        "Current GPU usage (if nvidia-smi is available)",
    "График за последние ~2 минуты: оранжевый — процессор, синий — видеокарта (если доступна nvidia-smi).":
        "Usage over the last ~2 minutes: orange — CPU, blue — GPU (if nvidia-smi is available).",
    "Перетащите файлы или папку прямо сюда; клик по рамке — выбрать файлы в проводнике":
        "Drag files or a folder here; click the frame to pick files in Explorer",
    "Список файлов в очереди. Выберите файл и нажмите «Убрать из списка» или клавишу Delete":
        "File queue. Select a file and click “Remove from list” or press Delete",
    "Убрать выбранный файл из списка — сам файл на диске остаётся нетронутым":
        "Remove the selected file from the list — the file on disk stays untouched",
    "Начать обработку; пока идёт работа — красная кнопка «Остановить»":
        "Start processing; while running, this is the red “Stop” button",
    "Показать папку, куда легли готовые файлы":
        "Show the folder with finished files",
    "Общий прогресс обработки в процентах": "Overall processing progress in percent",
    "Журнал: что сделано, что пропущено и почему":
        "Log: what was done, what was skipped and why",
    "Вкладка «Аудио»: своя очередь, настройки и спектр":
        "Audio tab: its own queue, settings and spectrum",
    "Вкладка «Видео»: своя очередь, настройки и предпросмотр":
        "Video tab: its own queue, settings and preview",
    "Вкладка «Улучшение»: ИИ-улучшайзер видео со шторкой до/после":
        "Enhance tab: AI video enhancer with a before/after curtain",
    "Автоконвертер: включён — файлы с ярлыка превращаются сразу; выключен — ярлыки убираются, а файлы открываются в обычном окне":
        "Auto-converter: on — files sent via shortcut are converted right away; off — shortcuts are removed and files open in the normal window",
    # подсказки видеовкладки
    "Кадр из видео; при включённой маске — как будет залит фон. Клик по краю добавляет узел контура":
        "Video frame; with the mask on — how the background will be filled. Clicking the edge adds an outline point",
    "Подробные метаданные: контейнер, профиль, кадры, битрейт, GOP, HDR и все дорожки":
        "Detailed metadata: container, profile, frames, bitrate, GOP, HDR and all tracks",
    "Параметры исходника и план: битрейт, ожидаемый размер, как будет называться готовый файл":
        "Source details and plan: bitrate, expected size, output file name",
    "Целевой размер готового файла в мегабайтах (для «своего размера»)":
        "Target output size in megabytes (for “custom size”)",
    "AI MediaPipe: один проход сети на кадр — быстрее":
        "AI MediaPipe: one network pass per frame — faster",
    "AI MediaPipe: два прохода сети — кадр и зеркальный, результаты усредняются; медленнее, но реже провалы на краях":
        "AI MediaPipe: two network passes — the frame and its mirror, results averaged; slower, but fewer edge failures",
    "Обвести экран вручную: узлы тянутся мышью, клик по линии добавит точку, ПКМ удаляет":
        "Draw the screen outline manually: drag points, click a line to add a point, right-click removes",
    "Взять цвет заливки прямо с кадра": "Pick the fill color directly from the frame",
    "Вернуть средний цвет экрана": "Return to the average screen color",
    "Привести зелёный фон к ровному цвету; без него маски недоступны":
        "Make the green background an even color; masks are unavailable without it",
    "Маска считается автоматически для каждого кадра (OpenCV)":
        "The mask is computed automatically for each frame (OpenCV)",
    "Маска задаётся один раз и не меняется: прямоугольник по умолчанию":
        "The mask is set once and does not change: a rectangle by default",
    "Готовые наборы яркости, контраста, насыщенности, светов и теней":
        "Presets for brightness, contrast, saturation, highlights and shadows",
    "Сохранить текущие настройки изображения как свой пресет":
        "Save current color settings as a custom preset",
    "GPU — быстрее (NVENC), CPU — качественнее, но медленнее (x264)":
        "GPU — faster (NVENC), CPU — higher quality but slower (x264)",
    "Частота кадров результата: «Как в исходнике» — без изменений; 24, 25, 30, 50, 60 к/с или своё число от 1 до 240. Длительность и звук не меняются.":
        "Output frame rate: “Same as source” — unchanged; 24, 25, 30, 50, 60 fps or a custom number from 1 to 240. Duration and audio are unchanged.",
    "Своя частота кадров, к/с: число от 1 до 240, целое или дробное (например, 48 или 29.97).":
        "Custom frame rate, fps: a number from 1 to 240, integer or decimal (for example 48 or 29.97).",
    "Быстро: недостающие кадры повторяются, новых положений движения не появляется. Лишние кадры при понижении частоты отбрасываются.":
        "Fast: missing frames are duplicated; no new motion positions are created. Extra frames are dropped when lowering the rate.",
    "Плавно: ffmpeg дорисовывает промежуточные кадры (minterpolate). В разы медленнее; возможны артефакты на тексте, мелких деталях и перекрытиях. Применяется только при повышении частоты.":
        "Smooth: ffmpeg synthesizes intermediate frames (minterpolate). Much slower; artifacts are possible on text, fine detail and occlusions. Applied only when raising the rate.",
    "Формат файла при конвертации: MP4, MOV, MKV, AVI, WebM":
        "Output file format for conversion: MP4, MOV, MKV, AVI, WebM",
    "Уменьшить битрейт на 500 кбит/с": "Decrease bitrate by 500 kbps",
    "Увеличить битрейт на 500 кбит/с": "Increase bitrate by 500 kbps",
    "Открыть окно глобальной цветокоррекции: колёса, кривые, scopes и живой предпросмотр «до/после» для выбранного видео":
        "Open the full color grading window: wheels, curves, scopes and live before/after preview for the selected video",
    "Баланс белого: нажмите, затем кликните по серому или белому участку кадра — его цвет станет нейтральным":
        "White balance: press, then click a gray or white area of the frame — its color becomes neutral",
    "Убрать поправку баланса белого по точке":
        "Remove the point white balance correction",
    "Контейнер MP4 для монтажа: если внутри H.264, потоки копируются без перекодирования — быстро и без потери качества":
        "MP4 container for editing: if H.264 inside, streams are copied without re-encoding — fast and lossless",
    "Сжать под видеохостинг до 5 ГБ: H.264 + AAC, битрейт под размер":
        "Compress for video hosting up to 5 GB: H.264 + AAC, bitrate fitted to the size",
    "Сжать для мессенджеров под 500 МБ, разрешение само станет 720p":
        "Compress for messengers to 500 MB; resolution automatically becomes 720p",
    "Свой размер в мегабайтах — битрейт посчитается под него":
        "Custom size in megabytes — bitrate is calculated for it",
    "Перевести в другой формат: MP4, MOV, MKV, AVI, WebM":
        "Convert to another format: MP4, MOV, MKV, AVI, WebM",
    "Показывать маску в окне просмотра. На обработку файла и настройки маски не влияет.":
        "Show the mask in the preview. Does not affect processing or mask settings.",
    "Играть/пауза (Пробел). Во время воспроизведения показываю исходник с текущим цветом, без маски; на паузе — с маской.":
        "Play/pause (Space). During playback shows the source with the current color, without the mask; when paused — with the mask.",
    "Назад на один кадр (стрелка влево)": "Back one frame (Left arrow)",
    "Вперёд на один кадр (стрелка вправо)": "Forward one frame (Right arrow)",
    "Маркер 1 — начало очередного выреза (клавиша [)":
        "Marker 1 — start of the next cut (key [)",
    "Маркер 2 — конец очередного выреза (клавиша ])":
        "Marker 2 — end of the current cut (key ])",
    "Вырезать участок между маркерами (клавиша X). Можно так же добавить следующие вырезы. Исходный файл не меняется — вырезы применятся при обработке.":
        "Cut the segment between markers (key X). More cuts can be added the same way. The source file is not changed — cuts are applied during processing.",
    "Убрать последний вырез (Ctrl+Z)": "Remove the last cut (Ctrl+Z)",
    "Снять маркеры (Esc)": "Clear markers (Esc)",
    "Растушёвка: смягчает край маски, 0…30 px":
        "Feather: softens the mask edge, 0–30 px",
    "Граница: сдвигает маску внутрь (−) или наружу (+)":
        "Border: shifts the mask inward (−) or outward (+)",
    "Как искать человека на кадре: эвристика, модель фона, AI MediaPipe или RVM":
        "How to find the person in the frame: heuristic, background model, AI MediaPipe or RVM",
    "Формат звука: MP3, M4A (AAC), WAV, FLAC, OGG, Opus или AIFF":
        "Audio format: MP3, M4A (AAC), WAV, FLAC, OGG, Opus or AIFF",
    "Битрейт звука для сжатых форматов; у WAV, FLAC и AIFF не используется":
        "Audio bitrate for compressed formats; not used for WAV, FLAC or AIFF",
    "Частота дискретизации, Гц; для Opus — 8–48 кГц":
        "Sample rate, Hz; for Opus — 8–48 kHz",
    "Стерео (2 канала) или моно (1 канал)":
        "Stereo (2 channels) or mono (1 channel)",
    # подсказки коррекции цвета
    "Температура: − холоднее (синее), + теплее (оранжевее).":
        "Temperature: − cooler (bluer), + warmer (more orange).",
    "Оттенок: − зеленее, + пурпурнее. Обычно нужны единицы, не десятки.":
        "Tint: − greener, + more magenta. Usually needs single digits, not tens.",
    "Насыщенность: − спокойнее цвета, + сочнее.":
        "Saturation: − calmer colors, + richer.",
    "Экспозиция: − темнее, + светлее. Шаг 1 ≈ 0,02 ступени.":
        "Exposure: − darker, + brighter. Step 1 ≈ 0.02 stop.",
    "Контрастность: − мягче, + резче разделяет свет и тени.":
        "Contrast: − softer, + separates lights and shadows more sharply.",
    "Подсветка: − вернуть детали в светлом, + усилить свет.":
        "Highlights: − recover detail in bright areas, + strengthen light.",
    "Тени: − глубже, + вытянуть детали из тёмного.":
        "Shadows: − deeper, + pull detail out of the dark.",
    "Белые: − приглушить самые яркие участки, + сделать их чище.":
        "Whites: − tone down the brightest areas, + make them cleaner.",
    "Чёрные: − глубже тёмные, + чуть приподнять чёрный уровень.":
        "Blacks: − deepen darks, + slightly lift the black level.",
    "Красный канал: − убрать, + добавить.": "Red channel: − remove, + add.",
    "Зелёный канал: − убрать, + добавить.": "Green channel: − remove, + add.",
    "Синий канал: − убрать, + добавить.": "Blue channel: − remove, + add.",
    # сообщения
    "Дождитесь завершения текущей обработки KeyFlows.":
        "Wait for the current KeyFlows processing to finish.",
    "Имя не может быть пустым.": "The name cannot be empty.",
    "В имени нельзя использовать символы < > : \" / \\ | ? *":
        "The name cannot contain these characters: < > : \" / \\ | ? *",
    "Отменить загрузку и закрыть окно?":
        "Cancel the download and close the window?",
    "Отменить загрузку модели и закрыть окно?":
        "Cancel the model download and close the window?",
    "Видео уже скачано": "Video already downloaded",
    "Это видео уже скачано": "This video has already been downloaded",
    "\nЧто сделать? Новая загрузка без вашего выбора не начнётся.":
        "\nWhat should we do? A new download will not start without your choice.",
    "Открыть существующий": "Open existing",
    "Скачать копию": "Download a copy",
    "Переименовать…": "Rename…",
    "Сохранить маску": "Save mask",
    "АР": "AR",
    "ТГ": "TG",
    "красиво": "nice",
    "Что сделать? Новая загрузка без вашего выбора не начнётся.":
        "What should we do? A new download will not start without your choice.",
    "готовлю кадр…": "preparing frame…",
    "кадр появится после выбора видео":
        "the frame will appear after you choose a video",
    "запускаю воспроизведение…": "starting playback…",
})

_ENHANCE_TITLE_EN = {
    "Температура": "Temperature", "Оттенок": "Tint",
    "Насыщенность": "Saturation", "Экспозиция": "Exposure",
    "Контрастность": "Contrast", "Подсветка": "Fill light",
    "Тени": "Shadows", "Белые": "Whites", "Чёрные": "Blacks",
    "Красный": "Red", "Зелёный": "Green", "Синий": "Blue",
}
for _ru, _en in _ENHANCE_TITLE_EN.items():
    TABLE[f"{_ru}: точное значение, −100…+100"] = f"{_en}: exact value, −100…+100"
    TABLE[f"{_ru}: −100…+100, 0 — как записано"] = f"{_en}: −100…+100, 0 — as recorded"


def _units(text: str) -> str:
    """Единицы измерения в готовых строках: КБ, кбит/с, к/с, Гц, дБ…"""
    for russian, english in (
            ("Гбит/с", "Gbps"), ("Мбит/с", "Mbps"), ("кбит/с", "kbps"),
            ("кГц", "kHz"), ("МГц", "MHz"), ("ГГц", "GHz"), ("Гц", "Hz"),
            ("ТБ", "TB"), ("ГБ", "GB"), ("МБ", "MB"), ("КБ", "KB"),
            ("кан.", "ch."), ("дБ", "dB"), ("к/с", "fps")):
        text = text.replace(russian, english)
    text = re.sub(r"(?<=\d) бит(?=[\s),.;·:—-]|$)", " bit", text)
    text = re.sub(r"(?<=\d) с(?=[\s)·,.;]|$)", " s", text)
    text = re.sub(r"(?<=\d) Б(?=[\s)·,.;]|$)", " B", text)
    text = re.sub(r"(?<=\d)к\b", "k", text)
    return text


PATTERNS.extend([
    (r"^Готово: (.+)$", r"Done: \1"),
    (r"^Файлов в очереди: (\d+)$", r"Files in queue: \1"),
    (r"^(.+) · (\d+) потоков · (\d+) ГБ ОЗУ · (.+)$",
     r"\1 · \2 threads · \3 GB RAM · \4"),
    (r"^по точке · множители (.+)$", r"point-based · multipliers \1"),
    (r"^громк\. ([+-]?[\d.,]+) дБ$", r"vol. \1 dB"),
    (r"^экв\. (\d+) полос$", r"EQ: \1 bands"),
])
COMPILED = [(re.compile(ru), en) for ru, en in PATTERNS]


def set_language(code: str) -> None:
    global LANG
    LANG = code


def translate(text: str) -> str:
    """Переводит строку, если включён английский; иначе возвращает как есть."""
    if LANG != "en" or not text:
        return text
    if "\n" in text:
        return "\n".join(translate(line) for line in text.split("\n"))
    if text in TABLE:
        return _units(TABLE[text])
    for pattern, replacement in COMPILED:
        match = pattern.match(text)
        if match:
            result = replacement
            for index, group in enumerate(match.groups(), start=1):
                result = result.replace(f"\\{index}", group or "")
            return _units(result)
    if any(word in text for word in ("План:", "Итог:", "Улучшения:", "Имя файла:",
                                     "Развёртка:", "цветокоррекция", "хромакей",
                                     "динамическая маска", "статическая маска",
                                     "потоки скопированы", "перекодировано", "(звук)")):
        for russian, english in SUBST:
            text = text.replace(russian, english)
        return _units(text)
    return _units(text)
