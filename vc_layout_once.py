"""Work on already published posts in the vc.ru editor."""
import json
import os
import re

from playwright.sync_api import expect, sync_playwright

from vc_editor import BASE, confirm_blog, launch

PARAGRAPH = '''() => {
    const seen = new Set();
    const paragraphs = [];
    function visit(node) {
        if (!node || typeof node !== 'object' || seen.has(node)) return;
        seen.add(node);
        const instance = node.component;
        if (instance?.type?.__name === 'Paragraph' && node.el?.closest?.('.editor')) paragraphs.push(instance);
        visit(instance?.subTree);
        visit(node.suspense?.activeBranch);
        if (Array.isArray(node.children)) node.children.forEach(visit);
    }
    for (const root of document.querySelectorAll('[data-v-app], #app')) visit(root._vnode);
    if (paragraphs.length !== 1) throw new Error(`Expected one active editor, found ${paragraphs.length}`);
    return paragraphs[0];
}'''


def open_editor(context, post_id):
    tab = context.new_page()
    tab.set_default_timeout(12000)
    tab.goto(f'{BASE}/?modal=editor&action=edit&id={post_id}', wait_until='domcontentloaded', timeout=20000)
    expect(tab.locator('.editor .ce-redactor:visible')).to_be_visible(timeout=18000)
    confirm_blog(tab)
    save = tab.locator('.editor-control-bar').get_by_role('button', name='Сохранить', exact=True)
    expect(save).to_be_enabled(timeout=10000)
    return tab, save


def main():
    mode = os.environ['LAYOUT_MODE']
    ids = os.environ['LAYOUT_IDS'].split(',')
    if not ids or any(not re.fullmatch(r'[0-9]{6,9}', value) for value in ids):
        raise SystemExit('Expected comma-separated numeric post IDs.')
    with sync_playwright() as p:
        browser = launch(p.chromium)
        context = browser.new_context(storage_state=json.loads(os.environ['VC_STORAGE_STATE']), locale='ru-RU')
        for post_id in ids:
            tab, save = open_editor(context, post_id)
            data = tab.evaluate(f'''() => {{
                const editor = ({PARAGRAPH})();
                return {{blocks: editor.props.blocks.map(b => [b.type, Object.keys(b), Object.keys(b.data)]),
                         fill: typeof editor.exposed?.fill, onUpdate: typeof editor.vnode.props?.['onUpdate:blocks']}};
            }}''')
            print(post_id, mode, data, flush=True)
            tab.close()


if __name__ == '__main__':
    main()
