/** Native Kargim controls and ComfyUI's live-to-decoded preview handoff. */
import { app, api, clearNodeOutputImages, hasNodePreview, revokeNodePreview } from './comfy/index.js';
import { CLASSIC_ID, installClassicQueue, randomClassicSeed } from './eclipse-kargim-classic-queue.js';
import { findExecutionNode } from './eclipse-seed-utils.js';
import { batchedNotifyVue, fitNodeToWidgets, isConfiguringGraph, isVueMode } from './eclipse-widget-utils.js';

const controls = new WeakMap();
const liveJobs = new Map();
const LAST_LABEL = '🌘 (Use Last Queued Seed)';

function installControls(node) {
    const widget = name => node.widgets.find(w => w.name === name);
    const seed = widget('seed'), tile = widget('tile_size'), tiled = widget('tiled_decode');
    const preview = widget('preview_mode'), nativeControl = widget('control_after_generate');
    if (nativeControl) {
        if (seed.linkedWidgets) seed.linkedWidgets = seed.linkedWidgets.filter(w => w !== nativeControl);
        node.removeWidget(nativeControl);
    }

    function setSeed(value) {
        seed.value = value;
        seed.callback?.(value);
        node.setDirtyCanvas(true, true);
    }
    const button = (label, action) => {
        const w = node.addWidget('button', label, '', action, { serialize: false });
        w.serialize = false;
        return w;
    };
    const random = button('🌑 Randomize Each Time', () => setSeed(-1));
    const fixed = button('🌕 New Fixed Random', () => setSeed(randomClassicSeed()));
    const last = button(LAST_LABEL, () => { if (!last.disabled) setSeed(state.last); });
    const buttons = [random, fixed, last];
    for (const w of buttons) node.widgets.splice(node.widgets.indexOf(w), 1);
    node.widgets.splice(node.widgets.indexOf(seed) + 1, 0, ...buttons);

    function refreshLast() {
        const available = state.last != null && String(seed.value) !== String(state.last);
        last.label = available ? `🌘 ${state.last}` : LAST_LABEL;
        last.disabled = !available;
        last.options.disabled = !available;
        if (isVueMode()) batchedNotifyVue(node);
        node.setDirtyCanvas(true, true);
    }
    function sync(fit) {
        const wired = node.inputs?.some(input => input.name === 'seed' && input.link != null);
        const hideTile = !tiled.value;
        const changed = !!tile.hidden !== hideTile || !!random.hidden !== wired;
        tile.hidden = hideTile;
        for (const w of buttons) w.hidden = wired;
        if (changed && fit && !node.imgs?.length) fitNodeToWidgets(node);
        refreshLast();
    }
    function syncPreview() {
        if (preview.value === 'None' && node.graph) clearPreview(node);
    }
    const state = {
        last: null, preview, sync, syncPreview,
        remember(value) { this.last = value; refreshLast(); },
    };
    controls.set(node, state);
    for (const [w, changed] of [[seed, refreshLast], [tiled, () => sync(true)], [preview, syncPreview]]) {
        const original = w.callback;
        w.callback = function (...args) {
            const result = original?.apply(this, args);
            changed();
            return result;
        };
    }
    sync(false);
    return state;
}

function endLive(node) {
    liveJobs.delete(node);
    revokeNodePreview(node);
    // Classic reloads a prior final after interruption only if its cached
    // output identity changes, even when the previous image URL is the same.
    node.images = null;
    node.preview = null;
    node.setDirtyCanvas(true, true);
}

function clearPreview(node) {
    endLive(node);
    clearNodeOutputImages(node);
    node.imgs = null;
    node.imageIndex = null;
    const widget = node.widgets.find(w => w.name === '$$canvas-image-preview' || w.type === 'IMAGE_PREVIEW');
    if (widget) {
        node.removeWidget(widget);
        fitNodeToWidgets(node);
    }
}

app.registerExtension({
    name: 'EclipseNova.KargimClassic',
    init() {
        // Nova's producer hooks wrap this in setup and pass on their resolved seeds.
        installClassicQueue(api, app, controls);
    },
    setup() {
        api.addEventListener('b_preview_with_metadata', ({ detail }) => {
            const node = findExecutionNode(app.rootGraph ?? app.graph, detail.displayNodeId);
            const state = controls.get(node);
            if (!state) return;
            if (state.preview.value !== 'None') liveJobs.set(node, detail.jobId);
            else queueMicrotask(() => { if (node.graph && state.preview.value === 'None') clearPreview(node); });
        });
        const failed = ({ detail }) => {
            for (const [node, job] of liveJobs) {
                if (job === detail.prompt_id) endLive(node);
            }
        };
        api.addEventListener('execution_error', failed);
        api.addEventListener('execution_interrupted', failed);
    },
    beforeRegisterNodeDef(nodeType, data) {
        if (data.name !== CLASSIC_ID) return;
        const proto = nodeType.prototype;
        // Nodes 2.0 renders a dedicated live image. Its reactive preview store
        // also drives this getter, including after a subgraph/viewport remount.
        Object.defineProperty(proto, 'hideOutputImages', {
            configurable: true, get() { return !!this.graph && isVueMode() && hasNodePreview(this); },
        });
        const created = proto.onNodeCreated, configured = proto.onConfigure, connected = proto.onConnectionsChange;
        const executed = proto.onExecuted, removed = proto.onRemoved;
        proto.onNodeCreated = function (...args) {
            const result = created?.apply(this, args);
            installControls(this);
            return result;
        };
        proto.onConfigure = function (...args) {
            const result = configured?.apply(this, args), state = controls.get(this);
            state?.sync(false);
            state?.syncPreview();
            return result;
        };
        proto.onConnectionsChange = function (type, slot, ...args) {
            const result = connected?.call(this, type, slot, ...args);
            if (type === LiteGraph.INPUT && this.inputs?.[slot]?.name === 'seed') {
                const fit = !isConfiguringGraph();
                queueMicrotask(() => controls.get(this)?.sync(fit));
            }
            return result;
        };
        proto.onExecuted = function (output, ...args) {
            const result = executed?.call(this, output, ...args);
            if (controls.get(this)?.preview.value === 'None') clearPreview(this);
            else endLive(this);
            return result;
        };
        proto.onRemoved = function (...args) {
            liveJobs.delete(this);
            return removed?.apply(this, args);
        };
    },
});
