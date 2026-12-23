import { uploadFile, uploadBinary, getSelectedRowIds } from './upload.js';
import { ws_api, ws_wifi_params } from './websocket_api.js';

export function insertUIEsp32Tabs() {

    const insertNavEntry = (tabName, label) => {
        const existingLink = document.querySelector(`.nav-link[data-tab="${tabName}"]`);
        if (existingLink) return;

        const navList = document.querySelector('.app-nav ul');
        if (!navList) return;

        const aboutItem = navList.querySelector('[data-tab="about"]')?.closest('li');
        const item = document.createElement('li');
        const link = document.createElement('a');
        link.href = '#';
        link.className = 'nav-link';
        link.dataset.tab = tabName;
        link.textContent = label;
        item.appendChild(link);

        if (aboutItem) {
            navList.insertBefore(item, aboutItem);
        } else {
            navList.appendChild(item);
        }
    };

    const insertTabSection = (tabId) => {
        if (document.getElementById(tabId)) return;

        const tab = document.createElement('section');
        tab.id = tabId;
        tab.className = 'tab-content';
        tab.innerHTML = `
            <div class="layout-grid">
                <aside class="panel panel-status"></aside>
                <section class="panel panel-content"></section>
            </div>
        `;

        const aboutTab = document.getElementById('about-tab');
        if (aboutTab) {
            aboutTab.parentNode.insertBefore(tab, aboutTab);
        } else {
            container.appendChild(tab);
        }
    };

    const container = document.querySelector('.container');
    if (!container) return false;

    insertNavEntry('wifi', 'WiFi');
    insertNavEntry('esp-tools', 'ESP Tools');
    insertTabSection('wifi-tab');
    insertTabSection('esp-tools-tab');

    return true;
}

export class UIEsp32 {
    constructor() {
        this.ws = null;
        this.serverName = window.location.hostname;

        this.setupUI();

        document.addEventListener('ayab-webapp:tab-changed', (event) => {
            const { tabName } = event.detail || {};
            if (tabName === 'wifi') {
                this.sendWebSocketMessage({ id: ws_api.reqGetNetworkParam });
            }
            else if (tabName === 'esp-tools') {
                this.sendWebSocketMessage({ id: ws_api.reqListFiles });
            }
        });

        const connectWsButton = document.getElementById('connectWebSocketButton');
        connectWsButton.addEventListener('click', () => {
            const serverNameInput = document.getElementById('serverNameInput');
            serverNameInput.value = (this.serverName.length == 0) ? 'ayab.local' : this.serverName ;
            this.serverName = serverNameInput.value;
            this.connectWebSocket();
        });

        connectWsButton.click();
    }

    logToConsole(message, type = 'status-message') {
        const levelMap = {
            'status-message': 'info',
            'error-message': 'error',
            'tx-message': 'log',
            'rx-message': 'log',
            'warning-message': 'warn'
        };
        const method = levelMap[type] || 'log';
        console[method](message);
    }

    handleJSONMessage(data) {
        //this.logToConsole(`Message (text): ${data}`, 'rx-message');
        try {
            const message = JSON.parse(data);
            switch (message.id) {
                case ws_api.repSystemInfo: {
                    this.logToConsole(`AYAB-ESP32 firmware version: ${message.data.esp32_firmware.version}`, 'status-message');
                    const esp32FirmwareInfo = document.getElementById('esp32FirmwareInfo');
                    if (esp32FirmwareInfo) {
                        esp32FirmwareInfo.innerHTML = `
                        <table><tbody>
                        <tr><td>ESP-IDF version</td><td>${message.data['esp-idf'].version}</td></tr>
                        <tr><td>Firmware version</td><td>${message.data.esp32_firmware.version}</td></tr>
                        <tr><td>Date</td><td>${message.data.esp32_firmware.compile_date}</td></tr>
                        <tr><td>Time</td><td>${message.data.esp32_firmware.compile_time}</td></tr>
                        </tbody></table>
                        `;
                    }
                    break;
                }
                case ws_api.repGetNetworkParam:
                    for (const key in message.data) {
                        switch (key) {
                            case ws_wifi_params.ssid:
                                const ssidInput = document.getElementById(`wifi_${ws_wifi_params.ssid}`);
                                if (ssidInput) ssidInput.value = message.data[key];
                                break;
                            case ws_wifi_params.password:
                                const passwordInput = document.getElementById(`wifi_${ws_wifi_params.password}`);
                                if (passwordInput) passwordInput.value = message.data[key];
                                break;
                            case ws_wifi_params.hostname:
                                const hostnameInput = document.getElementById(`wifi_${ws_wifi_params.hostname}`);
                                if (hostnameInput) hostnameInput.value = message.data[key];
                                break;
                        }
                    }
                    break;
                case ws_api.repSetNetworkParam:
                    if (message.result === 0) {
                        this.logToConsole('WiFi parameters updated.', 'status-message');
                        alert('Wifi settings updated.');
                    } else {
                        this.logToConsole(`WiFi parameters failed (error=${message.result}).`, 'error-message');
                        alert(`Update failed (error=${message.result}).`);
                    }
                    break;
                case ws_api.repListFiles: {
                    const container = document.getElementById('littlefs-table');
                    const fileTable = message.data.list_files;
                    if (container && fileTable.length !== 0) {
                        let tableHTML = '<table>';
                        tableHTML += '<thead><tr><th><button class="btn btn-danger" id="littlefs-deleteButton">Delete</button></th><th>Name</th><th>Size</th></tr></thead>';
                        tableHTML += '<tbody>';
                        fileTable.forEach(item => {
                            tableHTML += '<tr>';
                            tableHTML += `<td><input type="checkbox" class="row-checkbox" id="checkbox-${item.name}" data-id="${item.name}"></td>`;
                            if ('url' in item) {
                                tableHTML += `<td><a href="http://${this.serverName}${item.url}">${item.name}</a></td>`;
                            } else {
                                tableHTML += `<td>${item.name}</td>`;
                            }
                            tableHTML += `<td>${item.size}</td>`;
                            tableHTML += '</tr>';
                        });
                        tableHTML += '</tbody>';
                        tableHTML += '</table>';
                        tableHTML += '<div id="littlefs-status"></div>';
                        container.innerHTML = tableHTML;
                    }

                    const littlefsDeleteButton = document.getElementById('littlefs-deleteButton');
                    const littlefsStatus = document.getElementById('littlefs-status');
                    if (littlefsDeleteButton) {
                        littlefsDeleteButton.addEventListener('click', () => {
                            const selectedIds = getSelectedRowIds('row-checkbox').map(name => `/${name}`);
                            if (selectedIds.length > 0) {
                                if (littlefsStatus) littlefsStatus.textContent = `Selected files: ${selectedIds.join(', ')}`;
                                this.sendWebSocketMessage({ id: ws_api.reqDeleteFiles, list_files: selectedIds });
                            } else if (littlefsStatus) {
                                littlefsStatus.textContent = 'No files selected.';
                            }
                        });
                    }
                    break;
                }
                case ws_api.repDeleteFiles: {
                    const littlefsStatus = document.getElementById('littlefs-status');
                    if (message.result === 0) {
                        if (littlefsStatus) littlefsStatus.textContent = 'File(s) deleted.';
                    } else if (littlefsStatus) {
                        littlefsStatus.textContent = 'Error occured.';
                    }
                    this.sendWebSocketMessage({ id: ws_api.reqListFiles });
                    break;
                }
                default:
                    this.logToConsole(`Unexpected message id received: ${message.id}`, 'error-message');
            }
        } catch (e) {
            console.error('Failed to parse JSON from WebSocket:', e);
            this.logToConsole(`Erreur parsing JSON: ${e.message}`, 'error-message');
        }
    }

    sendWebSocketMessage(message) {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            const jsonMessage = JSON.stringify(message);
            this.ws.send(jsonMessage);
            // this.logToConsole(`Message (text): ${jsonMessage}`, 'tx-message');
        } else {
            this.logToConsole('Error: WebSocket is not open, cannot send message.', 'error-message');
        }
    }

    connectWebSocket() {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.close();
        }
        const serverNameInput = document.getElementById('serverNameInput');
        const websocketUrl = `ws://${serverNameInput.value}/ws`;
        const wsStatus = document.getElementById('websocketStatus');

        if (wsStatus) wsStatus.textContent = 'Connecting...';
        this.logToConsole(`Trying to connect to ${websocketUrl}...`, 'status-message');

        try {
            this.ws = new WebSocket(websocketUrl);

            this.ws.onopen = () => {
                if (wsStatus) wsStatus.textContent = 'Connected';
                this.logToConsole('WebSocket connected.', 'status-message');
                const esp32FirmwareInfo = document.getElementById('esp32FirmwareInfo');
                if (esp32FirmwareInfo) esp32FirmwareInfo.innerHTML = '';
                this.sendWebSocketMessage({ id: ws_api.reqSystemInfo });
            };

            this.ws.onmessage = (event) => {
                if (typeof event.data === 'string') {
                    this.handleJSONMessage(event.data);
                } else if (!(event.data instanceof Blob) && !(event.data instanceof ArrayBuffer)) {
                    this.logToConsole('Received unknown websocket data type.', 'error-message');
                }
            };
            
            this.ws.onclose = (event) => {
                if (wsStatus) wsStatus.textContent = 'Disconnected';
                this.logToConsole(`WebSocket disconnected (code: ${event.code}, reason: ${event.reason || 'N/A'})`, 'status-message');
                if (this.ws) {
                    this.ws = null;
                }
            };

            this.ws.onerror = () => {
                if (wsStatus) wsStatus.textContent = 'Connection error';
                this.logToConsole('WebSocket error: Unable to connect', 'error-message');
                if (this.ws) {
                    this.ws.close();
                    this.ws = null;
                }
            };
        } catch (error) {
            if (wsStatus) wsStatus.textContent = 'Connection failed';
            this.logToConsole(`Failed to create WebSocket: ${error.message}`, 'status-message');
            this.ws = null;
        }
    }

    setupWifi() {
        const tab = document.getElementById('wifi-tab');
        if (!tab) return;

        const mainContent = tab.querySelector('.panel-content');
        const sidebarContent = tab.querySelector('.panel-status');

        if (mainContent) {
            mainContent.innerHTML = `
                <div class="panel-header">Network Status</div>
                <div class="settings-form">
                    <h2>WiFi setup</h2>
                    <p>If you want to connect to your WiFi network, enter the corresponding <b>SSID</b> and <b>password</b>.</p>
                    <p><b>Hostname</b> can be used to access the device using the <code>.local</code> domain name rather than an IP address, for example <a href="http://ayab.local">http://ayab.local</a>.</p>
                    <p style="color: red;">When the device cannot connect to a WiFi network, it falls back to Access Point mode which you can access using the SSID = 'AP Ayab WiFi'</p>
                </div>
            `;
        }

        if (sidebarContent) {
            sidebarContent.innerHTML = `
                <div class="panel-header">WiFi Settings</div>
                <div class="settings-form">
                    <form id="wifiForm" class="settings-form">
                        <div class="form-group">
                            <label for="wifi_${ws_wifi_params.ssid}">SSID</label>
                            <input type="text" id="wifi_${ws_wifi_params.ssid}" name="ssid" placeholder="WiFi network name (SSID)">
                        </div>
                        <div class="form-group">
                            <label for="wifi_${ws_wifi_params.password}">Password</label>
                            <input type="text" id="wifi_${ws_wifi_params.password}" name="password" placeholder="WiFi password">
                        </div>
                        <div class="form-group">
                            <label for="wifi_${ws_wifi_params.hostname}">Hostname</label>
                            <input type="text" id="wifi_${ws_wifi_params.hostname}" name="hostname" placeholder="Desired hostname">
                        </div>
                        <button type="submit" class="btn btn">Update</button>
                    </form>
                    <div class="form-group">
                        <label for="esp32FirmwareInfo">Device information:</label>
                        <span id="esp32FirmwareInfo">Not Available</span>
                    </div>
                    <div class="form-group">
                        <label for="websocketStatus">WebSocket Status:</label>
                        <span id="websocketStatus">Disconnected</span>
                    </div>
                    <div class="form-group">
                        <label for="serverNameInput">WebSocket Server</label>
                        <input type="text" id="serverNameInput" placeholder="Enter server name or IP" value="${this.serverName}">
                        <button type="button" class="btn btn" id="connectWebSocketButton">Connect</button>
                    </div>
                </div>
            `;
        }

        const wifiForm = document.getElementById('wifiForm');
        if (wifiForm) {
            wifiForm.addEventListener('submit', (event) => {
                event.preventDefault();
                const formData = new FormData(wifiForm);
                const message = { id: ws_api.reqSetNetworkParam, data: Object.fromEntries(formData.entries()) };
                this.sendWebSocketMessage(message);
            });
        }
    }

    setupTools() {
        const tab = document.getElementById('esp-tools-tab');
        if (!tab) return;

        const mainContent = tab.querySelector('.panel-content');
        const sidebarContent = tab.querySelector('.panel-status');

        if (mainContent) {
            mainContent.innerHTML = `
                <div class="panel-header">littlefs Directory</div>
                <div class="settings-form">
                    <div class="form-group">
                        <label for="littlefsFileInput">Select a file</label>
                        <div class="option-group">
                            <input type="file" id="littlefsFileInput" style="display:none;">
                            <button type="button" class="btn btn" id="littlefsBrowseButton">Browse</button>
                        </div>
                    </div>
                    <div class="form-group">
                        <label for="littlefsFilepath">Set path on server</label>
                        <div class="option-group" style="width:100%;">
                            <button type="button" class="btn btn" id="littlefsUploadButton">Upload</button>
                            <input type="text" id="littlefsFilepath" style="flex:1 1 auto; min-width:0; width:100%;">
                        </div>
                    </div>
                    <div id="littlefs-table"></div>
                </div>
            `;
        }

        if (sidebarContent) {
            sidebarContent.innerHTML = `
                <div class="panel-header">ESP32 Firmware</div>

                <div class="panel-header">Reset</div>
                <div class="control-section">
                    <button class="btn btn" id="resetESP32Button">ESP32</button>
                    <button class="btn btn" id="resetRA4M1Button">RA4M1</button>
                </div>
                <div class="panel-header">OTA Update</div>
                <div class="control-section">
                    <table><tbody>
                        <tr>
                            <td>Binary Type</td>
                            <td><select id="binaryType">
                                <option value="esp32_app" selected>ESP32 App</option>
                                <option value="esp32_littlefs">ESP32 Filesystem</option>
                                <option value="ra4m1_app">RA4M1 App</option>
                            </select></td>
                        </tr><tr>
                            <td>Select File</td>
                            <td>
                                <button type="button" class="btn btn" id="otaButton">Upload</button>
                                <input type="file" id="otaFileInput" style="display:none;" accept=".bin">
                            </td>
                        </tr>
                    </tbody><tbody id="otaProgressContainer" style="display:none;">
                        <tr>
                            <td><output id="otaLog"></output></td>
                            <td><button type="button" class="btn btn" id="otaAbortButton">Abort</button></td>
                        </tr><tr>
                            <td colspan="2"><progress id="otaProgressBar"></progress></td>
                        </tr>
                    </tbody></table>
                </div>
            `;
        }

        const littlefsFileInput = document.getElementById('littlefsFileInput');
        const littlefsBrowseButton = document.getElementById('littlefsBrowseButton');
        const littlefsUploadButton = document.getElementById('littlefsUploadButton');
        const resetESP32Button = document.getElementById('resetESP32Button');
        const resetRA4M1Button = document.getElementById('resetRA4M1Button');
        const otaButton = document.getElementById('otaButton');
        const otaFileInput = document.getElementById('otaFileInput');
        const otaAbortButton = document.getElementById('otaAbortButton');

        if (littlefsFileInput) {
            littlefsFileInput.addEventListener('change', (event) => {
                const files = event.target.files;
                const filepath = document.getElementById('littlefsFilepath');
                if (files && files[0] && filepath) filepath.value = files[0].name;
            });
        }

        if (littlefsBrowseButton && littlefsFileInput) {
            littlefsBrowseButton.addEventListener('click', () => littlefsFileInput.click());
        }

        if (littlefsUploadButton) {
            littlefsUploadButton.addEventListener('click', () => {
                uploadFile(() => {
                    this.sendWebSocketMessage({ id: ws_api.reqListFiles });
                });
            });
        }

        if (resetESP32Button) {
            resetESP32Button.addEventListener('click', () => {
                this.sendWebSocketMessage({ id: ws_api.reqESP32Reset });
                if (this.ws) this.ws.close();
                alert('ESP32 reset, you may have to reconnect');
            });
        }

        if (resetRA4M1Button) {
            resetRA4M1Button.addEventListener('click', () => {
                this.sendWebSocketMessage({ id: ws_api.reqRA4M1Reset });
            });
        }

        if (otaFileInput && otaButton) {
            otaFileInput.addEventListener('change', (event) => {
                uploadBinary(event.target.files);
            });
            otaButton.addEventListener('click', () => otaFileInput.click());
        }

        if (otaAbortButton && otaFileInput) {
            otaAbortButton.addEventListener('click', () => otaFileInput.click());
        }

    }

    setupUI() {
        this.setupWifi();
        this.setupTools();
    }
}
