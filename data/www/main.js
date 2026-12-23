import { initializeApp as initializeExternalApp } from './dist/app.js';
import { insertUIEsp32Tabs, UIEsp32 } from './esp32/UIEsp32.js';

function initializeApp() {
    // Add the ESP32 tabs to the UI before the external App binds tab navigation
    const hasEsp32Tabs = insertUIEsp32Tabs();
    // Initialize the external App
    initializeExternalApp();
    // Call UIEsp32 after the external App (display logs in the potentially redirected console)
    if (hasEsp32Tabs) {
        new UIEsp32();
    }
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initializeApp);
} else {
    initializeApp();
}