# LOQ Keyboard Dimmer

**Experimental Windows keyboard dimmer for one verified Lenovo LOQ 15IRH8 configuration.** It exposes 256 hardware PWM settings, including brightness below Lenovo's normal Low preset.

[License: 0BSD](LICENSE)

## Compatibility

| Item | Verified value |
| --- | --- |
| Laptop | Lenovo LOQ 15IRH8, Type 82XV |
| Keyboard USB identity | `048D:C986`, revision `0600` |
| Controller product string | `ITE Device(8176)` |
| Keyboard firmware | `L380_8176_FW_V0006` |
| Operating system tested | Windows 10 Home, build 19045 |
| Python tested on hardware | Python 3.15 with Tkinter |

Only **one physical laptop** has been tested. The laptop model alone is not a compatibility guarantee. The application checks USB/HID identity and specific firmware code before a brightness write. Unsupported firmware is refused; there is no force override.

## Run

1. Install Python 3 for Windows with Tkinter and the Windows launcher if needed. No additional Python packages are required.
2. Download this repository using **Code → Download ZIP**, then extract it.
3. Double-click **Open LOQ Dimmer.cmd**, or run this command in the extracted folder:

```powershell
py loq_dimmer.py
```

Administrator access is not required on the verified machine. The program does not install a driver or change your execution policy.

## Adjust brightness

Drag the 0–100% slider. Use the left/right arrow keys while the slider has focus for the smallest adjustment. Presets provide Off, approximately 2%, approximately 6%, Lenovo Low, and High.

| Setting | PWM byte | Percentage of the 255-step scale |
| --- | ---: | ---: |
| Off | 0 | 0% |
| Very dim | 5 | 1.96% |
| Verified dim test | 16 | 6.27% |
| Lenovo Low | 77 | 30.20% |
| High | 255 | 100% |

Percentages describe the requested hardware PWM duty setting, **not measured light output or perceived brightness**. Each step is approximately 0.39 percentage points.

The selected value remains after closing; a resident process is not needed to hold it. **Fn + Space** replaces it with a native preset. Controller reinitialization may also reset it. Sleep/resume and other power-state behavior have not been exhaustively tested. Click **Refresh** after using Fn + Space to read the current value.

## Command line

```powershell
py loq_dimmer.py --read
py loq_dimmer.py --set-percent 6.3
py loq_dimmer.py --set-byte 16
py loq_dimmer.py --version
```

`--read` reports brightness and checks compatibility without setting brightness. Opening the GUI also reads first and does not apply a default brightness.

## Scope and limitations

This program writes one **volatile brightness byte** in the verified keyboard controller. It does not flash firmware, enter a bootloader, install a driver, add startup tasks, capture keystrokes, or create dimming through host-driven on/off pulses.

Controller writes remain experimental. Limited testing does not establish safety for every device or operating state. If a custom setting is unwanted, use **Fn + Space** to select a normal Lenovo preset. Stop using the tool if the keyboard behaves unexpectedly.

Keep the compatibility checks intact. Do not copy these addresses to another firmware version without investigating that version separately. Do not run competing keyboard-control or firmware-update utilities at the same time.

## Troubleshooting and reports

Run `py loq_dimmer.py --read` from PowerShell to see an error instead of using the windowless launcher. Include the error, laptop model, Python version and Windows version in a functionality report.

**Do not attach firmware dumps, BIOS installers, ACPI dumps, decompiled code, confidential schematics, serial numbers or full personal system reports to public issues.** A model name and a short error message are sufficient to start a compatibility discussion. Do not bypass the firmware check to obtain a result.

## Development

The application uses only Python's standard library and built-in Windows HID/SetupAPI libraries. Offline tests mock hardware calls and do not adjust a keyboard:

```powershell
py -m unittest discover -s tests -v
```

See [CHANGELOG.md](CHANGELOG.md) for release history and [SOURCE-NOTES.txt](SOURCE-NOTES.txt) for research provenance. This project was developed with AI assistance and tested against the owner's keyboard. The development process was not clean-room; public reference implementations and disassembly were inspected. No reference implementation, firmware image or disassembly is distributed here.

## License and names

The original project code and documentation are offered under the [BSD Zero Clause license (0BSD)](LICENSE), to the extent the contributors hold relevant rights. External firmware, libraries and reference projects retain their own rights and licenses.

This independent project is not affiliated with or endorsed by Lenovo or ITE. Product names identify compatible hardware. No manufacturer branding assets are included.
