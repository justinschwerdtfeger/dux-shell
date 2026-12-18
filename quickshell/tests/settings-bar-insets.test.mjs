import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import { loadScript } from "./qml-script.mjs";

const store = loadScript(new URL("../Common/settings/SettingsStore.js", import.meta.url));
const center = loadScript(new URL("../Modules/DBar/CenterLayout.js", import.meta.url));

test("legacy insets migrate independently of configVersion and stay idempotent", () => {
    const settings = {
        configVersion: 42,
        barInsetPaddingShared: 20,
        barConfigs: [
            { id: "legacy", barInsetPadding: 20 },
            { id: "zero", barInsetPadding: 0 },
            { id: "separate", barInsetPadding: 16, barInsetPaddingStart: 0, barInsetPaddingEnd: 48 },
            { id: "clean", barInsetPaddingStart: 4, barInsetPaddingEnd: 12 }
        ]
    };
    assert.equal(store.migrateLegacyBarInsets(settings), true);
    const plain = JSON.parse(JSON.stringify(settings));
    assert.equal(plain.configVersion, 42);
    assert.deepEqual(plain.barConfigs, [
        { id: "legacy", barInsetPaddingStart: 20, barInsetPaddingEnd: 20 },
        { id: "zero", barInsetPaddingStart: 0, barInsetPaddingEnd: 0 },
        { id: "separate", barInsetPaddingStart: 0, barInsetPaddingEnd: 48 },
        { id: "clean", barInsetPaddingStart: 4, barInsetPaddingEnd: 12 }
    ]);
    assert.equal(plain.barInsetPaddingStartShared, 20);
    assert.equal(plain.barInsetPaddingEndShared, 20);
    assert.equal("barInsetPaddingShared" in plain, false);
    assert.equal(store.migrateLegacyBarInsets(settings), false);
});

test("bar ends resolve independently and resetting a side preserves the other in local and synced modes", () => {
    const source = readFileSync(new URL("../Common/SettingsData.qml", import.meta.url), "utf8");
    const method = source.match(/^    function barInsetPaddingFor\([^]*?^    }/m);
    assert.ok(method, "SettingsData exposes bar inset resolution");
    const settings = vm.createContext({
        barInsetPaddingSyncAll: false,
        barInsetPaddingStartShared: -1,
        barInsetPaddingEndShared: -1
    });
    vm.runInContext(method[0], settings);
    const resolve = (config, auto = 4) => [settings.barInsetPaddingFor(config, false, auto), settings.barInsetPaddingFor(config, true, auto)];
    const config = { barInsetPaddingStart: 0, barInsetPaddingEnd: 48 };
    assert.deepEqual(resolve(config), [0, 48]);
    config.barInsetPaddingStart = -1;
    assert.deepEqual(resolve(config), [4, 48]);
    assert.deepEqual(resolve({ barInsetPaddingStart: -1, barInsetPaddingEnd: 0 }), [4, 0]);
    assert.deepEqual(resolve({ barInsetPaddingStart: null, barInsetPaddingEnd: 20 }, 8), [8, 20]);

    settings.barInsetPaddingSyncAll = true;
    assert.deepEqual(resolve(config), [4, 4]);
    settings.barInsetPaddingStartShared = 0;
    settings.barInsetPaddingEndShared = 32;
    assert.deepEqual(resolve(config), [0, 32]);
    settings.barInsetPaddingEndShared = -1;
    assert.deepEqual(resolve(config, 8), [0, 8]);
    settings.barInsetPaddingSyncAll = false;
    assert.deepEqual(resolve(config), [4, 48]);
});

test("asymmetric inset center offset shifts centered widgets", () => {
    const base = center.resolve([40, 40], 600, 4, "geometric", null, undefined, null, 0);
    const shifted = center.resolve([40, 40], 600, 4, "geometric", null, undefined, null, 12);
    assert.deepEqual(shifted.positions, base.positions.map(pos => pos + 12));
});
