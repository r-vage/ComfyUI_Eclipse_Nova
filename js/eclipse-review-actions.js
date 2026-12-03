/** Controls and session recovery for reviewing values in a running queue. */
import { app, api } from './comfy/index.js';
import { button, element } from './eclipse-panel-controls.js';
import { runActions } from './eclipse-panel-run.js';

const reviewsByNode = new Map();
const rootGraph = () => app.rootGraph ?? app.graph;

export class ReviewActions {
    constructor(controller, showPacket, { kind = 'preview', readEdits } = {}) {
        this.controller = controller;
        this.showPacket = showPacket;
        this.readEdits = readEdits;
        this.kind = kind;
        this.active = null;
        this.request = null;
        this.message = '';
        reviewsByNode.set(controller.node, this);
    }
    receive(packet) {
        if (this.controller.disposed) return;
        if (packet.status === 'closed') {
            if (this.active?.token === packet.token) {
                this.active = null;
                this.message = 'Review finished.';
                this.controller.form.render();
            }
            return;
        }
        if ((packet.kind ?? 'prompts') !== this.kind) return;
        if (packet.status === 'waiting' && this.active?.token === packet.token) return;
        this.active = packet.status === 'waiting' ? packet : null;
        this.message = this.active ? (this.readEdits ? 'Paused · edit the prompts, then Continue.' : 'Paused for review.')
            : packet.status === 'continued' ? 'Continued with the reviewed prompts.'
                : packet.status === 'edited' ? 'Using edited prompts.' : 'Passed through unchanged.';
        this.showPacket(packet);
    }
    async respond(action) {
        if (!this.active || this.request) return;
        const current = this.active, request = this.request = new AbortController();
        this.message = action === 'continue' ? 'Continuing…' : 'Cancelling…';
        this.controller.form.render();
        try {
            const body = { token: current.token, prompt_id: current.prompt_id, client_id: api.clientId, action };
            if (action === 'continue' && this.readEdits) body.texts = this.readEdits();
            const response = await api.fetchApi('/eclipse-nova/prompt-review/respond', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: request.signal, body: JSON.stringify(body),
            });
            if (!response.ok) throw Error((await response.json()).error || 'Could not submit this review.');
            if (this.active && this.active.token !== current.token) return;
            this.active = null;
            this.message = action === 'cancel' ? 'Run cancelled.' : this.readEdits ? 'Continued with the reviewed prompts.' : 'Run continued.';
        } catch (error) {
            if (error.name !== 'AbortError') {
                this.message = error.message;
                if (!this.readEdits) app.extensionManager.toast.add({ severity: 'error', summary: 'Review', detail: error.message });
            }
        } finally {
            if (this.request === request) this.request = null;
            if (!this.controller.disposed) this.controller.form.render();
        }
    }
    bar(paused, togglePause, { play = false } = {}) {
        const bar = element('div', 'en-panel-bar en-review-actions');
        bar.setAttribute('role', 'group'); bar.setAttribute('aria-label', 'Review');
        const action = (icon, label, title, handle) => {
            const control = button(icon + ' ', icon + ' ' + label, handle);
            control.append(element('span', 'en-review-label', label));
            control.title = title; bar.append(control); return control;
        };
        const pause = action('⏸', 'Pause', 'Enable before queueing to pause here for review.', () => {
            this.message = ''; togglePause();
        });
        pause.setAttribute('aria-pressed', String(paused)); pause.disabled = !!this.active || !!this.request;
        const ready = !!this.active && !this.request;
        action('▶', 'Continue', 'Continue this run with the reviewed values.', () => this.respond('continue')).disabled = !ready;
        action('■', 'Cancel run', 'Cancel the waiting run.', () => this.respond('cancel')).disabled = !ready;
        if (play) bar.append(runActions(this.controller, {
            canRun: () => !this.active && !this.request,
            playTooltip: 'Queue this node and its required inputs once. Continue resumes a run already paused here.',
        }));
        return bar;
    }
    dispose() {
        this.request?.abort(); this.request = null;
        if (reviewsByNode.get(this.controller.node) === this) reviewsByNode.delete(this.controller.node);
    }
}

function receive(packet) {
    let graph = rootGraph(), node;
    if (packet.workflow_id && graph?.id !== packet.workflow_id) return;
    for (const id of String(packet.node_id ?? '').split(':')) {
        node = graph?.getNodeById(id); graph = node?.subgraph;
    }
    reviewsByNode.get(node)?.receive(packet);
}

let pendingRequest, scheduled = false;
export function scheduleReviewSync() {
    if (scheduled) return;
    scheduled = true;
    queueMicrotask(() => { scheduled = false; syncPendingReviews(); });
}

export async function syncPendingReviews() {
    if (!api.clientId || !reviewsByNode.size) return;
    pendingRequest?.abort();
    const request = pendingRequest = new AbortController(), workflow = rootGraph()?.id ?? null;
    const waiting = [...reviewsByNode.values()].filter(r => r.active?.workflow_id === workflow)
        .map(r => [r, r.active]);
    try {
        const response = await api.fetchApi('/eclipse-nova/prompt-review/pending', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: request.signal,
            body: JSON.stringify({ client_id: api.clientId, workflow_id: workflow }),
        });
        if (!response.ok) throw Error('Could not refresh the waiting review.');
        const { reviews } = await response.json();
        if (request.signal.aborted || (rootGraph()?.id ?? null) !== workflow) return;
        for (const packet of reviews) receive(packet);
        for (const [review, active] of waiting) {
            if (review.active === active && !reviews.some(p => p.token === active.token)) {
                review.receive({ ...active, status: 'closed' });
            }
        }
    } catch (error) {
        if (error.name !== 'AbortError') app.extensionManager.toast.add({ severity: 'error', summary: 'Review', detail: error.message });
    } finally { if (pendingRequest === request) pendingRequest = null; }
}

app.registerExtension({
    name: 'EclipseNova.ReviewActions',
    setup() {
        api.addEventListener('eclipse-nova.prompt-review', event => receive(event.detail));
        api.addEventListener('reconnected', scheduleReviewSync);
        // A workflow can finish loading before the first WebSocket handshake.
        let clientId;
        api.addEventListener('status', () => {
            if (api.clientId && api.clientId !== clientId) {
                clientId = api.clientId;
                scheduleReviewSync();
            }
        });
    },
});
