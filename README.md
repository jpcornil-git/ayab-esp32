![CodeRabbit Pull Request Reviews](https://img.shields.io/coderabbit/prs/github/jpcornil-git/ayab-esp32)

# ESP32 WebApp platform for Ayab

**UnoR4 WiFi** (esp32s3) platform to support ayab webapp development

## Features
- [ayabAsync-firmware](https://github.com/jpcornil-git/ayabAsync-firmware) (stored on flash and loaded on RA4M1 MCU)
- WiFi connectivity
    - STA mode with DHCP client for normal operations
    - AP mode with DHCP server when there is no WiFi or to configure WiFi
- mDNS server to access device by name rather than IP address (default=ayab.local) 
- websocket communication enabling ayab api over a network (with embedded/external webapp or ayab-desktop)
- USB serial communication (legacy/wired mode)
- http server to access the embedded [ayab-webapp](https://github.com/jpcornil-git/ayab-webapp)
- LITTLEFS file system to store http server files (html, css, js, ...)
- Over-The-Air (OTA) updates for:
    - esp32 firmware
    - ayabAsync (RA4M1) firmware
    - LITTLEFS file system (full partition or individual files)

## How to build
- Clone this repository
- Command line:
    - Setup IDF environment
        ``` bash
        > source <idf path >/esp-idf/export.sh
        ```
    - Check desired ayabAsync-firmware and ayab-webapp versions in external-artifacts.json
    - Build project
        ``` bash
        > idf.py build
        ```
- VS Code:
    - Install vscode & tools: https://docs.espressif.com/projects/vscode-esp-idf-extension/en/latest/prerequisites.html
    - Install esp-idf vscode extension: https://docs.espressif.com/projects/vscode-esp-idf-extension/en/latest/installation.html
    - Import this project within vscode
    - **Important**: Set target to `esp32s3` (extension doesn't take CONFIG_IDF_TARGET from sdkconfig.defaults into account to setup target)
    - Build project

## Serial monitor (system logs)
Connect the UnoR4 USB interface to your computer and start a serial console (minicom, putty, ...) or a webserial application with a baud rate set to 115200 for the corresponding port.

This USB interface opens two serial ports:
- One for AYAB communication, e.g. /dev/ttyUSB0
- One for system logs, e.g. /dev/ttyUSB1 

## Flash Update
### Install ayab-esp32
- Find *download* and *gnd* pin  on the 6-pin header next to the USB-C connector and short them with a jumper
- Connect UnoR4 USB (or reboot ESP32 to take above into account)
- Run one the following method to write the flash image produced above:
    - command line :
        ``` bash
        > esptool.py write_flash 0x0 build/ayab-esp32_flash.bin
        ```
    - web application: https://espressif.github.io/esptool-js/ (flash from 0x0 and use 460800 for the baud rate)
    - Wait until the flash update is completely finished !
- Disconnect UnoR4 USB
- Remove jumper and restart (unplug USB)
    - Note: at first boot the RA4M1 flash is updated (~3-4 seconds extra to boot) and device will fall back in AP mode (ãfter ~10s/3 failing attempt to connect to WiFi) 
- Connect to device's WiFi (SSID="AP Ayab Wifi")
    - Navigate to http://ayab.local or http://192.168.4.1 and set your WiFi credentials from the WiFi menu
        - Android phone doesn't support mDNS -> use http://192.168.4.1 instead of ayab.local
    - Restart to connect device to your WiFi network
    - Navigate to ayab.local

### Restore factory firmware
- See https://support.arduino.cc/hc/en-us/articles/16379769332892-Restore-the-USB-connectivity-firmware-on-UNO-R4-WiFi-with-espflash

### Flash recovery (Espressif's Flash Download Tool):
- This tool can be used to e.g. recover a bricked device (bootloader partition corrupted)
- https://docs.espressif.com/projects/esp-test-tools/en/latest/esp32/production_stage/tools/flash_download_tool.html
- Flash new bootloader (or full flash binary) at address 0x0

## UnoR4 Serial connectivity
- Schematics: https://docs.arduino.cc/resources/schematics/ABX00087-schematics.pdf

```
            +-------+                    +-------+
USBSerial --| ESP32 |--Serial0--Serial --| RA4M1 |-- Serial1-- pin header
(USBCDC)    |       | (Tx/43, Rx/44)     |       |
            |       |--Serial1--Serial2--|       |
            |       |                    |       |
            |       |--gpio4 -- Reset  --|       |
            |       |                    |       |
            |       |--gpio9 -- MD/Boot--|       |
            +-------+                    +-------+
```



