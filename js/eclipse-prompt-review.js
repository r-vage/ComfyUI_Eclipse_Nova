/** Eclipse Nova — edit incoming prompts and continue the same queue. */
import { app } from './comfy/index.js';
import { ConfigurationPanel } from './eclipse-configuration-panel.js';
import { element, button, ensurePanelStyle } from './eclipse-panel-controls.js';
import { ReviewActions, scheduleReviewSync, syncPendingReviews } from './eclipse-review-actions.js';

const NODE = 'Prompt Review [Eclipse Nova]';
const WIDGET = 'ECLIPSE_NOVA_PROMPT_REVIEW';
const controllers = new WeakMap();

export class PromptReviewState {
    constructor(raw, _spec, editor = {}) {
        this.config = JSON.parse(typeof raw === 'string' ? raw : JSON.stringify(raw));
        this.editor = JSON.parse(JSON.stringify(editor));
        const c = this.config;
        if (c?.version !== 1 || typeof c.pause !== 'boolean' || typeof c.source !== 'string'
            || !Array.isArray(c.edits) || c.edits.some(t => typeof t !== 'string')) throw Error('Invalid prompt review configuration.');
        // Review results are saved editor state, not changed execution inputs.
        // Otherwise a selector's continuation invalidates this node and every
        // downstream sampler even though the approved prompts are unchanged.
        const draft = this.editor.draft;
        if (typeof draft?.source !== 'string' || !Array.isArray(draft.edits)
            || draft.edits.some(t => typeof t !== 'string')) {
            this.editor.draft = { source: c.source, edits: [...c.edits] };
        }
    }
    value() { return JSON.stringify(this.config); }
    get draft() { return this.editor.draft; }
    saveEdits() {
        if (!this.draft.source || !this.draft.edits.length) return;
        this.config.source = this.draft.source;
        this.config.edits = [...this.draft.edits];
        this.editor.pendingEdits = true;
    }
    editText(value, forNextQueue) {
        if (!this.draft.edits.length || this.draft.edits[this.selected] === value) return;
        this.draft.edits[this.selected] = value;
        if (forNextQueue) this.saveEdits();
    }
    togglePause() {
        this.config.pause = !this.config.pause;
        if (!this.config.pause) this.saveEdits();
    }
    load(packet, preserveDraft = false) {
        const same = this.draft.source === packet.source && this.draft.edits.length === packet.texts.length;
        const applied = same && this.draft.edits.every((text, index) => text === packet.texts[index]);
        if ((!preserveDraft && !this.editor.pendingEdits) || !same) this.draft.edits = [...packet.texts];
        if (!same || applied) delete this.editor.pendingEdits;
        this.draft.source = packet.source;
        this.editor.originals = [...packet.originals];
        this.editor.hasFirst = packet.has_first;
        if (!same || !Number.isInteger(this.editor.selected) || this.editor.selected < 0 || this.editor.selected >= packet.texts.length) this.editor.selected = 0;
    }
    get selected() { return this.editor.selected ?? 0; }
}

class PromptReviewForm {
    constructor(controller) {
        this.controller = controller;
        this.review = new ReviewActions(controller,
            packet => controller.edit(s => s.load(packet, packet.status === 'waiting')),
            { kind: 'prompts', readEdits: () => this.state.draft.edits });
    }
    get state() { return this.controller.state; }
    render() {
        const c = this.controller, state = this.state, review = this.review;
        const content = element('div', 'en-panel-content');
        content.append(review.bar(state.config.pause, () => c.edit(s => s.togglePause())));
        const texts = state.draft.edits;
        if (texts.length) {
            const label = element('div', 'en-panel-field'), select = element('select');
            select.setAttribute('aria-label', 'Prompt to review');
            texts.forEach((_text, index) => {
                const name = state.editor.hasFirst ? index === 0 ? 'First prompt' : `Prompt ${index + 1}` : `Prompt ${index + 1}`;
                const option = element('option', '', name); option.value = index; select.append(option);
            });
            select.value = state.selected;
            select.onchange = () => c.edit(s => { s.editor.selected = Number(select.value); });
            const navigation = element('div', 'en-panel-bar en-review-navigation');
            const previous = button('◀', 'Previous prompt', () => c.edit(s => { s.editor.selected = Math.max(0, s.selected - 1); }));
            const next = button('▶', 'Next prompt', () => c.edit(s => { s.editor.selected = Math.min(s.draft.edits.length - 1, s.selected + 1); }));
            previous.className = next.className = 'en-review-step';
            previous.disabled = state.selected === 0;
            next.disabled = state.selected === texts.length - 1;
            navigation.append(select, previous, next);
            label.append(element('span', '', `${texts.length} prompt${texts.length === 1 ? '' : 's'}`), navigation); content.append(label);
        }
        const field = element('label', 'en-panel-field en-review-text'), text = element('textarea');
        text.setAttribute('aria-label', 'Prompt text'); text.spellcheck = false;
        text.value = texts[state.selected] ?? ''; text.readOnly = !texts.length || !!review.request;
        text.placeholder = 'Incoming prompts appear here when the node runs.';
        const editText = value => {
            if (!review.active) review.message = 'Edits saved · queue again to use them.';
            c.edit(s => s.editText(value, !review.active), false);
        };
        text.oninput = () => editText(text.value);
        field.append(text); content.append(field);
        const actions = element('div', 'en-panel-bar');
        const reset = button('Reset this prompt', 'Restore the text received from the source.', () => { editText(state.editor.originals[state.selected]); this.render(); });
        reset.disabled = !texts.length || !!review.request;
        actions.append(reset, button('Refresh status', 'Reconnect to a waiting review after reloading the workflow.', syncPendingReviews)); content.append(actions);
        this.status = element('div', 'en-panel-note'); this.status.setAttribute('role', 'status'); content.append(this.status);
        for (const control of content.querySelectorAll('button:not(.en-review-step)')) control.setAttribute('aria-label', control.textContent);
        c.root.replaceChildren(content); this.syncSummaries(); c.measure();
    }
    syncSummaries() {
        if (this.status) this.status.textContent = this.review.message || (this.state.config.pause ? 'Pause on · review changed inputs; reuse completed reviews.' : 'Pause off · edit the displayed text and queue again to use it.');
    }
    dispose() { if (this.controller.disposed) this.review.dispose(); }
}

app.registerExtension({
    name: 'EclipseNova.PromptReview',
    setup() {
        ensurePanelStyle();
        if (!document.getElementById('en-prompt-review-style')) {
            const style = element('style'); style.id = 'en-prompt-review-style';
            style.textContent = '.en-prompt-review .en-panel-content{display:flex;flex-direction:column;height:100%;min-height:0}.en-prompt-review .en-review-text{display:flex;flex-direction:column;flex:1;min-height:90px}.en-prompt-review textarea{flex:1;min-height:60px;resize:none;width:100%;box-sizing:border-box}.en-prompt-review .en-review-navigation{flex-wrap:nowrap}.en-prompt-review .en-review-navigation select{flex:1;min-width:0;min-height:28px;padding:4px 6px;font:inherit;cursor:pointer;border:1px solid var(--en-select-border);border-radius:var(--en-pill-radius);background:var(--en-select-bg);color:var(--en-select-text);color-scheme:var(--en-color-scheme)}.en-prompt-review .en-review-navigation select option{background:var(--en-menu-bg);color:var(--en-text)}.en-prompt-review .en-review-navigation .en-review-step{flex:0 0 28px;min-height:28px;padding:4px 0}';
            document.head.append(style);
        }
    },
    getCustomWidgets() {
        return { [WIDGET](node, name, inputData) {
            const controller = new ConfigurationPanel(node, name, inputData[1], {
                State: PromptReviewState, Form: PromptReviewForm, widgetType: WIDGET, editorKey: 'eclipsePromptReview',
                className: 'en-prompt-review', label: 'Prompt Review', fillHeight: true, minHeight: 330,
                onDispose: node => controllers.delete(node),
            });
            controllers.set(node, controller); return { widget: controller.widget, minWidth: 400, minHeight: 410 };
        } };
    },
    beforeRegisterNodeDef(nodeType, data) {
        if (data.name !== NODE) return;
        for (const method of ['onConfigure', 'onAdded', 'onGraphConfigured']) {
            const original = nodeType.prototype[method];
            nodeType.prototype[method] = function (...args) {
                const result = original?.apply(this, args), controller = controllers.get(this);
                if (controller && !controller.disposed) {
                    if (method === 'onConfigure') controller.restore(controller.value());
                    controller.bindHost();
                    if (method === 'onGraphConfigured') scheduleReviewSync();
                }
                return result;
            };
        }
        const executed = nodeType.prototype.onExecuted;
        nodeType.prototype.onExecuted = function (output) {
            const result = executed?.apply(this, arguments);
            const packet = output?.prompt_review?.[0];
            if (packet) controllers.get(this)?.form.review.receive(packet);
            return result;
        };
    },
});
