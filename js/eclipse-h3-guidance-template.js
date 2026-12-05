/** Edit the shared H3 video-to-video template as plain language. */
import { api } from './comfy/index.js';
import { button, element, ensurePanelStyle } from './eclipse-panel-controls.js';

const route = '/eclipse-nova/video/source-guidance/template';
const sections = {
    subject_definitions: ['Subject definitions', { picture: 'Target picture', video: 'Reference footage or prepared video',
        outlines: 'Built-in motion outlines', audio: 'Conditioning audio' }],
    summary: ['Summary', { picture: 'With a target picture', video: 'Video without a target picture',
        audio: 'ControlNet and audio without a target picture' }],
    retention_analysis: ['Reference retention', { subject: 'Subject identity', background: 'Picture background',
        video: 'Motion and shot structure', audio: 'Audio timing' }],
    detailed_description: ['Shot instructions', { picture_video: 'Target picture and video', picture_control: 'Target picture and ControlNet',
        video: 'Video without a target picture', control: 'ControlNet without a target picture', audio: 'Conditioning audio' }],
    control_guidance: ['ControlNet without audio guidance', { picture: 'Target picture instructions' }],
};

function labeledField(label, input) {
    const field = element('label', 'en-panel-field');
    input.setAttribute('aria-label', label);
    field.append(element('span', '', label), input);
    return field;
}

function hasPreparedVideo(node) {
    const slot = node.findInputSlot?.('prepared_video');
    const link = slot >= 0 && node.getInputLink(slot);
    if (!link) return false;
    const source = node.graph.getNodeById(link.origin_id);
    if (!source || source.mode === 2) return false;
    // Both timeline workflows keep this optional Get First wired when the preprocessor is muted.
    if (source.type === 'GetFirstNode [Eclipse Nova]') {
        return Boolean(source.resolveVirtualOutput(link.origin_slot) || source.getInputLink(link.origin_slot));
    }
    return true;
}

function createPromptPreview(node, getDraft) {
    const pane = element('div', 'en-h3-template-pane');
    const options = element('details', 'en-h3-preview-inputs');
    const summary = element('summary');
    const guide = element('select');
    guide.add(new Option('Built-in motion outlines', 'outlines'));
    guide.add(new Option('Reference footage or prepared video', 'video'));
    guide.add(new Option('ControlNet', 'control'));
    const widget = name => node.widgets?.find(item => item.name === name)?.value;
    const mode = widget('guide') ?? 'Automatic';
    if (mode === 'Automatic' || mode === 'Motion outlines') guide.value = hasPreparedVideo(node) ? 'video' : 'outlines';
    else guide.value = mode === 'Reference footage' ? 'video' : 'control';
    const references = element('div', 'en-h3-preview-references');
    function checkbox(label, checked) {
        const field = element('label'), input = element('input');
        input.type = 'checkbox';
        input.checked = checked;
        field.append(input, document.createTextNode(label));
        references.append(field);
        return input;
    }
    const picture = checkbox('Target picture', true);
    const audio = checkbox('Conditioning audio', widget('audio_mode') === 'Guide with conditioning track');
    const shots = element('textarea');
    shots.rows = 3;
    shots.maxLength = 8192;
    shots.placeholder = 'Paste shot directions and timings from the planner.';
    options.append(summary, labeledField('Preview guide', guide), references, labeledField('Planned shot text (optional)', shots));
    const output = element('textarea', 'en-h3-prompt-preview');
    output.readOnly = true;
    output.setAttribute('aria-label', 'Full prompt preview');
    pane.append(element('strong', '', 'Full prompt preview'), options, output);
    let timer, pending;
    function cancel() {
        clearTimeout(timer);
        pending?.abort();
    }
    function update() {
        cancel();
        const parts = [guide.selectedOptions[0].text];
        if (picture.checked) parts.push('picture');
        if (audio.checked) parts.push('audio');
        summary.textContent = ['Preview inputs', ...parts].join(' · ');
        if (!getDraft()) return;
        output.setAttribute('aria-busy', 'true');
        const request = new AbortController();
        pending = request;
        timer = setTimeout(async () => {
            try {
                const response = await api.fetchApi(`${route}/preview`, { method: 'POST', signal: request.signal,
                    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ template: getDraft(),
                        guide: guide.value, pictured: picture.checked, audio: audio.checked, shot_text: shots.value }) });
                const result = await response.json();
                if (!response.ok) throw Error(result.error || 'Could not preview the prompt.');
                if (request.signal.aborted) return;
                output.value = result.prompt;
                output.placeholder = 'The assembled prompt is empty for these inputs.';
            } catch (error) {
                if (request.signal.aborted) return;
                output.value = '';
                output.placeholder = error.message;
            } finally {
                if (!request.signal.aborted) output.setAttribute('aria-busy', 'false');
            }
        }, 150);
    }
    options.oninput = update;
    update();
    return { pane, update, cancel };
}

export function openH3TemplateEditor(node = {}) {
    ensurePanelStyle();
    const dialog = element('dialog', 'en-panel en-prompt-dialog en-h3-template-dialog');
    const title = 'H3 video-to-video prompt template';
    dialog.setAttribute('aria-label', title);
    const content = element('div', 'en-panel-content');
    const note = element('div', 'en-panel-note', 'Save applies these instructions to new H3 video-to-video runs. The preview uses the selected inputs and any shot text you enter.');
    const selector = element('select');
    for (const [key, [label]] of Object.entries(sections)) selector.add(new Option(label, key));
    selector.value = 'summary';
    const fields = element('div', 'en-h3-template-fields');
    const editor = element('div', 'en-h3-template-pane');
    editor.append(labeledField('Prompt section', selector), fields);
    const status = element('div', 'en-panel-note');
    status.setAttribute('role', 'status');
    const actions = element('div', 'en-prompt-actions');
    const events = new AbortController();
    let draft, defaults, revision, busy = false;
    const preview = createPromptPreview(node, () => draft);
    const columns = element('div', 'en-h3-template-columns');
    columns.append(editor, preview.pane);

    function renderFields() {
        fields.replaceChildren();
        const key = selector.value;
        for (const [name, label] of Object.entries(sections[key][1])) {
            const input = element('textarea');
            input.rows = 3;
            input.value = draft[key][name];
            input.oninput = () => {
                draft[key][name] = input.value;
                status.textContent = 'Unsaved changes';
                preview.update();
            };
            fields.append(labeledField(label, input));
        }
    }

    async function request(saveDraft) {
        if (busy) return;
        busy = true;
        fields.inert = true;
        for (const control of [reload, reset, selector, save]) control.disabled = true;
        status.textContent = saveDraft ? 'Saving…' : 'Loading…';
        try {
            const options = saveDraft ? { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ template: draft, revision }) } : {};
            const response = await api.fetchApi(route, { ...options, cache: 'no-store', signal: events.signal });
            const file = await response.json();
            if (!response.ok) throw Error(file.error || 'Could not access the H3 prompt template.');
            if (!dialog.open) return;
            if (saveDraft) {
                dialog.close();
            } else {
                draft = file.template; defaults = file.defaults; revision = file.revision;
                renderFields();
                preview.update();
                status.textContent = '';
            }
        } catch (error) {
            if (dialog.open) status.textContent = error.message;
        } finally {
            busy = false;
            fields.inert = false;
            reload.disabled = false;
            for (const control of [reset, selector, save]) control.disabled = !draft;
        }
    }

    const reload = button('Reload', 'Reload saved template', () => request(false));
    const reset = button('Restore default', 'Restore default in this draft', () => {
        draft = structuredClone(defaults);
        renderFields();
        preview.update();
        status.textContent = 'Default restored in the editor. Save to apply.';
    });
    const save = button('Save', 'Save template', () => request(true));
    selector.onchange = renderFields;
    actions.append(reload, reset, button('Cancel', 'Cancel editing', () => dialog.close()), save);
    content.append(element('strong', '', title), note, columns, status, actions);
    dialog.append(content);
    dialog.onclose = () => { events.abort(); preview.cancel(); dialog.remove(); };
    dialog.onpointerdown = event => event.stopPropagation();
    dialog.onkeydown = event => {
        event.stopPropagation();
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
            event.preventDefault();
            save.click();
        }
    };
    document.body.append(dialog);
    dialog.showModal();
    void request(false);
    return dialog;
}
