/* The tool owns the file format. Never rebuild a notebook from the displayed view. */
window.notebookFile = (() => {
  'use strict';
  const chunkBytes = 72 * 1024, maxBytes = 128 * 1024 * 1024;
  const validSize = n => Number.isSafeInteger(n) && n > 0 && n <= maxBytes;
  const $ = id => document.getElementById(id);

  function mount(api) {
    const panel = $('notebook-file-panel'), file = $('notebook-file'), paste = $('notebook-paste');
    const link = $('save-notebook-file'), copy = $('notebook-copy-text'), status = $('notebook-file-status');
    let mode = null, prepared = null, objectURL = null;

    function clearOutput() {
      if (objectURL) URL.revokeObjectURL(objectURL);
      objectURL = prepared = null; link.removeAttribute('href'); link.hidden = true;
      copy.value = ''; $('notebook-copy').hidden = $('notebook-file-ready').hidden = true;
    }
    function reset() {
      clearOutput(); mode = null; file.value = paste.value = status.textContent = '';
      panel.hidden = $('notebook-import').hidden = $('notebook-export').hidden = true;
      for (const id of ['open-notebook','download-notebook']) $(id).setAttribute('aria-expanded','false');
    }
    function controls() {
      const view = api.getView(), preview = api.getPreview(), unavailable = !api.available();
      if (prepared && (prepared.view !== view || prepared.preview !== preview || api.isBlocked())) {
        clearOutput(); status.textContent = 'The notebook or model preview changed. Review the choices and prepare the file again.';
      }
      panel.inert = api.isBusy();
      $('open-notebook').disabled = unavailable;
      $('download-notebook').hidden = !view; $('download-notebook').disabled = unavailable || !view;
      $('prepare-notebook').disabled = unavailable || !view || api.isBlocked();
      $('save-notebook-model').disabled = unavailable || !preview || api.isBlocked();
      $('notebook-model-choice').hidden = !preview;
      $('prepare-notebook').textContent = preview ? 'Prepare file without saving this preview' : 'Prepare private file';
      if (preview) $('notebook-model-help').textContent =
        `The ${preview.example ? 'synthetic example' : 'supplied model'} is a preview. ` +
        (view?.carried_model ? 'Saving it replaces the current saved model. ' : 'It is not saved in this notebook yet. ') +
        'Save the preview to include it, or leave the saved notebook unchanged and prepare the file without it. Existing checkpoints are kept either way.';
      $('open-notebook-file').disabled = unavailable || !file.files.length;
      $('open-notebook-paste').disabled = unavailable || !paste.value.length;
      if (mode === 'export' && view) $('notebook-export-basis').textContent = api.isBlocked() ?
        'Read the latest notebook revision before preparing a backup. Your drafts stay here.' :
        `Make a portable copy of saved revision ${view.revision}.`;
    }
    function show(next) {
      if (!api.available() || (next === 'export' && !api.getView())) return;
      if (mode !== next) { reset(); mode = next; }
      panel.hidden = $(`notebook-${mode}`).hidden = false;
      $(mode === 'export' ? 'download-notebook' : 'open-notebook').setAttribute('aria-expanded','true');
      api.clearError(); controls(); $(`notebook-${mode}-title`).focus();
    }
    $('open-notebook').onclick = () => show('import');
    $('download-notebook').onclick = () => show('export');
    $('close-notebook-file').onclick = () => {
      const origin = mode === 'export' ? 'download-notebook' : 'open-notebook';
      reset(); $(origin).focus();
    };
    file.onchange = paste.oninput = () => { api.clearError(); controls(); };
    $('save-notebook-model').onclick = () => api.run(async () => {
      clearOutput(); status.textContent = '';
      await api.savePreview();
      controls(); status.textContent = `Model saved in revision ${api.getView().revision}. Prepare the file to include it.`;
      api.focusAfter($('prepare-notebook'));
    },true);

    async function prepare() {
      const view = api.getView();
      clearOutput(); api.clearError(); status.textContent = '';
      const parts = [];
      let offset = 0, total;
      do {
        const out = await api.call('export_notebook_chunk',{
          domain_id:view.domain_id, expected_revision:view.revision, offset
        });
        if (api.getView() !== view || mode !== 'export') return;
        if (!validSize(out.total_bytes) || (offset && total !== out.total_bytes) ||
            typeof out.chunk !== 'string' || out.chunk.length > 4 * Math.ceil(chunkBytes / 3)) {
          throw new Error('Invalid notebook download length. No file was prepared.');
        }
        total = out.total_bytes;
        let raw;
        try { raw = atob(out.chunk); } catch { throw new Error('Invalid notebook download encoding. No file was prepared.'); }
        if (!raw.length || raw.length > chunkBytes || btoa(raw) !== out.chunk ||
            out.next_offset !== offset + raw.length || out.next_offset > total) {
          throw new Error('Incomplete notebook download. No file was prepared.');
        }
        parts.push(Uint8Array.from(raw, c => c.charCodeAt(0))); offset = out.next_offset;
        status.textContent = `Preparing file: ${Math.floor(100 * offset / total)}%.`;
      } while (offset < total);
      const blob = new Blob(parts, {type:'application/json'});
      prepared = {blob,view,preview:api.getPreview()};
      // Some hosts do not allow blob downloads. The manual copy path needs no link or clipboard grant.
      try { objectURL = URL.createObjectURL(blob); link.href = objectURL; link.hidden = false; } catch { link.hidden = true; }
      $('notebook-file-ready').hidden = false;
      status.textContent = `Private file prepared (${total.toLocaleString()} bytes). ` +
        (objectURL ? 'Choose Save or copy the JSON below.' : 'File links are unavailable here. Copy the JSON below.');
      api.focusAfter(objectURL ? link : $('show-notebook-text'));
    }
    $('prepare-notebook').onclick = () => api.run(prepare,true);
    $('show-notebook-text').onclick = async () => {
      const src = prepared;
      if (!src || src.view !== api.getView()) return;
      await api.run(async () => {
        const text = new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await src.blob.arrayBuffer());
        if (src !== prepared) return;
        copy.value = text;
        $('notebook-copy').hidden = false;
        api.focusAfter(copy);
      });
      if (src === prepared && !$('notebook-copy').hidden) { copy.focus(); copy.select(); }
    };

    async function open(useFile) {
      const original = api.getView();
      api.clearError();
      // File bytes bypass the textarea; in particular CRLF, Unicode and JSON number spelling survive.
      if (!useFile && (paste.value.length > maxBytes || !paste.value.isWellFormed())) {
        throw new Error('Paste valid Unicode notebook JSON of at most 128 MiB, or choose the original file.');
      }
      const source = useFile ? file.files[0] : new Blob([paste.value]);
      if (!source || !validSize(source.size)) throw new Error('Choose a nonempty notebook file or paste JSON of at most 128 MiB.');
      status.textContent = 'Opening a new notebook...';
      let transfer, finishing = false;
      try {
        const begin = await api.call('open_notebook_begin',{total_bytes:source.size});
        if (typeof begin.transfer_id !== 'string' || !begin.transfer_id.length || begin.transfer_id.length > 256) {
          throw new Error('The host did not return a usable notebook transfer ID.');
        }
        transfer = begin.transfer_id;
        for (let offset = 0; offset < source.size;) {
          const bytes = new Uint8Array(await source.slice(offset,offset + chunkBytes).arrayBuffer());
          const raw = Array.from(bytes, b => String.fromCharCode(b)).join('');
          const out = await api.call('open_notebook_chunk',{transfer_id:transfer,offset,chunk:btoa(raw)});
          if (out.next_offset !== offset + bytes.length) throw new Error('Notebook upload interrupted. No notebook was opened.');
          offset = out.next_offset;
          status.textContent = `Sending file: ${Math.floor(100 * offset / source.size)}%.`;
        }
        finishing = true;
        const view = api.validate(await api.call('open_notebook_finish',{transfer_id:transfer}));
        if (!/^[0-9a-f]{32}$/.test(view.domain_id) || view.domain_id === original?.domain_id ||
            !['checkpoints','evidence_notes','evidence_catalog','proposals','gaps'].every(k => Array.isArray(view[k]))) {
          throw new Error('The host did not return an independent notebook.');
        }
        api.apply(view);
      } catch (err) {
        status.textContent = '';
        // Finish consumes the upload, even when the codec rejects it. A lost reply is not a reason to replay it.
        if (transfer && !finishing) {
          try { await api.call('open_notebook_cancel',{transfer_id:transfer}); } catch { /* The host expires abandoned uploads. */ }
        }
        if (finishing && !err.toolReported) throw new Error('The new notebook could not be verified. Check private tool activity for its new ID before opening this file again.');
        throw err;
      }
    }
    $('open-notebook-file').onclick = () => api.run(() => open(true));
    $('open-notebook-paste').onclick = () => api.run(() => open(false));
    return {controls,reset};
  }
  return {mount};
})();