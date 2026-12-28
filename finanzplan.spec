# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

datas = [
    ('templates', 'templates'),
    ('static', 'static'),
    ('locale', 'locale'),
    ('finance/wizard_templates.json', 'finance'),
]

datas += collect_data_files('core')
datas += collect_data_files('finance')
datas += collect_data_files('admin_interface')
datas += collect_data_files('colorfield')
datas += collect_data_files('crispy_forms')
datas += collect_data_files('crispy_bootstrap5')
datas += collect_data_files('design_studio')
datas += collect_data_files('ops_kit')
datas += collect_data_files('domain_kit')
datas += collect_data_files('cal_kit')
datas += collect_data_files('notify_kit')
datas += collect_data_files('language_kit')

hiddenimports = [
    'waitress',
    'webview',
    'clr',
    'django',
    'django.core',
    'django.core.management',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'django.db.backends.sqlite3',
    'core',
    'finance',
    'config',
    'config.wsgi',
    'config.settings',
    'admin_interface',
    'colorfield',
    'crispy_forms',
    'crispy_bootstrap5',
    'whitenoise',
    'whitenoise.middleware',
    'whitenoise.storage',
]
hiddenimports += collect_submodules('core')
hiddenimports += collect_submodules('finance')
hiddenimports += collect_submodules('admin_interface')
hiddenimports += collect_submodules('colorfield')
hiddenimports += collect_submodules('design_studio')
hiddenimports += collect_submodules('ops_kit')
hiddenimports += collect_submodules('domain_kit')
hiddenimports += collect_submodules('cal_kit')
hiddenimports += collect_submodules('notify_kit')
hiddenimports += collect_submodules('language_kit')

a = Analysis(
    ['desktop_main.py'],
    pathex=['.'],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='FinanzplanDesktop',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='static/img/app.ico',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='FinanzplanDesktop',
)
