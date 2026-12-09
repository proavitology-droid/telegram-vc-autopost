"""Format already published posts in the verified vc.ru blog."""
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
from playwright.sync_api import expect, sync_playwright

from vc_editor import BASE, confirm_blog, is_signed_in, launch
from telegram_feed import download
from vc_layout_format import format_post

POSTS = json.loads(Path(__file__).with_name('vc_layout_posts.json').read_text())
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


def find_public_item(node, post_id):
    if isinstance(node, dict):
        if str(node.get('id')) == post_id and isinstance(node.get('blocks'), list):
            return node
        children = node.values()
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        item = find_public_item(child, post_id)
        if item is not None:
            return item
    return None


def public_item(post_id, refresh=False):
    suffix = f'?layout_check={time.time_ns()}' if refresh else ''
    _, data = download(POSTS[post_id] + suffix, 8_000_000, timeout=14)
    soup = BeautifulSoup(data, 'html.parser')
    script = next((str(tag.string) for tag in soup.find_all('script')
                   if tag.string and str(tag.string).startswith('window.__INITIAL_STATE__ = ')), '')
    encoded = script.partition('=')[2].strip().removesuffix(';')
    if not encoded:
        raise RuntimeError('Public vc.ru post data not found.')
    item = find_public_item(json.loads(encoded), post_id)
    if item is None or item.get('author', {}).get('id') != 795193:
        raise RuntimeError('Could not verify the published post belongs to the intended blog.')
    return item


def links(blocks):
    urls = set()
    for block in blocks:
        if block['type'] not in {'text', 'header', 'quote', 'list'}:
            continue
        data = block['data']
        markup = ' '.join(str(v) for v in (data.get('text', ''), *data.get('items', [])))
        for anchor in BeautifulSoup(markup, 'html.parser').select('a[href]'):
            url = anchor['href']
            address = urlsplit(url)
            if address.hostname == 'api.vc.ru':
                url = parse_qs(address.query).get('to', [url])[0]
            urls.add(url)
    return urls


def original_assets(blocks):
    return [item for item in blocks if item['type'] not in {'text', 'header', 'quote', 'list'} or item.get('hidden')]


def open_editor(tab, post_id):
    tab.set_default_timeout(12000)
    tab.goto(f'{BASE}/?modal=editor&action=edit&id={post_id}', wait_until='domcontentloaded', timeout=20000)
    expect(tab.locator('.editor .ce-redactor:visible')).to_be_visible(timeout=18000)
    confirm_blog(tab)
    save = tab.locator('.editor-control-bar').get_by_role('button', name='Сохранить', exact=True)
    expect(save).to_be_enabled(timeout=10000)
    return save


def verify_public(post_id, title, revised):
    # The author heading is separate from public content blocks.
    expected_types = [b['type'] for b in revised[1:] if not b.get('hidden')]
    for attempt in range(4):
        item = public_item(post_id, refresh=True)
        actual = item['blocks']
        if (item['title'] == title and [b['type'] for b in actual] == expected_types
                and links(revised) <= links(actual)):
            return
        if attempt < 3:
            time.sleep(1.5)
    raise RuntimeError(f'Public verification did not match: {len(expected_types)} expected blocks, {len(actual)} visible.')


def transform(tab, post_id, mode):
    public = public_item(post_id)
    save = open_editor(tab, post_id)
    original = tab.evaluate(f'() => JSON.parse(JSON.stringify(({PARAGRAPH})().props.blocks))')
    revised, title = format_post(post_id, public['title'], original)
    if original_assets(original) != original_assets(revised) or links(original) - links(revised):
        raise RuntimeError('Formatting would change media, hidden blocks or existing links.')
    if original == revised:
        return 'UNCHANGED'
    print(f'PLAN {post_id}: {len(original)} → {len(revised)} blocks, {title}', flush=True)
    if mode != 'apply':
        return 'READY'
    tab.evaluate(f'''blocks => {{
        const editor = ({PARAGRAPH})();
        editor.exposed.fill(blocks);
        editor.emit('update:blocks', blocks);
    }}''', revised)
    redactor = tab.locator('.editor .ce-redactor:visible')
    expect(redactor.locator(':scope > .ce-block')).to_have_count(len(revised), timeout=12000)
    if title:
        expect(redactor.locator('.editor-header-tool [contenteditable="true"]').first).to_have_text(title)
    with tab.expect_response(lambda response: urlsplit(response.url).hostname in {'vc.ru','api.vc.ru'}
                             and urlsplit(response.url).path.endswith('/editor')
                             and response.request.method in {'POST','PUT','PATCH'}, timeout=18000) as event:
        save.click()
    response = event.value
    if not response.ok:
        raise RuntimeError(f'Editor save returned HTTP {response.status}.')
    verify_public(post_id, title, revised)
    return 'UPDATED'


def main():
    mode = os.environ['LAYOUT_MODE']
    ids = os.environ['LAYOUT_IDS'].split(',')
    if not ids or any(value not in POSTS for value in ids):
        raise SystemExit('Only audited posts in the target blog are allowed.')
    failures = []
    with sync_playwright() as p:
        browser = launch(p.chromium)
        context = browser.new_context(storage_state=json.loads(os.environ['VC_STORAGE_STATE']), locale='ru-RU')
        if mode == 'status':
            tab = context.new_page()
            print(f'Account settings permit access: {is_signed_in(tab)}', flush=True)
            status_notices = re.compile(r'заблокир|ограничен|поддержк|аккаунт|заморож|нет доступа|доступ запрещ[её]н|не найден', re.I)
            for route in ('/id795193', f'/?modal=editor&action=edit&id={ids[0]}'):
                response = tab.goto(BASE + route, wait_until='domcontentloaded', timeout=18000)
                tab.wait_for_timeout(1800)
                notices = [line.strip() for line in tab.locator('body').inner_text().splitlines()
                           if 5 < len(line.strip()) < 150 and status_notices.search(line)]
                print(f'Account page HTTP {response.status}: {notices[-12:]}', flush=True)
                print(f'Visible post editor: {tab.locator(".editor .ce-redactor:visible").count() == 1}', flush=True)
            return
        for post_id in ids:
            tab = context.new_page()
            try:
                print(f'{transform(tab, post_id, mode)} {post_id}', flush=True)
            except Exception as error:
                failures.append(post_id)
                print(f'FAILED {post_id}: {str(error).splitlines()[0]}', flush=True)
            finally:
                tab.close()
    if failures:
        raise SystemExit(f'Incomplete posts: {", ".join(failures)}')


if __name__ == '__main__':
    main()
