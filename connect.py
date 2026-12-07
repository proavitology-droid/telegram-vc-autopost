"""Sign in directly at vc.ru and store the browser state in a GitHub Actions secret."""

import json
import shutil
import subprocess

from playwright.sync_api import Error as BrowserError, sync_playwright
from vc_editor import BASE, is_signed_in, launch

REPO = 'proavitology-droid/telegram-vc-autopost'


def verify_session(context):
    check = context.new_page()
    try:
        return is_signed_in(check)
    except BrowserError:
        print('vc.ru отвечает медленно. Проверьте его в открытом Chrome и повторите проверку.')
        return False
    finally:
        check.close()


def main():
    if not shutil.which('gh'):
        raise SystemExit('Нужен GitHub CLI (gh) и вход в ваш аккаунт GitHub.')
    login = subprocess.run(['gh', 'api', 'user', '--jq', '.login'], check=True,
                           capture_output=True, text=True).stdout.strip()
    if login.lower() != REPO.split('/')[0].lower():
        raise SystemExit(f'В GitHub CLI нужно войти как {REPO.split("/")[0]}. Сейчас используется {login}.')
    with sync_playwright() as p:
        browser = launch(p.chromium, headed=True)
        context = browser.new_context(locale='ru-RU')
        tab = context.new_page()
        try:
            tab.goto(BASE, wait_until='commit', timeout=12000)
        except BrowserError:
            print('Откройте https://vc.ru/ вручную в том окне Chrome, которое открыл скрипт.')
        while True:
            tab.bring_to_front()
            input('Дождитесь, пока на vc.ru появится ваш профиль, затем нажмите Enter здесь. ')
            if verify_session(context):
                break
            print('Вход в vc.ru ещё не подтверждён. Завершите вход в открытом окне.')
        state = context.storage_state()
        cookies = [cookie for cookie in state['cookies']
                   if cookie['domain'].lstrip('.') == 'vc.ru'
                   or cookie['domain'].lstrip('.').endswith('.vc.ru')]
        origins = [origin for origin in state['origins'] if origin['origin'] == BASE]
        if not cookies:
            raise SystemExit('Сессия vc.ru не найдена.')
        session = {'cookies': cookies, 'origins': origins}
        verification = browser.new_context(locale='ru-RU', storage_state=session)
        if not verify_session(verification):
            raise SystemExit('Сессия vc.ru не открылась при повторной проверке.')
        verification.close()
        secret = json.dumps(session, ensure_ascii=False)
        subprocess.run(['gh', 'secret', 'set', 'VC_STORAGE_STATE', '--repo', REPO],
                       input=secret.encode(), check=True)
    print('Сессия добавлена в секрет GitHub Actions.')


if __name__ == '__main__':
    main()
