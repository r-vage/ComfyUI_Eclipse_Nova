/** Shared single-socket output selector and legacy workflow migration. */
import { button } from './eclipse-panel-controls.js';

export const textOutputLabel = asList => asList ? 'String List' : 'String';

export function textOutputButton(controller) {
    const asList = !!controller.state.config.as_list, label = textOutputLabel(asList);
    const control = button(label, label, () => controller.edit(state => state.toggleOutput()));
    control.setAttribute('aria-pressed', String(asList));
    control.title = asList
        ? 'One item per nonblank line. Switch to String for the entire text.'
        : 'One complete text with line breaks. Switch to String List for individual lines.';
    return control;
}

function setMode(values, key, asList) {
    if (typeof values?.[key] !== 'string') return;
    let config;
    try { config = JSON.parse(values[key]); }
    catch { return; } // Leave invalid configurations for the editor to report.
    if (config?.version !== 1) return;
    config.as_list = asList ?? (config.as_list === true);
    values[key] = JSON.stringify(config);
}

// Comfy restores saved sockets before connecting links. Update both sides of
// each legacy output here, while link IDs are still local to their own graph.
export function migrateTextOutputs(graph, nodeId, listName) {
    for (const subgraph of graph?.definitions?.subgraphs ?? []) migrateTextOutputs(subgraph, nodeId, listName);
    const legacy = new Map();
    for (const node of graph?.nodes ?? []) {
        const outputs = node.outputs;
        if (node.type !== nodeId || outputs?.length !== 2
            || outputs[0]?.name !== 'string' || outputs[1]?.name !== listName) continue;
        legacy.set(String(node.id), { node, links: outputs.map(output => new Set(output.links)) });
    }
    if (!legacy.size) return;
    for (const link of graph.links ?? []) {
        // Workflow 0.4 stores link tuples and 1.0 uses named fields.
        const tuple = Array.isArray(link);
        const source = legacy.get(String(tuple ? link[1] : link.origin_id));
        const slot = tuple ? link[2] : link.origin_slot;
        if (!source || (slot !== 0 && slot !== 1)) continue;
        source.links[slot].add(tuple ? link[0] : link.id);
        if (slot === 1) link[tuple ? 2 : 'origin_slot'] = 0;
    }
    for (const { node, links: [strings, lines] } of legacy.values()) {
        // Both or neither connected has no unique mode. Keep a saved choice
        // when available, otherwise use the normal String default.
        const asList = !!strings.size === !!lines.size ? undefined : !!lines.size;
        setMode(node.widgets_values, Array.isArray(node.widgets_values) ? 0 : 'configuration', asList);
        setMode(node.widgets_values_named, 'configuration', asList);
        const links = [...new Set([...strings, ...lines])];
        const [first, second] = node.outputs;
        node.outputs = [{ ...first, shape: second.shape ?? 6, links: links.length ? links : null }];
    }
}
