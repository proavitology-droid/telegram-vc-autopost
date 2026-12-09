"""Use the normal vc.ru editor and verify the destination before publishing."""

import base64
import html
import json
import os
import re
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup
from playwright.sync_api import TimeoutError as BrowserTimeout, expect, sync_playwright

from telegram_feed import POST_ROOT, download

BASE = 'https://vc.ru'
EDITOR = f'{BASE}/editor'
BLOG = f'{BASE}/id795193'
BLOG_PATHS = {'/id795193', '/otchayny_avitolog'}
BLOG_NAME = 'ОтЧАЙный Авитолог'
ARTICLE_PATH = re.compile(r'^/[^/]+/\d+(?:-[^/]+)?/?$')
DRAFT_PATH = re.compile(r'^/editor/\d+/?$')
TITLE_FIELDS = (
    '[contenteditable="true"][data-placeholder*="Заголовок"],'
    '[contenteditable="true"][data-placeholder*="заголовок"],'
    '[contenteditable="true"][aria-label*="Заголовок"],'
    'textarea[placeholder*="Заголовок"], input[placeholder*="Заголовок"]'
)
EDITABLE_FIELDS = '[contenteditable]:not([contenteditable="false"]):visible'


def launch(browser_type, *, headed=False):
    executable_path = os.environ.get('VC_CHROME_PATH')
    options = {'executable_path': executable_path} if executable_path else {'channel': 'chrome'}
    return browser_type.launch(headless=not headed, **options)


def is_signed_in(tab):
    response = tab.goto(f'{BASE}/settings', wait_until='domcontentloaded', timeout=16000)
    address = urlsplit(tab.url)
    return (response is not None and response.ok and address.hostname == 'vc.ru'
            and (address.path == '/settings' or address.path.startswith('/settings/'))
            and 'auth' not in parse_qs(address.query).get('modal', ()))


def check_editor():
    with sync_playwright() as p:
        browser = launch(p.chromium)
        tab = browser.new_page(locale='ru-RU')
        response = tab.goto(EDITOR, wait_until='domcontentloaded', timeout=16000)
        if response is None or not response.ok or urlsplit(tab.url).hostname != 'vc.ru':
            raise RuntimeError('Chrome не смог открыть редактор vc.ru.')
        print('vc.ru: Chrome открыл страницу редактора.')


def compact(text):
    return ' '.join(text.split())


def letters_and_digits(text):
    return ''.join(character for character in text.casefold() if character.isalnum())


def article_link(candidate):
    url = urlsplit(urljoin(BASE, candidate))
    if url.scheme == 'https' and url.netloc == 'vc.ru' and ARTICLE_PATH.fullmatch(url.path):
        return BASE + url.path.rstrip('/')
    return None


def draft_link(candidate):
    address = urlsplit(candidate)
    if address.scheme != 'https' or address.hostname != 'vc.ru':
        return None
    if DRAFT_PATH.fullmatch(address.path):
        return BASE + address.path
    query = parse_qs(address.query)
    draft_id = query.get('id', [''])[0]
    if address.path == '/' and query.get('modal') == ['editor'] and draft_id.isdecimal():
        editor_params = {key: query[key][0] for key in ('modal', 'action', 'id') if key in query}
        return f'{BASE}/?{urlencode(editor_params)}'
    return None


def matches_article(url, post_id):
    _, document = download(url, limit=8_000_000, timeout=6)
    targets = []
    for link in BeautifulSoup(document, 'html.parser').select('a[href]'):
        target = urlsplit(urljoin(BASE, link['href']))
        if target.hostname == 'api.vc.ru':
            targets.extend(value for values in parse_qs(target.query).values() for value in values)
        targets.append(target.geturl())
    return (any(target.rstrip('/') == f'{POST_ROOT}{post_id}' for target in targets)
            and any(urlsplit(target).hostname == 'vc.ru'
                    and urlsplit(target).path.rstrip('/') in BLOG_PATHS for target in targets))


def find_publication(post_id, title):
    """Check the public blog before retrying a request with an uncertain outcome."""
    _, document = download(BLOG, limit=8_000_000)
    links = BeautifulSoup(document, 'html.parser').select('a[href]')
    candidates = dict.fromkeys(article_link(link['href']) for link in links
                              if compact(link.get_text()) == compact(title))
    return next((url for url in candidates if url and matches_article(url, post_id)), None)


def confirm_blog(tab):
    """Require the blog name in the editor before making any content changes."""
    for target in (tab.get_by_text(BLOG_NAME, exact=True),
                   tab.get_by_role('button', name=BLOG_NAME, exact=True),
                   tab.get_by_role('link', name=BLOG_NAME, exact=True)):
        if target.count() and target.first.is_visible():
            return
    raise RuntimeError('В редакторе не удалось подтвердить блог «ОтЧАЙный Авитолог».')


def paste_text(context, tab, target, post, include_heading=False):
    context.grant_permissions(['clipboard-read', 'clipboard-write'], origin=BASE)
    markup = post.markup
    plain = f'{post.text}\n\nОригинал в Telegram: {post.source}'
    if include_heading:
        markup = f'<h2>{html.escape(post.title)}</h2>{markup}'
        plain = f'{post.title}\n\n{plain}'
    tab.evaluate('''async ({markup, text}) => {
        await navigator.clipboard.write([new ClipboardItem({
            'text/html': new Blob([markup], {type: 'text/html'}),
            'text/plain': new Blob([text], {type: 'text/plain'})
        })]);
    }''', {'markup': markup, 'text': plain})
    target.click()
    tab.keyboard.press('Control+v')
    expect(tab.get_by_text('Оригинал в Telegram', exact=True).first).to_be_visible(timeout=7000)
    expected_text = letters_and_digits(post.text)
    editor_text = letters_and_digits(' '.join(tab.locator(EDITABLE_FIELDS).all_inner_texts()))
    if expected_text not in editor_text:
        raise RuntimeError('Редактор не перенёс весь текст ожидаемой записи.')


def paste_photo(tab, title, url):
    mime, image = download(url, limit=10_000_000, timeout=8)
    if mime not in {'image/jpeg', 'image/png', 'image/webp'}:
        raise RuntimeError('Telegram вернул неподдерживаемый формат изображения.')
    link = tab.get_by_text('Оригинал в Telegram', exact=True).first
    link.evaluate('''(element, title) => {
        const block = element.closest('[contenteditable="true"]');
        if (!block) throw new Error('Не найден редактируемый блок.');
        const previous = document.querySelector('[data-autopost-editor]');
        previous?.removeAttribute('data-autopost-editor');
        let editor = block;
        while (editor && !editor.contains(title)) editor = editor.parentElement;
        if (!editor || editor === document.body || editor === document.documentElement) {
            throw new Error('Не удалось определить область редактора для проверки фото.');
        }
        editor.setAttribute('data-autopost-editor', '');
        const range = document.createRange();
        range.selectNodeContents(block);
        range.collapse(false);
        block.focus();
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
    }''', title.element_handle())
    tab.keyboard.press('Enter')
    tab.evaluate('''async ({mime, encoded}) => {
        const image = new Image();
        image.src = `data:${mime};base64,${encoded}`;
        await image.decode();
        const canvas = document.createElement('canvas');
        canvas.width = image.naturalWidth;
        canvas.height = image.naturalHeight;
        canvas.getContext('2d').drawImage(image, 0, 0);
        const png = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
        await navigator.clipboard.write([new ClipboardItem({'image/png': png})]);
    }''', {'mime': mime, 'encoded': base64.b64encode(image).decode('ascii')})
    images = tab.locator('[data-autopost-editor] img[src*="leonardo.osnova"]')
    before = images.evaluate_all('elements => elements.map(img => img.src)')
    tab.keyboard.press('Control+v')
    tab.wait_for_function('''before => Array.from(document.querySelectorAll(
        '[data-autopost-editor] img[src*="leonardo.osnova"]'
    )).some(img => !before.includes(img.src) && img.complete && img.naturalWidth > 0
                   && img.getClientRects().length > 0)''', arg=before, timeout=16000)


def edit_post(post, storage_state, before_publish=None, resume_draft=None, repair_draft=False):
    """Save a draft or publish it after persisting the retry marker."""
    with sync_playwright() as p:
        browser = launch(p.chromium)
        context = browser.new_context(storage_state=json.loads(storage_state), locale='ru-RU')
        tab = context.new_page()
        tab.set_default_timeout(9000)
        tab.goto(resume_draft or EDITOR, wait_until='domcontentloaded', timeout=16000)
        editor_fields = f'{TITLE_FIELDS}, {EDITABLE_FIELDS}'
        try:
            tab.wait_for_selector(editor_fields, timeout=10000)
        except BrowserTimeout:
            if resume_draft:
                raise RuntimeError('Не удалось открыть сохранённый черновик для повтора.') from None
            account = context.new_page()
            signed_in = is_signed_in(account)
            account.close()
            if not signed_in:
                raise RuntimeError('vc.ru не пропустил сервер в настройки аккаунта. Нужно обновить сессию входа.') from None
            tab.goto(BASE, wait_until='domcontentloaded', timeout=16000)
            write = tab.get_by_text('Написать', exact=True).filter(visible=True)
            try:
                write.first.click(timeout=6000)
                tab.wait_for_selector(editor_fields, timeout=10000)
            except BrowserTimeout:
                address = urlsplit(tab.url)
                modal = parse_qs(address.query).get('modal', [''])[0]
                modal = modal if modal in {'auth', 'editor'} else 'other'
                raise RuntimeError(f'Вход подтверждён, но редактор vc.ru не открылся. Страница: {address.path} (режим {modal}).') from None
        confirm_blog(tab)

        if repair_draft and resume_draft:
            source = tab.get_by_role('link', name='Оригинал в Telegram')
            redactor = tab.locator('.editor .ce-redactor:visible')
            blocks = redactor.locator(':scope > .ce-block')
            count = blocks.count()
            if source.count():
                expect(source.first).to_have_attribute('href', post.source)
                redactor.locator('.editor-text-tool:visible').first.click()
                tab.keyboard.press('Control+a')
                if redactor.locator('.ce-block--selected').count() < count:
                    tab.keyboard.press('Control+a')
                expect(redactor.locator('.ce-block--selected')).to_have_count(count)
                tab.keyboard.press('Backspace')
                expect(source).to_have_count(0)
            elif letters_and_digits(redactor.inner_text()):
                raise RuntimeError('Черновик изменился, и в нём больше нет ссылки на исходный пост.')
            paste_text(context, tab, redactor.locator('.editor-text-tool:visible').first, post, include_heading=True)
            title = redactor.locator('.editor-header-tool [contenteditable="true"]').first
            expect(title).to_have_text(post.title)
            if post.id == 621 and blocks.count() < 8:
                raise RuntimeError('Редактор объединил абзацы. Публикация ожидает проверки вёрстки.')
            for photo in reversed(post.photos):
                paste_photo(tab, title, photo)
        elif not resume_draft:
            fields = tab.locator(EDITABLE_FIELDS)
            title = tab.locator(TITLE_FIELDS).filter(visible=True)
            body = fields.first
            if title.count() == 0 and fields.count() >= 2:
                title = fields.first
                body = fields.nth(1)
            elif title.count() == 1 and title.evaluate('(element) => element.isContentEditable'):
                body = fields.nth(1)
            if title.count() != 1:
                raise RuntimeError('Не удалось определить поле заголовка vc.ru.')
            title.fill(post.title)
            if body.count() == 0:
                title.press('Enter')
            paste_text(context, tab, body, post)
            for photo in reversed(post.photos):
                paste_photo(tab, title, photo)
        source = tab.get_by_role('link', name='Оригинал в Telegram')
        expect(source.first).to_have_attribute('href', post.source)

        publish = tab.get_by_role('button', name='Опубликовать', exact=True).filter(visible=True)
        expect(publish).to_have_count(1)
        # The control is disabled while the editor autosaves the latest blocks.
        expect(publish).to_be_enabled(timeout=24000)
        if before_publish is None:
            save_button = tab.get_by_role('button', name=re.compile(r'^Сохранить( черновик)?$', re.I)).filter(visible=True)
            if save_button.count() == 1:
                save_button.click()
            tab.wait_for_url(lambda url: draft_link(url) is not None, timeout=15000)
            saved_draft = draft_link(tab.url)
            # Reopen from the saved address to confirm that the edit survived navigation.
            tab.goto(saved_draft, wait_until='domcontentloaded')
            expect(tab.get_by_role('link', name='Оригинал в Telegram').first).to_have_attribute('href', post.source)
            editor_text = letters_and_digits(' '.join(tab.locator(EDITABLE_FIELDS).all_inner_texts()))
            if letters_and_digits(post.text) not in editor_text:
                raise RuntimeError('После открытия черновика текст записи не подтвердился.')
            return saved_draft

        tab.wait_for_url(lambda url: draft_link(url) is not None, timeout=15000)
        if resume_draft and not repair_draft and post.id == 621:
            redactor = tab.locator('.editor .ce-redactor:visible')
            expect(redactor.locator('.editor-header-tool [contenteditable="true"]').first).to_have_text(post.title)
            if redactor.locator(':scope > .ce-block').count() < 8:
                raise RuntimeError('В сохранённом черновике не подтвердилась новая вёрстка.')
            expect(redactor.locator('img[src*="leonardo.osnova"]').first).to_be_visible()
        before_publish(draft_link(tab.url))
        def confirm_native_publication(dialog):
            if dialog.type == 'confirm' and compact(dialog.message) == 'Опубликовать пост?':
                dialog.accept()
            else:
                dialog.dismiss()

        tab.on('dialog', confirm_native_publication)
        publish.click()
        confirmation = tab.get_by_role('dialog').get_by_role('button', name='Опубликовать', exact=True)
        try:
            confirmation.wait_for(state='visible', timeout=3500)
            confirmation.click()
        except BrowserTimeout:
            if publish.count() == 2:
                publish.last.click()
        try:
            tab.wait_for_url(lambda url: article_link(url) is not None, timeout=15000)
        except BrowserTimeout:
            raise RuntimeError('vc.ru не показал адрес публичной записи после нажатия.') from None
        published_url = article_link(tab.url)
        if not matches_article(published_url, post.id):
            raise RuntimeError('Получена ссылка, но статья пока не подтверждена в открытом блоге.')
        return published_url
