import json
import os
from playwright.sync_api import sync_playwright
from vc_editor import launch, EDITABLE_FIELDS
from run import load_state

with sync_playwright() as p:
    browser = launch(p.chromium)
    context = browser.new_context(storage_state=json.loads(os.environ['VC_STORAGE_STATE']),locale='ru-RU')
    tab = context.new_page()
    tab.goto(load_state()['pending']['draft_url'], wait_until='domcontentloaded', timeout=16000)
    source = tab.get_by_role('link',name='Оригинал в Telegram').first
    source.wait_for(timeout=12000)
    def structure(locator):
        return locator.evaluate('''element => {
            const items=[];
            for(let e=element; e && e!==document.body && items.length<12;e=e.parentElement){
                items.push([e.tagName,e.className, e.getAttribute('contenteditable'), e.querySelectorAll('[contenteditable]').length,e.querySelectorAll('img').length]);
            }
            return items;
        }''')
    print('SOURCE STRUCTURE:',structure(source))
    print('TITLE STRUCTURE:',structure(tab.locator(EDITABLE_FIELDS).first))
    print('FIELD LENGTHS:',tab.locator(EDITABLE_FIELDS).evaluate_all('e=>e.map(x=>[x.className,x.innerText.length]).slice(0,30)'))
    button=tab.get_by_role('button',name='Опубликовать',exact=True).filter(visible=True).first
    print('BUTTON STRUCTURE:',structure(button))
