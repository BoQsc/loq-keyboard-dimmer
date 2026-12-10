# SPDX-License-Identifier: 0BSD
"""Offline regression tests. No real device is enumerated or written."""
import contextlib
import hashlib
import importlib.util
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

APP_PATH = Path(__file__).resolve().parents[1] / 'loq_dimmer.py'
spec = importlib.util.spec_from_file_location('loq_dimmer_test_target', APP_PATH)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


def packet(command, address, space, count, value=0):
    return b'\x5a' + bytes([command]) + address.to_bytes(2, 'little') + bytes([space, count, value]) + bytes(10)


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.hid_patch = mock.patch.object(app.hid, 'HidD_SetFeature', side_effect=self.send)
        self.hid_patch.start()
        self.addCleanup(self.hid_patch.stop)
        self.keyboard = app.Keyboard(123)

    def send(self, handle, report, length):
        self.sent.append(bytes(report))
        return True

    def test_only_brightness_address_can_be_written(self):
        for value in (0, 1, 16, 77, 255):
            self.keyboard._send(packet(8, app.SHADOW, 1, 1, value))
        self.assertEqual(len(self.sent), 5)
        for address in (0, app.SELECTOR, app.PWM, 0xFFFF):
            with self.subTest(address=address), self.assertRaises(ValueError):
                self.keyboard._send(packet(8, address, 1, 1, 16))
        self.assertEqual(len(self.sent), 5)

    def test_multibyte_write_and_other_address_spaces_are_rejected(self):
        for space, count in ((1, 0), (1, 2), (0, 1), (255, 1)):
            with self.subTest(space=space, count=count), self.assertRaises(ValueError):
                self.keyboard._send(packet(8, app.SHADOW, space, count, 16))
        self.assertFalse(self.sent)

    def test_bootloader_and_unknown_commands_are_rejected(self):
        for command in (0, 6, 9, 0xC0, 0xC1, 0xC2, 0xC3, 0xC4, 0xD0, 0xD1):
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.keyboard._send(packet(command, 0, 1, 1))
        self.assertFalse(self.sent)

    def test_firmware_reads_cannot_escape_the_fingerprint_regions(self):
        for start, length, _ in app.FINGERPRINTS:
            self.keyboard._send(packet(5, start, 0, min(length, 10)))
            for address, count in ((start-1, 1), (start+length-1, 2), (start, 11)):
                with self.subTest(address=address, count=count), self.assertRaises(ValueError):
                    self.keyboard._send(packet(5, address, 0, count))
        with self.assertRaises(ValueError):
            self.keyboard._send(packet(5, 0, 0, 10))

    def test_ram_reads_are_limited_to_the_brightness_fields(self):
        for address in (app.SHADOW, app.PWM, app.SELECTOR):
            self.keyboard._send(packet(7, address, 1, 1))
        for request in (packet(7, 0, 1, 1), packet(7, app.SHADOW, 1, 2), packet(7, app.SHADOW, 0, 1)):
            with self.assertRaises(ValueError):
                self.keyboard._send(request)
        self.assertEqual(len(self.sent), 3)

    def test_malformed_reports_are_rejected(self):
        for request in (b'', bytes(17), bytes(18), b'\x5a' + bytes(15)):
            with self.assertRaises(ValueError):
                self.keyboard._send(request)
        self.assertFalse(self.sent)

    def test_invalid_brightness_is_rejected_before_hid(self):
        for value in (-1, 256, True, 1.5, '16', None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.keyboard.set_brightness(value)
        self.assertFalse(self.sent)

    def test_failed_readback_does_not_report_success(self):
        with mock.patch.object(self.keyboard, 'status', return_value={'brightness_byte': 77, 'output_byte': 77}), mock.patch.object(app.time, 'sleep'):
            with self.assertRaisesRegex(RuntimeError, 'did not hold'):
                self.keyboard.set_brightness(16)
        self.assertEqual(self.sent, [packet(8, app.SHADOW, 1, 1, 16)])


class FingerprintTests(unittest.TestCase):
    def test_synthetic_fingerprint_match_and_mismatch(self):
        # Synthetic data only: no vendor program bytes are included in tests.
        data = b'public test data, not firmware'
        expected = hashlib.sha256(data).hexdigest()
        keyboard = app.Keyboard(None)
        with mock.patch.object(app, 'FINGERPRINTS', ((0x100, len(data), expected),)), mock.patch.object(keyboard, 'read_code', side_effect=lambda a,n: data[a-0x100:a-0x100+n]):
            keyboard.verify_firmware()
        with mock.patch.object(app, 'FINGERPRINTS', ((0x100, len(data), '0'*64),)), mock.patch.object(keyboard, 'read_code', side_effect=lambda a,n: data[a-0x100:a-0x100+n]):
            with self.assertRaisesRegex(RuntimeError, 'firmware differs'):
                keyboard.verify_firmware()


class FakeKeyboard:
    def __init__(self):
        self.active = False
        self.reply_pending = False
        self.toggles = 0
        self.verify_failure = False
        self.bad_handshake = False

    def get(self):
        if not self.active:
            return b'\x5a' + bytes([255])*15 + b'\x00'
        if self.reply_pending:
            return packet(7, app.SELECTOR, 1, 1, 2)
        return b'\x5a' + app.KEY + b'\x00'

    def toggle_mode(self):
        self.active = not self.active
        self.reply_pending = False
        self.toggles += 1
        if self.bad_handshake and self.active:
            return bytes(17)
        return self.get()

    def verify_firmware(self):
        self.reply_pending = True
        if self.verify_failure:
            raise RuntimeError('synthetic firmware mismatch')


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.keyboard = FakeKeyboard()
        self.close_handle = self.stack.enter_context(mock.patch.object(app.kernel, 'CloseHandle'))
        self.release_mutex = self.stack.enter_context(mock.patch.object(app.kernel, 'ReleaseMutex'))
        self.stack.enter_context(mock.patch.object(app.kernel, 'CreateMutexW', return_value=11))
        self.wait = self.stack.enter_context(mock.patch.object(app.kernel, 'WaitForSingleObject', return_value=0))
        self.open_file = self.stack.enter_context(mock.patch.object(app.kernel, 'CreateFileW', return_value=22))
        self.stack.enter_context(mock.patch.object(app, 'find_path', return_value='synthetic-device'))
        self.stack.enter_context(mock.patch.object(app, 'Keyboard', return_value=self.keyboard))
        self.identity = (0x048D, 0xC986, 0x0600)
        def attrs(handle, ptr):
            ptr._obj.vendor, ptr._obj.product, ptr._obj.version = self.identity
            return True
        def ppd(handle, ptr):
            ptr._obj.value = 123
            return True
        def caps(preparsed, ptr):
            ptr._obj.usage_page, ptr._obj.usage, ptr._obj.feature_bytes = (0xFF89, 0x10, 17)
            return 0x110000
        self.stack.enter_context(mock.patch.object(app.hid, 'HidD_GetAttributes', side_effect=attrs))
        self.stack.enter_context(mock.patch.object(app.hid, 'HidD_GetPreparsedData', side_effect=ppd))
        self.stack.enter_context(mock.patch.object(app.hid, 'HidD_FreePreparsedData'))
        self.stack.enter_context(mock.patch.object(app.hid, 'HidP_GetCaps', side_effect=caps))

    def assert_released(self):
        self.assertFalse(self.keyboard.active)
        self.close_handle.assert_any_call(22)
        self.close_handle.assert_any_call(11)
        self.release_mutex.assert_called_once_with(11)

    def test_successful_session_exits_vendor_mode(self):
        with app.connect() as device:
            self.assertIs(device, self.keyboard)
            self.assertTrue(device.active)
        self.assertEqual(self.keyboard.toggles, 2)
        self.assert_released()

    def test_user_exception_still_cleans_up(self):
        with self.assertRaisesRegex(RuntimeError, 'test operation failed'):
            with app.connect():
                raise RuntimeError('test operation failed')
        self.assert_released()

    def test_fingerprint_mismatch_cleans_up_before_yield(self):
        self.keyboard.verify_failure = True
        with self.assertRaisesRegex(RuntimeError, 'synthetic firmware mismatch'):
            with app.connect():
                self.fail('Incompatible firmware was yielded')
        self.assert_released()

    def test_mismatched_device_is_not_given_vendor_commands(self):
        self.identity = (0x048D, 0xC986, 0x0601)
        with self.assertRaisesRegex(RuntimeError, 'identity differs'):
            with app.connect():
                self.fail('Incompatible identity was yielded')
        self.assertEqual(self.keyboard.toggles, 0)
        self.assert_released()

    def test_an_existing_vendor_session_is_not_toggled(self):
        self.keyboard.active = True
        with self.assertRaisesRegex(RuntimeError, 'Another utility'):
            with app.connect():
                self.fail('Existing session was disturbed')
        self.assertTrue(self.keyboard.active)
        self.assertEqual(self.keyboard.toggles, 0)

    def test_unconfirmed_handshake_is_recovered_when_mode_is_active(self):
        self.keyboard.bad_handshake = True
        with self.assertRaisesRegex(RuntimeError, 'handshake'):
            with app.connect():
                self.fail('Bad handshake was accepted')
        self.assert_released()

    def test_busy_mutex_does_not_open_a_device(self):
        self.wait.return_value = 0x102
        with self.assertRaisesRegex(RuntimeError, 'busy'):
            with app.connect():
                self.fail('Busy mutex was accepted')
        self.open_file.assert_not_called()
        self.release_mutex.assert_not_called()
        self.close_handle.assert_called_once_with(11)


class CliTests(unittest.TestCase):
    def test_invalid_percentage_never_reaches_hardware(self):
        for value in ('nan', 'inf', '-1', '101'):
            with self.subTest(value=value), mock.patch.object(sys, 'argv', ['loq_dimmer.py', '--set-percent', value]), mock.patch.object(app, 'operate') as operate, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    app.main()
                self.assertEqual(exc.exception.code, 2)
                operate.assert_not_called()

    def test_percent_is_rounded_to_one_pwm_byte(self):
        state = {'brightness_byte': 16, 'output_byte': 16}
        with mock.patch.object(sys, 'argv', ['loq_dimmer.py', '--set-percent', '6.3']), mock.patch.object(app, 'operate', return_value=state) as operate, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(app.main(), 0)
        operate.assert_called_once_with(16)


if __name__ == '__main__':
    unittest.main()
