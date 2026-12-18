# -*- mode: python ; coding: utf-8 -*-
import os

from PyInstaller.utils.hooks import collect_all

datas = [('icon.ico', '.'), ('qr_boosty.png', '.'), ('qr_sber.png', '.')]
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
