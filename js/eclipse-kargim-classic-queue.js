/** Kargim Classic's native seed widget and the concrete seed in a queued workflow. */
import { queueEntries } from './eclipse-execution-scope.js';
import { randomSeed, validSeed } from './eclipse-panel-seed.js';
import { NODE_ID as SEED_ID } from './eclipse-seed-state.js';
import { NODE_ID as DUAL_SEED_ID, KEYS as DUAL_SEED_KEYS } from './eclipse-dual-seed-state.js';
import { findExecutionNode, findWorkflowNode } from './eclipse-seed-utils.js';

export const CLASSIC_ID = 'Eclipse KSampler (Kargim Classic) [Eclipse Nova]';
const SEED_WIDGET_INDEX = 9;
const MAX_WIDGET_SEED = BigInt(Number.MAX_SAFE_INTEGER);
export const randomClassicSeed = () => Number(BigInt(randomSeed()) & MAX_WIDGET_SEED);

function resolveShortcut(value, last) {
    if (value === -1) return randomClassicSeed();
    if (value !== -2 && value !== -3) return value;
    if (last == null) return randomClassicSeed();
    return Number((BigInt(last) + (value === -2 ? 1n : -1n)) & MAX_WIDGET_SEED);
}

// Keep a large wired INT exact in JSON and when recalled into the numeric widget.
function widgetSeed(value) {
    if (Number.isSafeInteger(value) && value >= 0) return value;
    if (!validSeed(value)) return null;
    return BigInt(value) <= MAX_WIDGET_SEED ? Number(value) : value;
}

// ComfyUI already flattened reroutes, virtual links and subgraph boundaries in
// the API prompt. Read fixed producer snapshots without drawing a second
// random value. The backend reports outputs that only exist at execution time.
function linkedSeed(output, link) {
    const seen = new Set();
    while (Array.isArray(link)) {
        const [id, slot] = link, source = output[id];
        if (seen.has(id) || !source) return null;
        seen.add(id);
        if (source.class_type === SEED_ID || source.class_type === DUAL_SEED_ID) {
            let config;
            try { config = JSON.parse(source.inputs.configuration); } catch { return null; }
            const seed = source.class_type === DUAL_SEED_ID ? config.seeds?.[DUAL_SEED_KEYS[slot]]
                : slot === 0 ? config.seed : null;
            return seed?.policy === 'fixed' ? widgetSeed(seed.value) : null;
        }
        if (slot !== 0) return null;
        if (source.class_type === 'Seed (rgthree)') return widgetSeed(source.inputs.seed);
        if (source.class_type !== 'PrimitiveInt' && source.class_type !== 'Integer Generate [Eclipse Nova]') return null;
        link = source.inputs.value;
    }
    return widgetSeed(link);
}

function saveSeed(workflow, item) {
    const saved = findWorkflowNode(workflow, item.id);
    if (!saved || item.seed == null) return;
    if (item.index >= 0 && item.index < (saved.widgets_values?.length ?? 0)) saved.widgets_values[item.index] = item.seed;
    if (saved.widgets_values_named) saved.widgets_values_named.seed = item.seed;
}

export function installClassicQueue(api, app, controls) {
    const original = api.queuePrompt;
    let submitting = Promise.resolve();
    const root = () => app.rootGraph ?? app.graph;
    const executed = ({ detail }) => {
        const seed = widgetSeed(detail?.output?.eclipse_classic_seed?.at(-1));
        if (seed == null) return;
        const state = controls.get(findExecutionNode(root(), detail.display_node ?? detail.node));
        if (!state) return;
        // A fast or cached execution can finish before POST /prompt returns.
        state.executed = { id: detail.prompt_id, seed };
        if (state.queuedId === detail.prompt_id) state.remember(seed);
    };
    api.addEventListener('executed', executed);

    function queue(number, prompt, ...args) {
        const entries = queueEntries(prompt, args[0], entry => entry.class_type === CLASSIC_ID);
        if (!entries.length) return original.call(this, number, prompt, ...args);
        // Workflow metadata can contain reactive proxies. Copy its wire format
        // so inspecting, saving or resubmitting the editor still sees the shortcut.
        const snapshot = JSON.parse(JSON.stringify(prompt));
        const currentGraph = root();
        const graph = snapshot.workflow?.id && currentGraph?.id !== snapshot.workflow.id ? null : currentGraph;
        const submit = async () => {
            const updates = [], unresolved = [];
            for (const [id] of entries) {
                const node = findExecutionNode(graph, id), state = controls.get(node);
                const inputs = snapshot.output[id].inputs;
                let seed;
                if (Array.isArray(inputs.seed)) {
                    seed = linkedSeed(snapshot.output, inputs.seed);
                } else {
                    seed = resolveShortcut(inputs.seed, state?.last);
                    inputs.seed = seed;
                }
                const index = state ? node.widgets.filter(w => w.serialize !== false).findIndex(w => w.name === 'seed') : SEED_WIDGET_INDEX;
                const item = { id, index, state, seed };
                saveSeed(snapshot.workflow, item);
                if (state) updates.push(item);
                if (Array.isArray(inputs.seed) && seed == null) unresolved.push(item);
            }
            // An installed rgthree Seed resolves its random value in this event.
            // Subscribe after its live nodes, for this submission only, and use
            // the value its handler actually chose. Never advance the producer.
            const events = unresolved.length ? globalThis.rgthree : null;
            const afterProducers = ({ detail }) => {
                if (detail.workflow !== snapshot.workflow) return;
                for (const item of unresolved) {
                    const input = detail.output?.[item.id]?.inputs.seed;
                    if (!Array.isArray(input)) continue;
                    item.seed = linkedSeed(detail.output, input);
                    saveSeed(detail.workflow, item);
                }
            };
            let result;
            events?.addEventListener('comfy-api-queue-prompt-before', afterProducers);
            try { result = await original.call(this, number, snapshot, ...args); }
            finally { events?.removeEventListener('comfy-api-queue-prompt-before', afterProducers); }
            if (result?.prompt_id) for (const { state, seed } of updates) {
                state.queuedId = result.prompt_id;
                const effective = state.executed?.id === result.prompt_id ? state.executed.seed : seed;
                if (effective != null) state.remember(effective);
            }
            return result;
        };
        // Two concurrent submissions must advance from the last accepted seed.
        const result = submitting.then(submit);
        submitting = result.catch(() => {});
        return result;
    }
    api.queuePrompt = queue;
    return () => {
        if (api.queuePrompt === queue) api.queuePrompt = original;
        api.removeEventListener('executed', executed);
    };
}
