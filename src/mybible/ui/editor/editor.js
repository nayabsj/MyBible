/* Bridge between the Toast UI editor and the Qt widget that hosts it. */
let bridge = null, editor = null, baseline = '', token = 0, loading = false;

function report() {
  if (loading || !editor) return;
  const text = editor.getMarkdown();
  bridge.changed(token, text, text === baseline);
}

// Continue writing below an inserted quote, not inside it.
function leaveQuote() {
  const view = editor.wwEditor.view;
  const { selection, schema } = view.state;
  for (let depth = selection.$from.depth; depth > 0; depth -= 1) {
    if (selection.$from.node(depth).type.name !== 'blockQuote') continue;
    const after = selection.$from.after(depth);
    let change = view.state.tr.insert(after, schema.nodes.paragraph.create());
    change = change.setSelection(selection.constructor.near(change.doc.resolve(after + 1)));
    view.dispatch(change);
    view.focus();
    return;
  }
}

// The library's own link command ignores a new link text when text is selected,
// and leaves an address that was already typed as it is. This one replaces both.
function addLink({ linkUrl, linkText }, state, dispatch) {
  const url = (linkUrl || '').trim();
  const typed = (linkText || '').trim();
  if (!url) return false;
  const { selection, schema, doc } = state;
  const { $from } = selection;
  let { from, to } = selection;
  if (selection.empty) {
    // Take over the same address written just before or around the cursor.
    const text = $from.parent.textBetween(0, $from.parent.content.size, undefined, '\ufffc');
    for (let at = text.indexOf(url); at >= 0; at = text.indexOf(url, at + 1)) {
      if (at > $from.parentOffset || $from.parentOffset > at + url.length + 1) continue;
      from = $from.start() + at;
      to = from + url.length;
      break;
    }
  }
  const link = schema.marks.link.create({ linkUrl: url });
  const oneLine = !selection.empty ? $from.sameParent(selection.$to) : true;
  const change = state.tr;
  if (from === to || (typed && oneLine && typed !== doc.textBetween(from, to))) {
    const kept = (doc.nodeAt(from) || {}).marks || [];
    change.replaceRangeWith(from, to, schema.text(typed || url, from === to ? [link] : link.addToSet(kept)));
  } else {
    change.addMark(from, to, link);
  }
  dispatch(change.scrollIntoView());
  return true;
}

// The link around the cursor, if the cursor is strictly inside one.
function linkAtCursor(state) {
  const { $from, empty } = state.selection;
  if (!empty) return null;
  let found = null, pos = $from.start();
  $from.parent.forEach((child) => {
    const mark = state.schema.marks.link.isInSet(child.marks);
    if (mark && found && found.to === pos && found.mark.eq(mark)) found.to += child.nodeSize;
    else if (mark && !(found && found.from < $from.pos && $from.pos < found.to)) {
      found = { mark, from: pos, to: pos + child.nodeSize };
    }
    pos += child.nodeSize;
  });
  return found && found.from < $from.pos && $from.pos < found.to ? found : null;
}

// The toolbar's link button edits the link the cursor is in, and asks for the text
// before the address. The library fills in only the selected text on its own.
window.addEventListener('click', (event) => {
  if (!editor || !editor.isWysiwygMode() || !event.target.closest('.toastui-editor-toolbar-icons.link')) return;
  const view = editor.wwEditor.view;
  const link = linkAtCursor(view.state);
  if (link) {
    const range = view.state.selection.constructor.create(view.state.doc, link.from, link.to);
    view.dispatch(view.state.tr.setSelection(range));
  }
  setTimeout(() => {  // after the popup has been drawn
    const url = document.getElementById('toastuiLinkUrlInput');
    const text = document.getElementById('toastuiLinkTextInput');
    if (!url || !text) return;
    url.parentElement.prepend(document.querySelector('label[for="toastuiLinkTextInput"]'), text);
    if (link) url.value = link.mark.attrs.linkUrl;
    text.focus();
  }, 50);
}, true);

// Markdown tables must have a header row, so an empty one is only hidden (see editor.html).
function emptyHeaders(context) {
  const { Plugin } = context.pmState;
  const { Decoration, DecorationSet } = context.pmView;
  const decorations = ({ doc, selection }) => {
    const found = [];
    doc.descendants((node, pos) => {
      if (node.type.name !== 'table') return true;
      const head = node.firstChild;
      let filled = head.textContent.trim() !== '';
      head.descendants((child) => { if (child.type.name === 'image') filled = true; });
      if (filled || node.childCount < 2) return false;
      const from = pos + 1;
      const editing = selection.from > from && selection.from < from + head.nodeSize;
      found.push(Decoration.node(from, from + head.nodeSize,
                                 { class: editing ? 'empty-head has-cursor' : 'empty-head' }));
      return false;
    });
    return DecorationSet.create(doc, found);
  };
  return { wysiwygPlugins: [() => new Plugin({ props: { decorations } })] };
}

window.mybible = {
  // A new instance per document, so undo can never bring back another QT's text.
  load(markdown, newToken, dark) {
    loading = true;
    token = newToken;
    try {
      if (editor) editor.destroy();
      editor = null;
      document.getElementById('host').innerHTML = '';
      this.create(markdown, dark);
      baseline = editor.getMarkdown();
      editor.on('change', report);
    } catch (error) {
      editor = null;
      console.error(error);
      bridge.unsupported(token);
    }
    loading = false;
  },
  create(markdown, dark) {
    this.theme(dark);
    editor = new toastui.Editor({
      el: document.getElementById('host'),
      height: '100%',
      language: 'ko-KR',
      initialEditType: 'wysiwyg',
      initialValue: markdown,
      theme: dark ? 'dark' : 'light',
      usageStatistics: false,  // no network reporting from a local-first app
      autofocus: false,
      toolbarItems: [['heading', 'bold', 'italic', 'strike'], ['hr', 'quote'],
                     ['ul', 'ol', 'task'], ['table', 'link'], ['code', 'codeblock']],
      plugins: [emptyHeaders],
      // Pasted pictures would be embedded in the Markdown file as huge base64 text.
      hooks: { addImageBlobHook: () => false },
    });
    editor.addCommand('wysiwyg', 'addLink', addLink);
  },
  theme(dark) {
    document.body.classList.toggle('dark', dark);
    const root = document.querySelector('.toastui-editor-defaultUI');
    if (root) root.classList.toggle('toastui-editor-dark', dark);
  },
  // WYSIWYG mode cannot take Markdown directly, so insert through source mode.
  insert(markdown) {
    if (!editor) return;
    const wysiwyg = editor.isWysiwygMode();
    if (wysiwyg) editor.changeMode('markdown', true);
    editor.insertText('\n\n' + markdown.trim() + '\n\n');
    if (wysiwyg) {
      editor.changeMode('wysiwyg', true);
      leaveQuote();
    }
    report();
  },
};

// A Markdown table cannot hold another one, and the editor breaks both if asked to: paste the text.
window.addEventListener('paste', (event) => {
  if (!editor || !editor.isWysiwygMode()) return;
  const view = editor.wwEditor.view;
  const { selection } = view.state;
  let inTable = false;
  for (let depth = selection.$from.depth; depth > 0; depth -= 1) {
    if (selection.$from.node(depth).type.name === 'table') inTable = true;
  }
  const html = event.clipboardData.getData('text/html');
  if (!inTable || !/<table/i.test(html)) return;
  event.preventDefault();
  event.stopPropagation();
  const cells = new DOMParser().parseFromString(html, 'text/html').querySelectorAll('th, td');
  const text = [...cells].map((cell) => cell.textContent.trim()).filter(Boolean).join(' ');
  if (!text) return;
  // With several cells selected, write into the first one instead of replacing the cells.
  const range = selection.isCellSelection ? selection.constructor.near(selection.$from) : selection;
  view.dispatch(view.state.tr.setSelection(range).insertText(text));
}, true);

// Ctrl+S saves; the editor would otherwise treat it as strikethrough.
window.addEventListener('keydown', (event) => {
  if (event.ctrlKey && !event.shiftKey && !event.altKey && event.code === 'KeyS') {
    event.preventDefault();
    event.stopPropagation();
    report();
    bridge.save();
  }
}, true);

new QWebChannel(qt.webChannelTransport, (channel) => {
  bridge = channel.objects.bridge;
  bridge.ready();
});
