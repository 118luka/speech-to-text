"""Translate Qt key events to stable macOS global shortcut definitions."""

from PySide6.QtCore import Qt

DEFAULT_SHORTCUTS = [{'spec': '<ctrl>+<49>', 'label': 'Ctrl + Leertaste'}]
MODIFIERS = (
    (Qt.KeyboardModifier.MetaModifier.value, '<ctrl>', 'Ctrl'),
    (Qt.KeyboardModifier.AltModifier.value, '<alt>', 'Option'),
    (Qt.KeyboardModifier.ShiftModifier.value, '<shift>', 'Shift'),
    (Qt.KeyboardModifier.ControlModifier.value, '<cmd>', '⌘'),
)
SPECIAL_KEYS = {
    Qt.Key.Key_Space.value: ('<space>', 'Leertaste'),
    Qt.Key.Key_Tab.value: ('<tab>', 'Tab'),
    Qt.Key.Key_Return.value: ('<enter>', 'Return'),
    Qt.Key.Key_Enter.value: ('<enter>', 'Return'),
    Qt.Key.Key_Backspace.value: ('<backspace>', 'Löschen'),
    Qt.Key.Key_Delete.value: ('<delete>', 'Entf'),
    Qt.Key.Key_Escape.value: ('<esc>', 'Esc'),
    Qt.Key.Key_Left.value: ('<left>', '←'),
    Qt.Key.Key_Right.value: ('<right>', '→'),
    Qt.Key.Key_Up.value: ('<up>', '↑'),
    Qt.Key.Key_Down.value: ('<down>', '↓'),
}
MODIFIER_KEYS = {
    Qt.Key.Key_Control.value, Qt.Key.Key_Meta.value, Qt.Key.Key_Shift.value,
    Qt.Key.Key_Alt.value, Qt.Key.Key_AltGr.value,
}


def shortcut_from_event(key: int, modifiers: int, native_virtual_key: int):
    """Return (spec, label), None for modifiers alone, or raise for unsupported keys.

    Qt maps the physical Command key to ControlModifier and physical Control to
    MetaModifier on macOS. Specs use pynput's physical modifier names.
    """
    if key in MODIFIER_KEYS:
        return None
    if key in SPECIAL_KEYS:
        spec, label = SPECIAL_KEYS[key]
    elif Qt.Key.Key_A.value <= key <= Qt.Key.Key_Z.value:
        label = chr(key)
        spec = label.lower()
    elif Qt.Key.Key_0.value <= key <= Qt.Key.Key_9.value:
        label = spec = chr(key)
    elif Qt.Key.Key_F1.value <= key <= Qt.Key.Key_F20.value:
        label = f'F{key - Qt.Key.Key_F1.value + 1}'
        spec = f'<{label.lower()}>'
    elif 0x21 <= key < 0x110000 and chr(key).isprintable():
        spec = label = chr(key)
    else:
        raise ValueError('Diese Taste wird nicht unterstützt. Nutze eine andere Taste.')
    active = [(token, name) for mask, token, name in MODIFIERS if modifiers & mask]
    if not active and not spec.startswith('<f'):
        raise ValueError('Halte mindestens Ctrl, Option, Shift oder ⌘ gedrückt; F-Tasten gehen auch allein.')
    if not 0 <= native_virtual_key <= 127:
        raise ValueError('Der physische Tastencode konnte nicht gelesen werden.')
    return '+'.join([token for token, _ in active] + [f'<{native_virtual_key}>']), ' + '.join([name for _, name in active] + [label])


def valid_shortcuts(value):
    """Discard malformed saved shortcuts without preventing other bindings."""
    if not isinstance(value, list):
        return [dict(item) for item in DEFAULT_SHORTCUTS]
    allowed_modifiers = {token for _, token, _ in MODIFIERS}
    result = []
    seen = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        spec, label = item.get('spec'), item.get('label')
        if not isinstance(spec, str) or not isinstance(label, str) or not 1 <= len(label) <= 80 or spec in seen:
            continue
        parts = spec.split('+')
        if not 1 <= len(parts) <= 5:
            continue
        mods, key = parts[:-1], parts[-1]
        if len(set(mods)) != len(mods) or any(mod not in allowed_modifiers for mod in mods):
            continue
        if not key.startswith('<') or not key.endswith('>') or not key[1:-1].isdigit() or int(key[1:-1]) > 127:
            continue
        if not mods and not label.startswith('F'):
            continue
        seen.add(spec)
        result.append({'spec': spec, 'label': label})
    return result


class MacShortcutDispatcher:
    """Match configured physical Mac key codes, independent of keyboard layout."""

    def __init__(self, keyboard, canonical, activate):
        self.keyboard = keyboard
        self.canonical = canonical
        self.activate = activate
        self.hotkeys = []

    def replace(self, shortcuts):
        self.hotkeys = [self.keyboard.HotKey(self.keyboard.HotKey.parse(item['spec']), self.activate)
                        for item in shortcuts]

    def feed(self, key, pressed):
        if key is None:
            return
        keyboard = self.keyboard
        if isinstance(key, keyboard.KeyCode) and key.vk is not None:
            canonical = keyboard.KeyCode.from_vk(key.vk)
        elif isinstance(key, keyboard.Key) and key.name in {
            'ctrl', 'ctrl_l', 'ctrl_r', 'alt', 'alt_l', 'alt_r', 'alt_gr',
            'shift', 'shift_l', 'shift_r', 'cmd', 'cmd_l', 'cmd_r',
        }:
            canonical = self.canonical(key)
        elif isinstance(key, keyboard.Key) and key.value.vk is not None:
            canonical = keyboard.KeyCode.from_vk(key.value.vk)
        else:
            canonical = self.canonical(key)
        for hotkey in self.hotkeys:
            (hotkey.press if pressed else hotkey.release)(canonical)
