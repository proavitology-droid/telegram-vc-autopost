"""Read the public web preview of a single Telegram channel."""

import html
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup, NavigableString

CHANNEL = 'otchayny_avitolog'
FEED_URL = f'https://t.me/s/{CHANNEL}'
POST_ROOT = f'https://t.me/{CHANNEL}/'
USER_AGENT = 'Mozilla/5.0 (compatible; Telegram to vc.ru publisher)'
SAFE_TAGS = {'a', 'b', 'strong', 'i', 'em', 'u', 's', 'del', 'br', 'code', 'pre', 'blockquote', 'p', 'ul', 'ol', 'li'}
PHOTO_URL = re.compile(r'''url\(\s*['"]?(https://[^'"\)\s]+)''')
BULLET = re.compile(r'^\s*[▪▫◾◽•◦]\ufe0f?\s*')


@dataclass(frozen=True)
class Post:
    id: int
    title: str
    text: str
    markup: str
    photos: tuple[str, ...]
    needs_review: bool
    published_at: datetime | None = None

    @property
    def source(self):
        return f'{POST_ROOT}{self.id}'


def download(url, limit, timeout=12):
    request = Request(url, headers={'User-Agent': USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        content = response.read(limit + 1)
        if len(content) > limit:
            raise ValueError('Ответ превышает допустимый размер.')
        return response.headers.get_content_type(), content


def editor_text(cleaned):
    """Separate Telegram line breaks into editor blocks while retaining inline styles."""
    lines = ['']
    tags = []

    def newline():
        lines[-1] += ''.join(closing for _, closing in reversed(tags))
        lines.append(''.join(opening for opening, _ in tags))

    def append(node):
        if isinstance(node, NavigableString):
            parts = str(node).split('\n')
            for index, part in enumerate(parts):
                if index:
                    newline()
                lines[-1] += html.escape(part, quote=False)
            return
        if node.name == 'br':
            newline()
            return
        block = node.name in {'p', 'li', 'ul', 'ol', 'pre', 'blockquote'}
        if block:
            newline()
            for child in node.children:
                append(child)
            newline()
            return
        href = f' href="{html.escape(node["href"], quote=True)}"' if 'href' in node.attrs else ''
        opening = f'<{node.name}{href}>'
        closing = f'</{node.name}>'
        lines[-1] += opening
        tags.append((opening, closing))
        for child in node.children:
            append(child)
        tags.pop()
        lines[-1] += closing

    for node in cleaned.children:
        append(node)
    blocks = []
    bullet_items = []
    body_lines = []
    title = ''
    for line in lines:
        fragment = BeautifulSoup(line, 'html.parser')
        text = fragment.get_text().strip()
        if text and not title:
            title = text
            if len(title) <= 120:
                continue
            title = title[:117].rstrip() + '…'
        if BULLET.match(text):
            marker = next((part for part in fragment.strings if part.strip()), None)
            if marker is not None:
                marker.replace_with(BULLET.sub('', str(marker)))
            bullet_items.append(f'<li>{fragment}</li>')
            body_lines.append(BULLET.sub('', text))
        else:
            if bullet_items:
                blocks.append(f'<ul>{"".join(bullet_items)}</ul>')
                bullet_items.clear()
            if text:
                blocks.append(f'<p>{fragment}</p>')
                body_lines.append(text)
    if bullet_items:
        blocks.append(f'<ul>{"".join(bullet_items)}</ul>')
    return title, '\n\n'.join(body_lines), ''.join(blocks)


def parse_page(raw_html):
    soup = BeautifulSoup(raw_html, 'html.parser')
    posts = []
    for message in soup.select(f'.tgme_widget_message[data-post^="{CHANNEL}/"]'):
        post_id = int(message['data-post'].rsplit('/', 1)[1])
        date = message.select_one('.tgme_widget_message_date time[datetime]')
        published_at = datetime.fromisoformat(date['datetime'].replace('Z', '+00:00')) if date else None
        content = message.select_one('.tgme_widget_message_text')
        cleaned = BeautifulSoup(content.decode_contents() if content else '', 'html.parser')
        for element in cleaned.find_all(['script', 'style', 'iframe', 'object']):
            element.decompose()
        for element in cleaned.find_all(True):
            if element.name not in SAFE_TAGS:
                element.unwrap()
                continue
            href = element.get('href', '')
            element.attrs = {}
            if element.name == 'a' and urlsplit(href).scheme in {'http', 'https'}:
                element['href'] = href
        title, body, text_markup = editor_text(cleaned)
        if post_id == 621:
            title = 'Чему вы научитесь на курсе. Часть 3'
        photos = []
        video = message.select_one('.tgme_widget_message_video_player, video')
        for photo in message.select('.tgme_widget_message_photo_wrap, .tgme_widget_message_video_thumb'):
            match = PHOTO_URL.search(photo.get('style', ''))
            if match:
                photos.append(match.group(1))
        needs_review = bool(message.select_one(
            '.tgme_widget_message_document, .tgme_widget_message_voice,'
            ' .tgme_widget_message_poll, .tgme_widget_message_forwarded_from,'
            ' .tgme_widget_message_sticker, .tgme_widget_message_unsupported'
        ))
        source = f'{POST_ROOT}{post_id}'
        video_note = ' (видео)' if video else ''
        markup = f'{text_markup}<p><a href="{html.escape(source)}">Оригинал в Telegram</a>{video_note}</p>'
        default_title = 'Видео из Telegram' if video else 'Публикация из Telegram'
        posts.append(Post(post_id, title or default_title, body, markup,
                          tuple(dict.fromkeys(photos)), needs_review or not (title or photos or video), published_at))
    return sorted(posts, key=lambda post: post.id)


def page(before=None):
    url = FEED_URL if before is None else f'{FEED_URL}?{urlencode({"before": before})}'
    _, result = download(url, limit=3_000_000)
    posts = parse_page(result)
    if not posts and before is None:
        raise RuntimeError('Telegram не вернул публичные записи канала.')
    return posts


def since(cursor):
    """Return all reachable newer posts oldest first, even after a missed run."""
    pending = {}
    before = None
    for _ in range(12):
        posts = page(before)
        if not posts:
            return sorted(pending.values(), key=lambda post: post.id)
        pending.update({post.id: post for post in posts if post.id > cursor})
        oldest = posts[0].id
        if oldest <= cursor:
            return sorted(pending.values(), key=lambda post: post.id)
        if before is not None and oldest >= before:
            raise RuntimeError('Telegram повторил страницу. Очередь сохранена.')
        before = oldest
    raise RuntimeError('Слишком много страниц новых записей. Очередь сохранена.')
