"""Local appearance preferences, modern HUD glass themes, and speed motion."""
import json
import math
import os
from pathlib import Path

from local_io import write_json_atomic
from hud_model import display_options
from sizing import normalize_scale
from transparent import mix

SKIN_GROUPS = (
    ('自动模式', ('system', 'transparent')),
    ('深色主题', ('obsidian', 'sumi', 'forest', 'cyber')),
    ('浅色主题', ('frosted', 'celadon', 'cream', 'industrial', 'pop')),
)

DEFAULT_SKIN = 'system'
DEFAULT_VIEW_MODE = 'expanded'

VIEW_MODE_KEYS = ('auto', 'floating', 'compact', 'expanded')

# Rich theme definitions consumed by both PySide6 Acrylic HUD and Tk fallback.
HUD_THEMES = {
    'obsidian': dict(
        shell='glass', tile_style='glass', digit_style='sans', chart_style='spline', gauge_style='capsule',
        green='#26bd76', series2='#efae55', series3='#cc91ef', track='#424852',
        name='曜石琉璃',
        dark=True,
        acrylic=True,
        acrylic_abgr=0xB8141619,
        bg='#15171b',
        surface='#1b1e23',
        surface_alpha=216,
        tile='#2a2e35',
        tile_alpha=190,
        border='#ffffff',
        border_alpha=26,
        fg='#eceef1',
        muted='#9ba1a9',
        faint='#969da5',
        dim='#30353d',
        accent='#82acdf',
        live='#4cc38a',
        ok='#4cc38a',
        warn='#e3a64c',
        danger='#ef8179',
        hover_bg='#ffffff',
        hover_alpha=22,
        tooltip_bg='#0f1114',
        pixel_digits=False,
    ),
    'sumi': dict(
        shell='sumi', tile_style='sumi', digit_style='song', chart_style='brush', gauge_style='ink',
        quota=dict(abundant=('#59dc92','#68e7a4'), surplus=('#91bc9f','#9cc6a9'),
                   critical=('#eaa49a','#ef9991'), severe=('#ff7362','#ff6553')),
        green='#6fbf8a', series2='#d9a55b', series3='#b98bc9', track='#3a3631',
        name='墨韵', dark=True, acrylic=False, acrylic_abgr=0,
        bg='#151413', surface='#1c1b19', surface_alpha=255,
        tile='#2b2926', tile_alpha=230, border='#ffffff', border_alpha=22,
        fg='#ece8e1', muted='#b6aea1', faint='#979086', dim='#45403b',
        accent='#d4b483', live='#82c495', ok='#82c495', warn='#e6ad5e', danger='#f08672',
        hover_bg='#ffffff', hover_alpha=20, tooltip_bg='#0f0e0d', pixel_digits=False,
    ),
    'celadon': dict(
        shell='jade', tile_style='jade', digit_style='rounded', chart_style='glaze', gauge_style='jade',
        quota=dict(abundant=('#155a37','#114732'), surplus=('#32734c','#2b6c4b'),
                   critical=('#a53e4a','#a63945'), severe=('#bb101c','#a10816')),
        green='#2f7d57', series2='#995f12', series3='#79549f', track='#d6e0db',
        name='青瓷', dark=False, acrylic=False, acrylic_abgr=0,
        bg='#eaf0ec', surface='#f3f6f4', surface_alpha=255,
        tile='#dfe9e3', tile_alpha=235, border='#1e2925', border_alpha=22,
        fg='#1e2925', muted='#4f5e58', faint='#586962', dim='#c5d4cb',
        accent='#24605c', live='#216b42', ok='#216b42', warn='#80520e', danger='#a53130',
        hover_bg='#1e2925', hover_alpha=16, tooltip_bg='#1e2925', pixel_digits=False,
    ),
    'frosted': dict(
        shell='frost', tile_style='frost', digit_style='sans', chart_style='line', gauge_style='capsule',
        green='#087d50', series2='#a55e08', series3='#8a42ab', track='#d6dce6',
        name='凝霜浅雾',
        dark=False,
        acrylic=True,
        acrylic_abgr=0xC8F6F5F4,
        bg='#f4f5f6',
        surface='#fafafa',
        surface_alpha=224,
        tile='#e6eaee',
        tile_alpha=200,
        border='#1c1f24',
        border_alpha=22,
        fg='#1c1f24',
        muted='#575e67',
        faint='#626a73',
        dim='#dcdfe3',
        accent='#2963a7',
        live='#146f42',
        ok='#146f42',
        warn='#895611',
        danger='#b23029',
        hover_bg='#1c1f24',
        hover_alpha=16,
        tooltip_bg='#24272c',
        pixel_digits=False,
    ),
    'transparent': dict(
        shell='glass', tile_style='glass', digit_style='sans', chart_style='spline', gauge_style='capsule',
        green='#26bd76', series2='#efae55', series3='#cc91ef', track='#424852',
        name='自适应反色',
        dark=True,
        acrylic=False,
        acrylic_abgr=0x00000000,
        bg='#211f1f',
        surface='#18191e',
        surface_alpha=150,
        tile='#292b33',
        tile_alpha=200,
        border='#ffffff',
        border_alpha=36,
        fg='#dee0e0',
        muted='#b2b6b8',
        faint='#959ba1',
        dim='#44474d',
        accent='#8db4e6',
        live='#4cc38a',
        ok='#4cc38a',
        warn='#e8b04e',
        danger='#ef8179',
        hover_bg='#ffffff',
        hover_alpha=28,
        tooltip_bg='#111318',
        pixel_digits=False,
    ),
    'cream': dict(
        shell='paper', tile_style='ruled', digit_style='serif', chart_style='ink', gauge_style='double_rule',
        quota=dict(abundant=('#17582e','#0f4627'), surplus=('#446b35','#39652d'),
                   critical=('#a44142','#a23a39'), severe=('#b21916','#a01311')),
        green='#4a7f3f', series2='#995b22', series3='#855281', track='#ddd3c2',
        name='奶油暖纸',
        dark=False,
        acrylic=False,
        acrylic_abgr=0x00000000,
        bg='#f7f2e8',
        surface='#f7f2e8',
        surface_alpha=246,
        tile='#ebe2d2',
        tile_alpha=235,
        border='#cbbba8',
        border_alpha=155,
        fg='#3f3632',
        muted='#665850',
        faint='#706258',
        dim='#dcd2c5',
        accent='#884b30',
        live='#34673e',
        ok='#34673e',
        warn='#884f0a',
        danger='#a7312f',
        hover_bg='#3f3632',
        hover_alpha=20,
        tooltip_bg='#3b332f',
        pixel_digits=False,
    ),
    'forest': dict(
        shell='pixel', tile_style='pixel_well', digit_style='pixel', chart_style='step', gauge_style='bricks',
        quota=dict(abundant=('#67e99b','#7df4af'), surplus=('#a2c9a6','#aed5b5'),
                   critical=('#f4b2a9','#ffa496'), severe=('#ff857b','#ff7a70')),
        green='#7fd18b', series2='#f0c674', series3='#e48aa8', track='#2e4f43',
        name='森林像素',
        dark=True,
        acrylic=False,
        acrylic_abgr=0x00000000,
        bg='#1b3128',
        surface='#1b3128',
        surface_alpha=245,
        tile='#24413a',
        tile_alpha=235,
        border='#44715f',
        border_alpha=150,
        fg='#e3eec7',
        muted='#a7c3a0',
        faint='#92af93',
        dim='#315244',
        accent='#f0c674',
        live='#b8e07a',
        ok='#b8e07a',
        warn='#f2a65a',
        danger='#ff9184',
        hover_bg='#e3eec7',
        hover_alpha=24,
        tooltip_bg='#102019',
        pixel_digits=True,
    ),
    'cyber': dict(
        name='霓虹战术', dark=True, acrylic=False, acrylic_abgr=0,
        shell='chamfer', tile_style='bracket', digit_style='seven_seg', chart_style='radar', gauge_style='skew',
        bg='#090e17', surface='#0c121e', surface_alpha=246,
        tile='#172234', tile_alpha=235, border='#00e5ff', border_alpha=120,
        fg='#e6f7ff', muted='#8cb4cc', faint='#7fa8c2', dim='#20314a',
        accent='#2ce6ff', live='#2df0a0', ok='#2df0a0', warn='#ffc145', danger='#ff6b8b',
        green='#22e698', series2='#ffb838', series3='#e27aff', track='#233349',
        hover_bg='#2ce6ff', hover_alpha=26, tooltip_bg='#070b12', pixel_digits=False,
        quota=dict(abundant=('#2df0a0', '#5cffbc'), surplus=('#7adbb4', '#96ebca'),
                   critical=('#ff94ad', '#ffa8bd'), severe=('#ff5c7c', '#ff738f')),
    ),
    'industrial': dict(
        name='精密工业', dark=False, acrylic=False, acrylic_abgr=0,
        shell='industrial', tile_style='keycap', digit_style='din', chart_style='impulse', gauge_style='vu',
        bg='#eceef1', surface='#f4f5f7', surface_alpha=255,
        tile='#e1e5eb', tile_alpha=245, border='#222730', border_alpha=175,
        fg='#14181f', muted='#4b5360', faint='#555e6c', dim='#cfd5de',
        accent='#b83b06', live='#13683e', ok='#13683e', warn='#854d08', danger='#ad241d',
        green='#167546', series2='#b84309', series3='#5b4699', track='#d5dbe3',
        hover_bg='#14181f', hover_alpha=16, tooltip_bg='#181c24', pixel_digits=False,
        quota=dict(abundant=('#0f5e36', '#0b4d2b'), surplus=('#246e46', '#1e633e'),
                   critical=('#a6363c', '#9c2e34'), severe=('#b51515', '#9e0e0e')),
    ),
    'pop': dict(
        name='波普贴纸', dark=False, acrylic=False, acrylic_abgr=0,
        shell='pop', tile_style='sticker', digit_style='heavy', chart_style='pop', gauge_style='candy',
        bg='#eef2ff', surface='#f5f7ff', surface_alpha=255,
        tile='#e1e7fc', tile_alpha=255, border='#161822', border_alpha=240,
        fg='#141622', muted='#474d66', faint='#525875', dim='#cbd3f0',
        accent='#4338ca', live='#0f6b45', ok='#0f6b45', warn='#8a4b06', danger='#b41c38',
        green='#11784d', series2='#b54408', series3='#7e22ce', track='#d5dcf6',
        hover_bg='#4338ca', hover_alpha=18, tooltip_bg='#141622', pixel_digits=False,
        quota=dict(abundant=('#0d5e3c', '#094d30'), surplus=('#1f6e4c', '#196343'),
                   critical=('#a82c48', '#9c243f'), severe=('#b81432', '#a10d28')),
    ),
}

SKINS = {key: '跟随系统' if key == 'system' else HUD_THEMES[key]['name']
         for _, keys in SKIN_GROUPS for key in keys}


def system_dark_mode():
    """Tk 和无法识别配色的 Qt 使用 Windows 应用主题。"""
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
                return winreg.QueryValueEx(key, 'AppsUseLightTheme')[0] == 0
        except OSError:
            pass
    return True


def hud_theme(skin, *, dark=None):
    """Return full theme token dictionary for the requested skin."""
    if skin in HUD_THEMES:
        return dict(HUD_THEMES[skin])
    if dark is None:
        dark = system_dark_mode()
    # 系统仅决定明暗，不强制纯黑白，也不启用亚克力。
    theme = dict(HUD_THEMES['obsidian' if dark else 'frosted'])
    theme.update(name=SKINS['system'], surface_alpha=255, acrylic=False)
    return theme


def fixed_palette(skin):
    """Legacy Tk-compatible flat color dict for all non-transparent skins."""
    theme = hud_theme(skin)
    return {key: theme[key] for key in ('bg', 'fg', 'muted', 'faint', 'dim', 'accent', 'tile',
                                         'live', 'ok', 'warn', 'danger')} | {
        'border': mix(theme['fg'], theme['bg'], 0.22),
    }


def read_preferences(path):
    result = dict(
        skin=DEFAULT_SKIN,
        minimal=False,
        compact=False,
        pin=False,
        position=None,
        scale=1.0,
        view_mode=DEFAULT_VIEW_MODE,
        hover_opens_panel=False,
    )
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(value, dict):
            return result
        if value.get('language') in ('en', 'zh'):
            result['language'] = value['language']
        if isinstance(value.get('display'), dict):
            result['display'] = display_options(value['display'])
        if value.get('skin') in SKINS:
            result['skin'] = value['skin']
        result['scale'] = normalize_scale(value.get('scale', 1.0))
        # 旧版 pin 无法区分固定面板与主动锁定，首次迁移解锁但保留位置与缩放。
        result['pin'] = value.get('position_locked') is True
        for key in ('minimal', 'compact', 'hover_opens_panel'):
            if type(value.get(key)) is bool:
                result[key] = value[key]
        mode = value.get('view_mode')
        if mode in VIEW_MODE_KEYS:
            result['view_mode'] = mode
        elif result['minimal']:
            result['view_mode'] = 'auto'
        elif result['compact']:
            result['view_mode'] = 'compact'
        if result['view_mode'] in ('auto', 'floating'):
            # 旧版只存视图类型，未区分手动展开与收起。首次迁移默认展开。
            result['panel_open'] = value.get('panel_open') is not False
        pos = value.get('position')
        if isinstance(pos, list) and len(pos) == 2 and all(type(n) is int and abs(n) <= 100000 for n in pos):
            result['position'] = pos
            size = value.get('position_size')
            if isinstance(size, list) and len(size) == 2 and all(type(n) is int and 0 < n <= 100000 for n in size):
                result['position_size'] = size
    except (OSError, ValueError, TypeError):
        pass
    return result


def write_preferences(path, skin, minimal, compact, pin=False, position=None, scale=1.0, view_mode=None, position_size=None, hover_opens_panel=False, panel_open=False, display=None, language=None):
    if skin not in SKINS:
        raise ValueError('Unknown skin')
    if view_mode not in VIEW_MODE_KEYS:
        view_mode = 'auto' if minimal else 'compact' if compact else DEFAULT_VIEW_MODE
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(
        skin=skin,
        minimal=bool(minimal),
        compact=bool(compact),
        pin=bool(pin),
        position_locked=bool(pin),
        position=position,
        scale=normalize_scale(scale),
        view_mode=view_mode,
        hover_opens_panel=bool(hover_opens_panel),
    )
    if view_mode in ('auto', 'floating'):
        payload['panel_open'] = bool(panel_open)
    if position is not None and position_size:
        payload['position_size'] = list(position_size)
    if (display is None or language is None) and path.exists():
        previous = read_preferences(path)
        if display is None:
            display = previous.get('display')
        if language is None:
            language = previous.get('language')
    if language in ('zh', 'en'):
        payload['language'] = language
    if display is not None:
        payload['display'] = display_options(display)
    write_json_atomic(path, payload)


def motion_cells(rate, active, loading, seconds, count=32):
    """Decorative intensity, never inferred token counts. Completed turns are still."""
    if loading:
        head = int(seconds * 8) % count
        return [max(0, 1 - ((head - i) % count) / 5) for i in range(count)]
    if not active:
        return [0.16] * count
    if rate is None or not math.isfinite(rate) or rate < 0:
        # A slow scanning highlight indicates waiting; no invented speed.
        head = int(seconds * 4) % count
    else:
        head = int(seconds * min(28, 3 + math.sqrt(rate) * 1.5)) % count
    return [max(0.08, 1 - ((head - i) % count) / 8) for i in range(count)]
