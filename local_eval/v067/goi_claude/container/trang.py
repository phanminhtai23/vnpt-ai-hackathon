"""Runs in the task container. Turns an HTML page into text, tables, links and forms."""

import re
from html.parser import HTMLParser


class Page(HTMLParser):
    SKIP = {'script', 'style', 'nav', 'header', 'aside', 'title'}
    BLOCK = {'p', 'div', 'h1', 'h2', 'h3', 'h4', 'li', 'dl', 'dd', 'pre', 'form', 'section', 'table', 'label', 'fieldset', 'article'}

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.out, self.links, self.forms, self.tables = [], [], [], []
        self.skip, self.row, self.head, self.form, self.select, self.option = [], None, False, None, None, None
        self.title, self.in_title, self.pre = '', False, False
        self.feed(text)
        self.close()
        body = ''.join(self.out)
        self.text = re.sub(r'\n\s*\n+', '\n', re.sub(r'[ \t]+', ' ', body)).strip()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'title':
            self.in_title = True
        if tag == 'a' and a.get('href'):
            self.links.append(a['href'])
        if tag in self.SKIP:
            self.skip.append(tag)
        if self.skip:
            return
        if tag == 'form':
            self.form = {'action': a.get('action', ''), 'method': (a.get('method') or 'get').lower(), 'fields': []}
            self.forms.append(self.form)
        elif tag in ('input', 'textarea', 'button') and a.get('name') and self.form is not None:
            self.form['fields'].append({'name': a['name'], 'type': a.get('type', tag), 'value': a.get('value') or '', 'hint': a.get('placeholder') or a.get('title') or ''})
            if tag == 'input' and a.get('type') not in ('hidden', 'checkbox', 'radio') and a.get('value'):
                self.put(a['value'])
        elif tag == 'select':
            self.select = {'name': a.get('name', ''), 'type': 'select', 'value': '', 'hint': a.get('title') or '', 'options': []}
            if self.form is not None and self.select['name']:
                self.form['fields'].append(self.select)
        elif tag == 'option' and self.select is not None:
            self.option = {'value': a.get('value'), 'text': '', 'on': 'selected' in a}
        elif tag == 'table':
            above = [line.strip() for line in ''.join(self.out[-12:]).split('\n') if line.strip()]
            self.tables.append({'cot': [], 'dong': [], 'muc': above[-1][:80] if above and ' | ' not in above[-1] else ''})
            self.put('\n')
        elif tag == 'tr':
            self.row, self.head = [], True
        elif tag in ('td', 'th') and self.row is not None:
            self.row.append('')
            self.head &= tag == 'th'
        elif tag == 'dt':
            self.put('\n')
        elif tag == 'dd':
            self.put(': ')
        elif tag in ('s', 'del', 'strike'):
            self.put('[gạch]')
        elif tag == 'img':
            self.links.append(a.get('src', ''))
            self.put(f"[ảnh {a.get('src', '')}]")
        elif tag == 'br' or tag in self.BLOCK:
            self.put('\n')
        self.pre |= tag == 'pre'

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
            return
        if tag == 'option' and self.select is not None and self.option:
            o, self.option = self.option, None
            o['text'] = o['text'].strip()
            value = o['value'] if o['value'] is not None else o['text']
            self.select['options'].append(value if value == o['text'] else f"{value}={o['text']}")
            if o['on'] or not self.select['value']:
                self.select['value'] = value
                self.select['shown'] = o['text']
        elif tag == 'select' and self.select is not None:
            shown = self.select.get('shown', '')
            hint = self.select['hint']
            self.select = None
            self.put(shown + (f' ({hint})' if hint and hint != shown else ''))
        elif tag == 'tr' and self.row is not None:
            row, self.row = [re.sub(r'\s+', ' ', c).strip() for c in self.row], None
            if self.tables and any(row):
                table = self.tables[-1]
                if self.head and not table['cot']:
                    table['cot'] = row
                else:
                    table['dong'].append(row)
            self.put(' | '.join(row) + '\n')
        elif tag in ('s', 'del', 'strike'):
            self.put('[/gạch]')
        elif tag == 'form':
            self.form = None
        elif tag in self.BLOCK:
            self.put('\n')
        if tag == 'pre':
            self.pre = False

    def put(self, text):
        if self.option is not None:
            self.option['text'] += text
        elif self.row:
            self.row[-1] += text
        elif self.row is None:
            self.out.append(text)

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if not self.skip:
            self.put(data if self.pre else re.sub(r'\s+', ' ', data))
