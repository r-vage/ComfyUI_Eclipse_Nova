/** Keep BiRefNet's background picker and batch control independent on workflow reload. */
import { app } from './comfy/index.js';

app.registerExtension({
    name: 'EclipseNova.BiRefNet',
    beforeRegisterNodeDef(type, data) {
        if (data.name !== 'BiRefNet Background Removal [Eclipse Nova]') return;

        const addWidget = type.prototype.addCustomWidget;
        type.prototype.addCustomWidget = function (widget) {
            // Legacy color extensions add another picker on creation and on every configure.
            if (widget.name === 'background_color') {
                const picker = this.widgets?.find(existing => existing.name === widget.name);
                if (picker) return picker;
            }
            return addWidget.call(this, widget);
        };

        const configure = type.prototype.onConfigure;
        const batchOptions = data.input.optional?.frames_per_batch?.[1];
        type.prototype.onConfigure = function (info) {
            const result = configure?.apply(this, arguments);
            const batch = this.widgets?.find(widget => widget.name === 'frames_per_batch');
            // In saves from before batching, a duplicate hex value can occupy the new widget's position.
            if (batchOptions && typeof batch?.value === 'string' && batch.value.startsWith('#')) {
                const saved = info.widgets_values_named?.frames_per_batch;
                batch.value = Number.isInteger(saved) && saved >= batchOptions.min && saved <= batchOptions.max
                    ? saved : batchOptions.default;
            }
            return result;
        };
    },
});
