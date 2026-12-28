# -*- mode: python ; coding: utf-8 -*-
import os

from PyInstaller.utils.hooks import collect_all

datas = [('icon.ico', '.'), ('qr_boosty.png', '.'), ('qr_sber.png', '.')]
# Открытый движок Real-ESRGAN ncnn-Vulkan для бесплатных моделей. Веса моделей
# сюда НЕ входят: они скачиваются через «Кодеки → Бесплатные модели ИИ…».
for _name in ('realesrgan-ncnn-vulkan.exe', 'vcomp140.dll', 'vcomp140d.dll',
              'README_windows.md', 'LICENSE-Real-ESRGAN.txt'):
    datas.append((os.path.join('free_runtime', _name), 'free_runtime'))
# Загрузчик с сайтов: официальные колёса yt-dlp/yt-dlp-ejs (импорт из zip),
# лицензии и переносимый Node.js для YouTube JS challenge.
for _name in os.listdir('vendor'):
    _path = os.path.join('vendor', _name)
    if os.path.isfile(_path):
        datas.append((_path, 'vendor'))
datas.append((os.path.join('vendor', 'runtime', 'node.exe'), os.path.join('vendor', 'runtime')))
binaries = [('ffmpeg.exe', '.')]
FFPROBE_FILES = (
    'ffprobe.exe', 'iconv.dll', 'libavcodec-62.dll', 'libavfilter-11.dll',
    'libavformat-62.dll', 'libavutil-60.dll', 'libc++.dll', 'libmp3lame-0.dll',
    'libogg.dll', 'libopenh264-7.dll', 'libopus.dll', 'libswresample-6.dll',
    'libswscale-9.dll', 'libtheoradec-1.dll', 'libtheoraenc-1.dll',
    'libunwind.dll', 'libvorbis.dll', 'libvpl.dll', 'libvpx-11.dll',
    'libwinpthread-1.dll', 'libz.dll',
)
binaries += [(os.path.join('ffprobe', name), 'ffprobe')
             for name in FFPROBE_FILES]
hiddenimports = []
hiddenimports += ['certifi']
# yt-dlp импортируется из wheel в vendor во время работы, поэтому его
# стандартные зависимости не видны анализатору. Перечисляем нужные модули
# stdlib явно, иначе в однофайловой сборке встретится No module named ...
hiddenimports += (
    'abc asyncio atexit base64 binascii bisect calendar codecs collections '
    'collections.abc concurrent.futures contextlib contextvars copy ctypes '
    'ctypes.wintypes dataclasses datetime email.header email.message email.utils '
    'enum errno fileinput functools getpass glob hashlib heapq hmac '
    'html.entities html.parser http http.client http.cookiejar http.cookies '
    'http.server importlib importlib.abc importlib.machinery importlib.resources '
    'importlib.util inspect io itertools json locale logging math mimetypes '
    'msvcrt netrc operator optparse os os.path pathlib pkgutil platform quopri '
    'random re secrets shlex shutil signal socket sqlite3 ssl stat string struct '
    'subprocess sys sysconfig tempfile textwrap threading time tokenize traceback '
    'types typing unicodedata urllib urllib.error urllib.parse urllib.request '
    'urllib.response uuid warnings xml.etree.ElementTree zipfile zipimport zlib'
).split()
tmp_ret = collect_all('tkinterdnd2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('cv2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('sounddevice')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('soundfile')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('mediapipe')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pystray')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
hiddenimports += ['tray_icon']


a = Analysis(
    ['krasivo.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='KeyFlows',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)
