# SPDX-License-Identifier: 0BSD
"""Hardware backlight dimmer for the inspected Lenovo LOQ 15IRH8.

Bound to USB 048D:C986 revision 0600 and L380_8176_FW_V0006 code signatures.
Only writes the verified volatile brightness byte at XDATA 0650. Does not
enter a bootloader, flash firmware, install a driver, or cycle the LEDs.
Uses Python's standard library and Windows' built-in HID APIs.
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import math
import queue
import sys
import threading
import time

if sys.platform != 'win32':
    raise SystemExit('This dimmer requires Windows and the inspected LOQ keyboard.')


class GUID(C.Structure):
    _fields_ = [('a', W.DWORD), ('b', W.WORD), ('c', W.WORD), ('d', C.c_ubyte * 8)]


class Interface(C.Structure):
    _fields_ = [('size', W.DWORD), ('guid', GUID), ('flags', W.DWORD), ('reserved', C.c_void_p)]


class Attributes(C.Structure):
    _fields_ = [('size', W.ULONG), ('vendor', W.USHORT), ('product', W.USHORT), ('version', W.USHORT)]


class Caps(C.Structure):
    _fields_ = [(name, W.USHORT) for name in ('usage', 'usage_page', 'input_bytes', 'output_bytes', 'feature_bytes')]
    _fields_ += [('reserved', W.USHORT * 17)]
    _fields_ += [(name, W.USHORT) for name in ('link_nodes', 'input_buttons', 'input_values', 'input_indices', 'output_buttons', 'output_values', 'output_indices', 'feature_buttons', 'feature_values', 'feature_indices')]


hid = C.WinDLL('hid.dll', use_last_error=True)
setup = C.WinDLL('setupapi.dll', use_last_error=True)
kernel = C.WinDLL('kernel32.dll', use_last_error=True)
hid.HidD_GetHidGuid.argtypes = [C.POINTER(GUID)]
setup.SetupDiGetClassDevsW.argtypes = [C.POINTER(GUID), W.LPCWSTR, W.HWND, W.DWORD]
setup.SetupDiGetClassDevsW.restype = C.c_void_p
setup.SetupDiEnumDeviceInterfaces.argtypes = [C.c_void_p, C.c_void_p, C.POINTER(GUID), W.DWORD, C.POINTER(Interface)]
setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [C.c_void_p, C.POINTER(Interface), C.c_void_p, W.DWORD, C.POINTER(W.DWORD), C.c_void_p]
setup.SetupDiDestroyDeviceInfoList.argtypes = [C.c_void_p]
kernel.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, W.HANDLE]
kernel.CreateFileW.restype = W.HANDLE
kernel.CloseHandle.argtypes = [W.HANDLE]
kernel.CreateMutexW.argtypes = [C.c_void_p, W.BOOL, W.LPCWSTR]
kernel.CreateMutexW.restype = W.HANDLE
kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
kernel.WaitForSingleObject.restype = W.DWORD
kernel.ReleaseMutex.argtypes = [W.HANDLE]
hid.HidD_GetAttributes.argtypes = [W.HANDLE, C.POINTER(Attributes)]
hid.HidD_GetPreparsedData.argtypes = [W.HANDLE, C.POINTER(C.c_void_p)]
hid.HidD_FreePreparsedData.argtypes = [C.c_void_p]
hid.HidP_GetCaps.argtypes = [C.c_void_p, C.POINTER(Caps)]
hid.HidP_GetCaps.restype = W.LONG
hid.HidD_GetFeature.argtypes = [W.HANDLE, C.c_void_p, W.ULONG]
hid.HidD_SetFeature.argtypes = [W.HANDLE, C.c_void_p, W.ULONG]
INVALID = C.c_void_p(-1).value
VERSION = '0.1.0'
KEY = b'ITE Tech. Inc.\x00'
SHADOW, PWM, SELECTOR = 0x0650, 0x1807, 0x0651
# Read-only fingerprints from two identical captures of this controller.
# No whole-firmware read is needed to open the slider.
FINGERPRINTS = (
    (0x279E, 86, '468fb66d15cd5444d41e47274804ef802fa7258c663302012b6c5eb9ae5ad30d'),
    (0x67E0, 43, '20b0a40349be8e2704f9ea35b2d38d7c94ae07bc8187c2a74c7a20bf3faa57ce'),
    (0x7CEC, 34, '68143d0db9b6c8116e4f9247701ca9bb01bdb582feb1f4ac3a0493c6b62b1cc0'),
    (0x3100, 19, 'f8e76c879173c60aeb51338a37ac04eafe74e8b175edea7b0b746b80c5682a5f'),
)


def find_path():
    guid = GUID()
    hid.HidD_GetHidGuid(C.byref(guid))
    devices = setup.SetupDiGetClassDevsW(C.byref(guid), None, None, 18)
    if devices == INVALID:
        raise C.WinError(C.get_last_error())
    paths = []
    try:
        index = 0
        while True:
            interface = Interface()
            interface.size = C.sizeof(interface)
            if not setup.SetupDiEnumDeviceInterfaces(devices, None, C.byref(guid), index, C.byref(interface)):
                if C.get_last_error() == 259:
                    break
                raise C.WinError(C.get_last_error())
            index += 1
            needed = W.DWORD()
            setup.SetupDiGetDeviceInterfaceDetailW(devices, C.byref(interface), None, 0, C.byref(needed), None)
            detail = C.create_string_buffer(needed.value)
            C.cast(detail, C.POINTER(W.DWORD))[0] = 8 if C.sizeof(C.c_void_p) == 8 else 6
            if not setup.SetupDiGetDeviceInterfaceDetailW(devices, C.byref(interface), detail, needed, None, None):
                raise C.WinError(C.get_last_error())
            path = C.wstring_at(C.addressof(detail) + 4)
            if 'vid_048d&pid_c986&col01' in path.lower():
                paths.append(path)
    finally:
        setup.SetupDiDestroyDeviceInfoList(devices)
    if len(paths) != 1:
        raise RuntimeError(f'Expected one compatible keyboard; found {len(paths)}.')
    return paths[0]


class Keyboard:
    def __init__(self, handle):
        self.handle = handle

    def get(self):
        report = (C.c_ubyte * 17)()
        report[0] = 0x5A
        if not hid.HidD_GetFeature(self.handle, report, 17):
            raise C.WinError(C.get_last_error())
        return bytes(report)

    def _send(self, packet):
        if len(packet) != 17 or packet[0] != 0x5A:
            raise ValueError('Invalid feature report.')
        # A narrowly restricted outgoing protocol: key, code read, XDATA read,
        # or a single byte write to the verified brightness source.
        is_key = packet == b'\x5a' + KEY + b'\x00'
        address = int.from_bytes(packet[2:4], 'little')
        # Firmware access is limited to the small compatibility fingerprints.
        in_fingerprint = any(start <= address and address + packet[5] <= start + length for start, length, _ in FINGERPRINTS)
        is_code_read = packet[1] == 5 and packet[4] == 0 and 1 <= packet[5] <= 10 and in_fingerprint
        is_ram_read = packet[1] == 7 and packet[4:6] == b'\x01\x01' and int.from_bytes(packet[2:4], 'little') in (SHADOW, PWM, SELECTOR)
        is_brightness_write = packet[1:6] == b'\x08\x50\x06\x01\x01'
        if not (is_key or is_code_read or is_ram_read or is_brightness_write):
            raise ValueError('Command is outside the brightness-only protocol.')
        report = (C.c_ubyte * 17).from_buffer_copy(packet)
        if not hid.HidD_SetFeature(self.handle, report, 17):
            raise C.WinError(C.get_last_error())

    def toggle_mode(self):
        self._send(b'\x5a' + KEY + b'\x00')
        time.sleep(0.1)
        return self.get()

    def read_code(self, address, count):
        packet = b'\x5a\x05' + address.to_bytes(2, 'little') + bytes([0, count]) + bytes(11)
        self._send(packet)
        reply = self.get()
        if reply[1:6] != packet[1:6]:
            raise RuntimeError('Controller did not confirm the firmware read.')
        return reply[6:6+count]

    def verify_firmware(self):
        for start, length, expected in FINGERPRINTS:
            code = b''.join(self.read_code(a, min(10, start+length-a)) for a in range(start, start+length, 10))
            if hashlib.sha256(code).hexdigest() != expected:
                raise RuntimeError('Keyboard firmware differs from the verified version. No brightness write was made.')

    def read_byte(self, address):
        packet = b'\x5a\x07' + address.to_bytes(2, 'little') + b'\x01\x01' + bytes(11)
        self._send(packet)
        reply = self.get()
        if reply[1:6] != packet[1:6]:
            raise RuntimeError('Controller did not confirm the brightness read.')
        return reply[6]

    def status(self):
        source = self.read_byte(SHADOW)
        output = self.read_byte(PWM)
        return {'brightness_byte': source, 'percent': round(source * 100 / 255, 2), 'output_byte': output, 'native_preset': self.read_byte(SELECTOR)}

    def set_brightness(self, value):
        if type(value) is not int or not 0 <= value <= 255:
            raise ValueError('Brightness must be an integer from 0 to 255.')
        self._send(b'\x5a\x08\x50\x06\x01\x01' + bytes([value]) + bytes(10))
        for _ in range(10):
            time.sleep(0.02)
            state = self.status()
            if state['brightness_byte'] == value and state['output_byte'] == value:
                return state
        raise RuntimeError('The controller did not hold the requested brightness. Press Fn + Space to select a native preset.')


@contextlib.contextmanager
def connect():
    mutex = kernel.CreateMutexW(None, False, 'Local\\LOQ_Keyboard_Dimmer_C986_0600')
    if not mutex:
        raise C.WinError(C.get_last_error())
    acquired = False
    handle = None
    mode_owned = False
    entered = False
    keyboard = None
    try:
        wait_status = kernel.WaitForSingleObject(mutex, 3000)
        if wait_status not in (0, 0x80):
            raise RuntimeError('The dimmer is busy. Try again shortly.')
        acquired = True
        handle = kernel.CreateFileW(find_path(), 0, 3, None, 3, 0, None)
        if handle == INVALID:
            handle = None
            raise C.WinError(C.get_last_error())
        attributes = Attributes()
        attributes.size = C.sizeof(attributes)
        if not hid.HidD_GetAttributes(handle, C.byref(attributes)):
            raise C.WinError(C.get_last_error())
        if (attributes.vendor, attributes.product, attributes.version) != (0x048D, 0xC986, 0x0600):
            raise RuntimeError('The keyboard identity differs from the inspected controller.')
        ppd = C.c_void_p()
        if not hid.HidD_GetPreparsedData(handle, C.byref(ppd)):
            raise C.WinError(C.get_last_error())
        try:
            caps = Caps()
            if hid.HidP_GetCaps(ppd, C.byref(caps)) != 0x110000 or (caps.usage_page, caps.usage, caps.feature_bytes) != (0xFF89, 0x10, 17):
                raise RuntimeError('The keyboard HID interface differs from the verified interface.')
        finally:
            hid.HidD_FreePreparsedData(ppd)
        keyboard = Keyboard(handle)
        initial = keyboard.get()
        if initial[1:16] != bytes([0xFF]) * 15:
            raise RuntimeError('Another utility may be using the keyboard vendor interface. Close it and retry.')
        mode_owned = True
        if keyboard.toggle_mode()[1:16] != KEY:
            raise RuntimeError('The controller did not confirm the vendor handshake.')
        entered = True
        keyboard.verify_firmware()
        yield keyboard
    finally:
        try:
            if mode_owned and keyboard:
                current = keyboard.get()
                if current[1:16] == bytes([0xFF]) * 15:
                    final = current
                elif entered or current[1:16] == KEY:
                    final = keyboard.toggle_mode()
                else:
                    raise RuntimeError('Controller handshake state is unknown; no further commands were sent.')
                if final[1:16] != bytes([0xFF]) * 15:
                    raise RuntimeError('The controller did not confirm exit from vendor mode. Press Fn + Space and reopen the dimmer.')
        finally:
            if handle:
                kernel.CloseHandle(handle)
            if acquired:
                kernel.ReleaseMutex(mutex)
            kernel.CloseHandle(mutex)


def operate(value=None):
    with connect() as keyboard:
        return keyboard.status() if value is None else keyboard.set_brightness(value)


def show_gui():
    import tkinter as tk
    from tkinter import ttk

    class App:
        def __init__(self, root):
            self.root = root
            self.results = queue.Queue()
            self.busy = False
            self.pending = None
            self.debounce = None
            self.suppress = True
            self.closing = False
            root.title('LOQ Keyboard Dimmer')
            root.geometry('600x450')
            root.minsize(600, 450)
            root.configure(bg='#151923')
            style = ttk.Style(root)
            style.theme_use('clam')
            style.configure('TFrame', background='#151923')
            style.configure('TLabel', background='#151923', foreground='#eef2fa', font=('Segoe UI', 10))
            style.configure('Muted.TLabel', foreground='#a3afc4')
            style.configure('Title.TLabel', font=('Segoe UI Semibold', 19))
            style.configure('Percent.TLabel', font=('Segoe UI Semibold', 33))
            style.configure('TButton', background='#293142', foreground='#eef2fa', borderwidth=0, padding=(12, 8), font=('Segoe UI', 10))
            style.map('TButton', background=[('active', '#3a4963')])
            style.configure('Horizontal.TScale', background='#151923', troughcolor='#30394b', borderwidth=0, sliderlength=24, sliderthickness=22)
            frame = ttk.Frame(root, padding=26)
            frame.pack(fill='both', expand=True)
            ttk.Label(frame, text='LENOVO LOQ 15IRH8', style='Muted.TLabel').pack(anchor='w')
            ttk.Label(frame, text='Keyboard backlight', style='Title.TLabel').pack(anchor='w', pady=(3, 4))
            self.percent = tk.StringVar(value='—')
            ttk.Label(frame, textvariable=self.percent, style='Percent.TLabel').pack(anchor='w')
            self.value = tk.DoubleVar(value=0)
            self.scale = ttk.Scale(frame, from_=0, to=255, variable=self.value, command=self.changed)
            self.scale.pack(fill='x', pady=(9, 0))
            self.scale.bind('<Left>', lambda e: self.nudge(-1))
            self.scale.bind('<Right>', lambda e: self.nudge(1))
            ticks = ttk.Frame(frame)
            ticks.pack(fill='x', pady=(0, 10))
            for n, label in enumerate(('0%', '25%', '50%', '75%', '100%')):
                ticks.columnconfigure(n, weight=1)
                ttk.Label(ticks, text=label, style='Muted.TLabel').grid(row=0, column=n, sticky='w' if n == 0 else 'e' if n == 4 else '')
            presets = ttk.Frame(frame)
            presets.pack(fill='x')
            for n, (label, value) in enumerate((('Off', 0), ('2%', 5), ('6%', 16), ('Low', 77), ('High', 255))):
                presets.columnconfigure(n, weight=1)
                ttk.Button(presets, text=label, command=lambda v=value: self.choose(v)).grid(row=0, column=n, sticky='ew', padx=(0 if n == 0 else 6, 0))
            self.status = tk.StringVar(value='Reading keyboard…')
            ttk.Label(frame, textvariable=self.status, style='Muted.TLabel', wraplength=500).pack(anchor='w', pady=(13, 0))
            footer = ttk.Frame(frame)
            footer.pack(side='bottom', fill='x', pady=(10, 0))
            ttk.Label(footer, text='Fn + Space selects Lenovo presets.\nUse arrow keys for fine adjustment.', style='Muted.TLabel').pack(side='left')
            ttk.Button(footer, text='Refresh', command=lambda: self.request(None)).pack(side='right')
            self.scale.state(['disabled'])
            root.protocol('WM_DELETE_WINDOW', self.close)
            root.after(40, self.poll)
            self.request(None)

        def display(self, value):
            self.percent.set(f'{value * 100 / 255:.1f}%')

        def changed(self, _=None):
            value = max(0, min(255, round(self.value.get())))
            self.display(value)
            if self.suppress or self.closing:
                return
            if self.debounce:
                self.root.after_cancel(self.debounce)
            self.debounce = self.root.after(120, lambda: self.request(value))

        def nudge(self, direction):
            if not self.suppress:
                self.choose(max(0, min(255, round(self.value.get()) + direction)))
            return 'break'

        def choose(self, value):
            if self.closing:
                return
            if self.debounce:
                self.root.after_cancel(self.debounce)
                self.debounce = None
            self.value.set(value)
            self.display(value)
            self.request(value)

        def request(self, value):
            self.debounce = None
            if self.closing:
                return
            if self.busy:
                self.pending = ('request', value)
                return
            self.busy = True
            self.status.set('Reading…' if value is None else 'Applying…')
            def work():
                try:
                    self.results.put((True, operate(value)))
                except Exception as exc:
                    self.results.put((False, str(exc)))
            threading.Thread(target=work, daemon=False).start()

        def poll(self):
            try:
                ok, result = self.results.get_nowait()
            except queue.Empty:
                pass
            else:
                self.busy = False
                if ok:
                    self.suppress = True
                    if self.pending is None:
                        self.value.set(result['brightness_byte'])
                        self.display(result['brightness_byte'])
                    self.scale.state(['!disabled'])
                    self.suppress = False
                    self.status.set('Set below Lenovo Low · stays set after closing' if 0 < result['brightness_byte'] < 77 else 'Backlight off' if result['brightness_byte'] == 0 else 'Ready · Lenovo Low is 30.2%')
                else:
                    self.status.set(result)
                if self.pending and not self.closing:
                    _, value = self.pending
                    self.pending = None
                    self.request(value)
            if self.closing and not self.busy:
                self.root.destroy()
                return
            self.root.after(40, self.poll)

        def close(self):
            self.closing = True
            self.pending = None
            if self.debounce:
                self.root.after_cancel(self.debounce)
                self.debounce = None
            if self.busy:
                self.status.set('Finishing current adjustment…')
            else:
                self.root.destroy()

    root = tk.Tk()
    App(root)
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description='Native PWM dimmer for the verified LOQ 15IRH8 keyboard.')
    parser.add_argument('--version', action='version', version=f'%(prog)s {VERSION}')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--read', action='store_true', help='Read brightness without changing it.')
    group.add_argument('--set-percent', type=float, metavar='0..100')
    group.add_argument('--set-byte', type=int, metavar='0..255')
    args = parser.parse_args()
    value = args.set_byte
    if args.set_percent is not None:
        if not math.isfinite(args.set_percent) or not 0 <= args.set_percent <= 100:
            parser.error('Percentage must be from 0 to 100.')
        value = round(args.set_percent * 255 / 100)
    if value is not None and not 0 <= value <= 255:
        parser.error('Brightness byte must be from 0 to 255.')
    if args.read or value is not None:
        try:
            print(json.dumps(operate(value), indent=2))
        except Exception as exc:
            print(json.dumps({'error': str(exc)}), file=sys.stderr)
            return 1
    else:
        show_gui()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
