/** Share the selected design and its title colors with linked Nova packs. */
export function createThemeLink({ app, api, notice }) {
    const settingId = 'EclipseNova.NodeDesign.LinkNovaThemes';
    const companions = [
        { id: 'EclipseAdvanced.NodeDesign', name: 'Eclipse Advanced', suffix: ' [Eclipse Advanced]' },
        { id: 'SML2.NodeDesign', name: 'Smart Model Loader Nova', suffix: ' [SML2]' },
        { id: 'SmartLLMNova.NodeDesign', name: 'SmartLLM Nova', suffix: ' [SmartLLM Nova]' },
    ];
    const settings = app.ui.settings;
    let enabled = false, started = false, theme = null, revision = 0, saving = 0;
    let pending = Promise.resolve(), button = null;
    let recolorManual = false;
    let titlePalette = null, publishedTitles = null;
    const installed = () => companions.filter(({ id }) => settings.settingsLookup?.[id]);
    const isCompanionNode = node => [node.comfyClass, node.type, node.constructor?.type].some(type =>
        typeof type === 'string' && companions.some(({ suffix }) => type.endsWith(suffix)));

    function paint() {
        if (!button) return;
        button.textContent = enabled ? 'Unlink themes' : 'Link themes';
        button.setAttribute('aria-pressed', String(enabled));
        button.disabled = !started || saving > 0 || (!enabled && !installed().length);
        button.title = !installed().length
            ? 'Install Eclipse Advanced, Smart Model Loader Nova or SmartLLM Nova to link themes.'
            : 'Use the Eclipse Nova theme and manual recoloring preference in linked packs.';
    }

    async function sync(request, reset = false) {
        if (!started || request !== revision) return;
        const titles = enabled ? titlePalette : null;
        if (publishedTitles !== titles) {
            publishedTitles = titles;
            globalThis.dispatchEvent?.(new CustomEvent('eclipse-nova:linked-title-colors', { detail: titles }));
        }
        if (!enabled || !theme) return;
        const selected = theme, manual = recolorManual, errors = [];
        for (const { id, name } of installed()) {
            if (!enabled || request !== revision) break;
            const choices = settings.settingsLookup[id].options;
            const available = Array.isArray(choices) && choices.some(option =>
                (typeof option === 'string' ? option : option.value) === selected
                && !(typeof option === 'object' && option.text?.startsWith('Unavailable:')));
            if (!available) {
                errors.push(`${name} does not have theme “${selected}”. Add it to that pack’s themes folder and reload its themes.`);
                continue;
            }
            // An unchanged selection still needs an explicit reset. Passive synchronization
            // on startup or catalog reload must preserve the workflow's manual colors.
            const changing = settings.getSettingValue(id) !== selected;
            const signal = (start, apply = false) => globalThis.dispatchEvent?.(new CustomEvent(
                'eclipse-nova:linked-theme-sync', { detail: { settingId: id, theme: selected, start, reset: apply } }
            ));
            let applied = false;
            if (changing) signal(true);
            try {
                const manualId = `${id}.ManualColors`;
                // Each installed pack owns its settings. Older versions only expose the selector.
                for (const [key, value] of [[id, selected], [manualId, manual]]) {
                    if (request !== revision) break;
                    if (!settings.settingsLookup[key] || settings.getSettingValue(key) === value) continue;
                    await settings.setSettingValueAsync(key, value);
                    if (settings.getSettingValue(key) !== value) throw Error('The appearance change did not save.');
                }
                applied = reset && request === revision && settings.getSettingValue(id) === selected;
            } catch (error) {
                errors.push(`${name} could not select “${selected}”: ${error.message}`);
            } finally {
                if (changing || applied) signal(false, applied);
            }
        }
        if (errors.length && request === revision) notice(errors.join('\n'));
    }

    function setTheme(value, manual = recolorManual, nodeColors, reset = false) {
        if (nodeColors) titlePalette = { id: value, title: nodeColors.title, category_titles: nodeColors.category_titles };
        else if (value !== theme) titlePalette = null;
        theme = value;
        recolorManual = manual;
        const request = ++revision;
        pending = pending.then(() => sync(request, reset)).catch(error => notice(`Could not link Nova themes: ${error.message}`));
        return pending;
    }

    function setEnabled(value) {
        if (typeof value !== 'boolean') return Promise.resolve();
        const request = ++revision;
        saving++; paint();
        pending = pending.then(async () => {
            try {
                if (value && !installed().length) {
                    notice('No installed companion theme control is available.');
                    return;
                }
                if (value !== enabled) {
                    const response = await api.fetchApi('/eclipse-nova/config/update', {
                        method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ link_nova_themes: value }),
                    });
                    const result = await response.json();
                    if (!response.ok || !result.success) throw Error(result.error || 'Could not save the theme link.');
                    enabled = value;
                }
                await sync(request);
            } catch (error) {
                notice(`Could not change the Nova theme link: ${error.message}`);
            } finally { saving--; paint(); }
        });
        return pending;
    }

    function initialize(config = {}) {
        enabled = config.link_nova_themes === true;
        settings.addSetting({
            id: settingId, category: ['Eclipse Nova', 'Appearance', 'LinkNovaThemes'],
            name: 'Link Nova themes', defaultValue: '', sortOrder: 499.5,
            tooltip: 'Share the theme and manual recoloring setting with Eclipse Advanced, Smart Model Loader Nova and SmartLLM Nova. Each linked pack needs its own copy of a custom theme.',
            type() {
                button = document.createElement('button');
                button.className = 'comfy-menu-btn'; button.type = 'button';
                button.onclick = () => setEnabled(!enabled);
                paint();
                return button;
            },
        });
    }

    function start() {
        // ComfyUI runs setup after every pack's asynchronous init has finished.
        started = true; paint();
        return setTheme(theme);
    }

    return { initialize, start, setTheme, setEnabled, isCompanionNode };
}
