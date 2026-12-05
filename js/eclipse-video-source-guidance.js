import { app } from './comfy/index.js';
import { openH3TemplateEditor } from './eclipse-h3-guidance-template.js';

const guidanceId = 'Video Source Guidance [Eclipse Nova]';
let hasCutMode = false;

function restoreCutSettings(graph) {
    const targetSlots = new Map();
    for (const node of graph.nodes ?? []) {
        if (node.type !== guidanceId) continue;
        const values = node.widgets_values;
        const named = node.widgets_values_named;
        const inputs = node.inputs ?? [];
        const index = inputs.findIndex(input => input.name === 'cuts_per_second');
        const rate = named?.cuts_per_second ?? values?.[5];
        if (index < 0 && !Number.isInteger(rate)) continue;

        const linked = inputs[index]?.link != null;
        let mode = 'None';
        if (linked || rate > 0) mode = 'Cuts per second';
        else if (rate === -1) mode = 'Auto Detection';
        const count = rate > 0 ? rate : 1;
        if (Array.isArray(values)) values.splice(5, 1, mode, count);
        if (named) {
            delete named.cuts_per_second;
            Object.assign(named, { cut_mode: mode, number_of_cuts: count });
        }
        if (index >= 0) {
            const input = inputs[index];
            input.name = 'number_of_cuts';
            input.widget = { ...input.widget, name: input.name };
            input.localized_name = 'Number of cuts';
            inputs.splice(index, 0, { name: 'cut_mode', type: 'COMBO', widget: { name: 'cut_mode' }, link: null });
            for (let slot = index + 1; slot < inputs.length; slot++) {
                if (inputs[slot].link != null) targetSlots.set(inputs[slot].link, slot);
            }
        }
    }

    if (!targetSlots.size) return;
    for (const link of graph.links ?? []) {
        const slot = targetSlots.get(Array.isArray(link) ? link[0] : link.id);
        if (slot === undefined) continue;
        if (Array.isArray(link)) link[4] = slot;
        else link.target_slot = slot;
    }
}

app.registerExtension({
    name: 'EclipseNova.VideoSourceGuidance',
    beforeRegisterNodeDef(type, data) {
        if (data.name !== guidanceId) return;
        hasCutMode = Boolean(data.input?.optional?.cut_mode);
        const created = type.prototype.onNodeCreated;
        type.prototype.onNodeCreated = function () {
            const result = created?.apply(this, arguments);
            let editor;
            this.addWidget('button', 'Edit H3 prompt template', null, () => {
                if (!editor?.open) editor = openH3TemplateEditor(this);
            }, { serialize: false });
            const removed = this.onRemoved;
            this.onRemoved = function () {
                if (editor?.open) editor.close();
                return removed?.apply(this, arguments);
            };
            return result;
        };
    },
    beforeConfigureGraph(graph) {
        if (!hasCutMode) return;
        restoreCutSettings(graph);
        for (const subgraph of graph.definitions?.subgraphs ?? []) restoreCutSettings(subgraph);
    },
});
