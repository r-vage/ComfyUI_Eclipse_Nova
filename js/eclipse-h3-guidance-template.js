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

export function openH3TemplateEditor() {
    ensurePanelStyle();
    const dialog = element('dialog', 'en-panel en-prompt-dialog en-h3-template-dialog');
    const title = 'H3 video-to-video prompt template';
    dialog.setAttribute('aria-label', title);
    const content = element('div', 'en-panel-content');
    const note = element('div', 'en-panel-note', 'Saving applies these instructions to new H3 video-to-video runs. The planner supplies the shot text and timings.');
    const selector = element('select');
    for (const [key, [label]] of Object.entries(sections)) selector.add(new Option(label, key));
    selector.value = 'summary';
    const section = element('label', 'en-panel-field');
    section.append(element('span', '', 'Prompt section'), selector);
    const fields = element('div', 'en-h3-template-fields');
    const status = element('div', 'en-panel-note');
    status.setAttribute('role', 'status');
    const actions = element('div', 'en-prompt-actions');
    const events = new AbortController();
    let draft, defaults, revision, busy = false;

    function renderFields() {
        fields.replaceChildren();
        const key = selector.value;
        for (const [name, label] of Object.entries(sections[key][1])) {
            const field = element('label', 'en-panel-field');
            const input = element('textarea');
            input.rows = 3;
            input.value = draft[key][name];
            input.oninput = () => {
                draft[key][name] = input.value;
                status.textContent = 'Unsaved changes';
            };
            field.append(element('span', '', label), input);
            fields.append(field);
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
        status.textContent = 'Default restored in the editor. Save to apply.';
    });
    const save = button('Save', 'Save template', () => request(true));
    selector.onchange = renderFields;
    actions.append(reload, reset, button('Cancel', 'Cancel editing', () => dialog.close()), save);
    content.append(element('strong', '', title), note, section, fields, status, actions);
    dialog.append(content);
    dialog.onclose = () => { events.abort(); dialog.remove(); };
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
