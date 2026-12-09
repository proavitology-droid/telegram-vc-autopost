"""Formatting-only edits for the requested vc.ru back catalog."""
from copy import deepcopy
import html
import re

from bs4 import BeautifulSoup, NavigableString

TITLES = {
    '2251379': 'Как стать авитологом?',
    '3308485': 'Когда мы научили ученицу отстаивать свои границы, но немного перестарались',
    '3280441': 'Основы работы с Авито, без которых легко слить бюджет',
    '3280419': 'Думаете, что знаете основы Авито? Давайте проверим',
    '3280336': 'На Авито звонки и сообщения стали платными',
    '3193346': 'Кейс: продвижение пологов и тентов для КамАЗов',
    '3193351': 'Защита сделки в услугах на Авито',
    '3193355': 'Отзывы наших учеников',
    '3193357': 'Кейс: продвижение доставки товаров из Китая',
    '3193362': 'Ави Pro: новый сервис для продавцов на Авито',
    '3193364': 'Почему клиент пропадает после вопроса «Сколько стоит?»',
    '3193367': 'Бесплатное продвижение на Авито в 2026 году',
    '3193412': '5 фраз, которые делают описание слабым',
    '2865230': 'Как продолжать пользоваться Telegram. Часть 2',
    '2865164': 'Как продолжать пользоваться Telegram. Часть 1',
    '2758825': 'Напишите «Старт» в комментариях — пришлю 3 бесплатных урока',
    '2749703': 'Почему стоит выбрать удалённую работу?',
    '2740711': 'Продвижение на Авито',
    '2622248': 'Лига авитологов',
    '2306176': 'Как не слить бюджет на Авито?',
    '2303313': 'Как повысить кликабельность объявлений на Авито',
    '2301617': 'Почему на Авито нет заявок, а деньги «сгорают»?',
    '2285910': 'Как авитологу повысить самоценность и чек за услуги',
    '2280325': 'Автозагрузка для Авито от Adviz',
    '2271710': 'Полезный инструмент для авитологов',
    '2262847': 'Первый выпуск на канале «ОтЧАЙный Авитолог»',
    '2251387': 'Подарки и бонусы для подписчиков',
}
MARKS = '📌🔸🔹➡➖▪▫◾◽•🔴🔵🟣🟢🗣👤✅✔❌👉↖🔜❗☕🦄☀👹🧘↪▼'
EDGE = re.compile(r'^[\s\ufe0f\u200d\U0001f300-\U0001faff❗❓‼⁉✔✅❌➡⬅↖➖▪▫◾◽•☀\u2640\u2642]+|[\s\ufe0f\u200d\U0001f300-\U0001faff❗❓‼⁉✔✅❌➡⬅↖➖▪▫◾◽•☀\u2640\u2642]+$')
BREAKS = re.compile(rf'\n+|(?<=\S)\s+(?=[{re.escape(MARKS)}])')
BULLET = re.compile(r'^(?:[➖▪▫◾◽•🔴🔵🟣🟢✅✔❌]|—\s)')
HEADING = re.compile(r'^(?:что сделали|результаты|как это будет работать|зачем это |как это работает|какие |что это|важно|ситуация\s+\d+|почему так происходит|главный вывод|с чего начать|что можно сделать|настройка рекламы|обучение)\b', re.I)


def plain(raw):
    return BeautifulSoup(raw or '', 'html.parser').get_text(' ', strip=True)


def signature(raw):
    return ''.join(c for c in plain(raw).casefold() if c.isalnum())


def clean_edges(raw):
    soup = BeautifulSoup(raw, 'html.parser')
    meaningful = [node for node in soup.find_all(string=True) if node.strip()]
    if meaningful:
        for node in {id(meaningful[0]): meaningful[0], id(meaningful[-1]): meaningful[-1]}.values():
            if node.find_parent(['a', 'code']) is None:
                value = str(node)
                # Keep spacing between inline tags.
                stripped = EDGE.sub('', value)
                if stripped:
                    if value[:1].isspace() and node is not meaningful[0]:
                        stripped = ' ' + stripped
                    if value[-1:].isspace() and node is not meaningful[-1]:
                        stripped += ' '
                node.replace_with(stripped)
    return str(soup)


def lines_from_html(raw):
    soup = BeautifulSoup(raw, 'html.parser')
    results = ['']
    tags = []

    def new_line():
        results[-1] += ''.join(end for _, end in reversed(tags))
        results.append(''.join(start for start, _ in tags))

    def walk(node):
        if isinstance(node, NavigableString):
            parts = [str(node)] if node.find_parent(['a', 'code', 'pre']) else BREAKS.split(str(node))
            for index, part in enumerate(parts):
                if index:
                    new_line()
                results[-1] += html.escape(part, quote=False)
            return
        if node.name == 'br':
            new_line()
            return
        if node.name in {'p', 'div'}:
            new_line()
            for child in node.children:
                walk(child)
            new_line()
            return
        # Retain links and inline emphasis with their original attributes.
        opening = node.decode().split('>', 1)[0] + '>'
        closing = f'</{node.name}>'
        if node.name in {'img', 'hr', 'input', 'wbr'}:
            results[-1] += opening
            return
        results[-1] += opening
        tags.append((opening, closing))
        for child in node.children:
            walk(child)
        tags.pop()
        results[-1] += closing

    for child in soup.children:
        walk(child)
    return [line for line in results if plain(line) or '<img' in line]


def block(kind, data):
    return {'type': kind, 'cover': False, 'hidden': False, 'anchor': '', 'data': data}


def sentence_case(heading):
    if heading.isupper() and len(heading) > 5:
        lower = heading.lower()
        lower = re.sub(r'\bавито\b', 'Авито', lower)
        lower = re.sub(r'\b(?:ctr|seo|vpn|ltv|b2b|pro)\b', lambda m: m[0].upper(), lower)
        return lower[0].upper() + lower[1:]
    return heading


def text_blocks(source, original_title):
    raw = source['data'].get('text', '')
    if not isinstance(raw, str) or not raw or source.get('hidden'):
        return [source]
    # Embedded objects, tables, custom HTML and block quotes already have meaningful structure.
    if re.search(r'<(?:iframe|table|blockquote|code|pre|img|video|audio|ul|ol|h[1-6])\b', raw, re.I):
        return [source]
    results = []
    bullets = []
    def flush():
        if bullets:
            if len(bullets) > 1:
                results.append(block('list', {'items': list(bullets), 'type': 'UL'}))
            else:
                results.append(block('text', {'text': f'<p>{bullets[0]}</p>'}))
            bullets.clear()

    lines = lines_from_html(raw)
    for index, segment in enumerate(lines):
        rendered = plain(segment)
        contents = clean_edges(segment)
        label = plain(contents)
        if not label or (len(label) >= 5 and set(label) <= {'_', '—', '-', ' '}):
            flush()
            continue
        if index == 0 and original_title and signature(label) == signature(original_title) and '<a ' not in segment and not source.get('anchor'):
            continue
        if BULLET.match(rendered):
            if rendered.startswith('—'):
                contents = re.sub(r'^\s*—\s*', '', contents)
            bullets.append(contents)
            continue
        flush()
        if '<a ' not in contents and rendered.startswith(('📌', '🔸', '🔹')) and ':' in label[:75]:
            head, rest = label.split(':', 1)
            results.append(block('header', {'text': sentence_case(head.strip()), 'style': 'h2'}))
            if rest.strip():
                if rest.strip().startswith('—'):
                    bullets.extend(html.escape(part.strip()) for part in re.split(r'(?:^|\s)\s*—\s+', rest.strip()) if part.strip())
                else:
                    results.append(block('text', {'text': f'<p>{html.escape(rest.strip())}</p>'}))
        elif (HEADING.match(label) and 4 < len(label) <= 74
              and (label.endswith((':', '?')) or len(label.split()) <= 4) and '<a ' not in contents):
            results.append(block('header', {'text': sentence_case(label.rstrip(':')), 'style': 'h2'}))
        elif 6 < len(label) <= 200 and label[:1] in '«“"' and label[-1:] in '»”"' and '<a ' not in contents:
            results.append(block('quote', {'text': f'<p>{contents}</p>', 'subline1': ''}))
        else:
            results.append(block('text', {'text': f'<p>{contents}</p>'}))
    flush()
    if not results:
        return [source]
    results[0].update({key: value for key, value in source.items() if key not in {'type','data'}})
    if len(results) == 1 and results[0]['type'] == 'text':
        # Formatting an already readable paragraph should not cause a needless rewrite.
        original = BeautifulSoup(raw, 'html.parser')
        original_p = original.find('p')
        if original_p and len(original.select('p')) == 1 and not original.select_one('br') and plain(raw) == plain(results[0]['data']['text']):
            return [source]
    return results


def format_post(post_id, post_title, blocks):
    revised = []
    new_title = TITLES.get(post_id, post_title)
    for index, item in enumerate(blocks):
        kind = item['type']
        if index == 0 and kind == 'header' and new_title:
            item = deepcopy(item)
            item['data']['text'] = html.escape(new_title, quote=False)
            revised.append(item)
        elif kind == 'text':
            revised.extend(text_blocks(item, post_title))
        elif kind in {'header', 'quote'} and not item.get('hidden'):
            item = deepcopy(item)
            field = item['data'].get('text')
            if isinstance(field, str):
                adjusted = clean_edges(field)
                if kind == 'header' and not BeautifulSoup(adjusted, 'html.parser').find('a'):
                    adjusted = html.escape(sentence_case(plain(adjusted)), quote=False)
                item['data']['text'] = adjusted or field
            if kind == 'header' and item['data'].get('style') == 'h1':
                item['data']['style'] = 'h2'
            revised.append(item)
        else:
            revised.append(item)
    if new_title and (not blocks or blocks[0]['type'] != 'header'):
        revised.insert(0, block('header', {'text': html.escape(new_title, quote=False), 'style': 'h2'}))
    return revised, new_title
