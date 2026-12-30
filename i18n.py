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
    "Войти через браузер, где вы уже вошли в YouTube:": "Use a browser already signed in to YouTube:",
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
    "Cookies читаются локально при нажатии «Скачать» и передаются только сайту этого видео; войдите в YouTube в выбранном браузере. Профиль yt-dlp выбирает автоматически.": "Cookies are read locally when you click Download. Sign in to YouTube in the selected browser. yt-dlp selects the profile automatically.",
    "KeyFlows использует официальный yt-dlp с открытым кодом. Приватные видео и платный контент без ваших cookies не обходятся; DRM не поддерживается.": "KeyFlows uses the open-source yt-dlp downloader. Access restrictions apply. DRM is not supported.",
    "Вставьте ссылку на один публичный ролик. Плейлисты не скачиваются. Видео сохраняется локально с лучшим доступным качеством до выбранного предела; если 1080p у ролика нет — будет выбрано лучшее, что есть.": "Paste a link to a single public video. Playlists are not supported. The best quality within your limit will be saved locally.",
    "Например: https://www.youtube.com/watch?v=…  ·  https://rutube.ru/video/…  ·  https://vk.com/video…  ·  https://www.facebook.com/…/videos/…  ·  https://x.com/…/status/…  ·  https://www.reddit.com/…": "Examples: https://www.youtube.com/watch?v=…  ·  https://rutube.ru/video/…  ·  https://vk.com/video…  ·  https://www.facebook.com/…/videos/…  ·  https://x.com/…/status/…  ·  https://www.reddit.com/…",
})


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
        return TABLE[text]
    for pattern, replacement in COMPILED:
        match = pattern.match(text)
        if match:
            result = replacement
            for index, group in enumerate(match.groups(), start=1):
                result = result.replace(f"\\{index}", group or "")
            return result
    if any(word in text for word in ("План:", "Улучшения:", "Имя файла:", "хромакей",
                                     "динамическая маска", "статическая маска")):
        for russian, english in SUBST:
            text = text.replace(russian, english)
        return text
    return text
