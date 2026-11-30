#!/usr/bin/env python3
"""Submit up to 50 newly published/changed blog URLs to Naver IndexNow.

Only URLs already present in the live sitemap are eligible. Successfully
accepted revisions are recorded so a later daily run will not resend them.
Standard library only. Safe to run with GITHUB_ACTIONS.
"""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
HOST = 'skin-map.pages.dev'
SITE = 'https://' + HOST
KEY = 'd507d99d18a0029f9e6a7f92d608f0d7'
STATE_FILE = ROOT / '.github' / 'indexnow-submitted.json'
LIMIT = 50
ENDPOINT = 'https://searchadvisor.naver.com/indexnow'
SITEMAP = SITE + '/sitemap.xml'
KEY_URL = SITE + '/' + KEY + '.txt'

def get_url(url, timeout=25):
    request = urllib.request.Request(url, headers={
        'User-Agent': 'SkinMapIndexNow/1.0 (+https://skin-map.pages.dev/)',
        'Accept': 'application/xml,text/plain,*/*',
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f'HTTP {response.status}: {url}')
        return response.read()

def load_published():
    result = []
    for path in (ROOT / 'content' / 'posts').glob('*.json'):
        try:
            raw = path.read_bytes()
            post = json.loads(raw.decode('utf-8'))
        except (ValueError, UnicodeDecodeError) as exc:
            print(f'SKIP invalid JSON {path.name}: {exc}')
            continue
        if post.get('status') != 'published':
            continue
        approved = post.get('seo_approved', None)
        if approved is False or (isinstance(approved, str) and approved.strip().lower() in ('false', '0', 'no', 'off')):
            continue
        if 'noindex' in str(post.get('robots') or '').lower():
            continue
        slug = str(post.get('slug') or path.stem).strip().lower()
        if not re.fullmatch(r'[가-힣ㄱ-ㅎㅏ-ㅣa-z0-9]+(?:-[가-힣ㄱ-ㅎㅏ-ㅣa-z0-9]+)*', slug):
            continue
        url = SITE + '/blog/' + urllib.parse.quote(slug, safe='-') + '/'
        version = hashlib.sha256(raw).hexdigest()
        updated = str(post.get('updated_at') or post.get('imported_at') or post.get('created_at') or post.get('date') or '')
        result.append((updated, url, version))
    result.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return result

def load_state():
    if not STATE_FILE.exists():
        return {}
    try:
        data = json.loads(STATE_FILE.read_text(encoding='utf-8'))
        return data.get('submitted', {}) if isinstance(data.get('submitted'), dict) else {}
    except (ValueError, OSError):
        raise RuntimeError('IndexNow state corrupted. Refusing to resubmit without review.')

def write_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {'version': 1, 'submitted': dict(sorted(state.items()))}
    STATE_FILE.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

def live_urls():
    raw = get_url(SITEMAP)
    root = ET.fromstring(raw)
    ns = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
    return {x.text.strip() for x in root.findall('s:url/s:loc', ns) if x.text}

def submit(urls):
    data = json.dumps({
        'host': HOST,
        'key': KEY,
        'keyLocation': KEY_URL,
        'urlList': urls,
    }, ensure_ascii=False).encode('utf-8')
    request = urllib.request.Request(
        ENDPOINT, data=data, method='POST',
        headers={'Content-Type': 'application/json; charset=utf-8', 'User-Agent': 'SkinMapIndexNow/1.0'},
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            status = response.status
            detail = response.read(512).decode('utf-8', 'replace')
    except urllib.error.HTTPError as error:
        status = error.code
        detail = error.read(512).decode('utf-8', 'replace')
    print(f'IndexNow result: HTTP {status} / {detail[:300]}')
    return status in (200, 202)

def main():
    key_data = get_url(KEY_URL, timeout=20).decode('utf-8', 'replace').strip()
    if key_data != KEY:
        raise RuntimeError('Live IndexNow verification key missing or mismatched. No URLs submitted.')
    public = live_urls()
    state = load_state()
    items = load_published()
    pending = [(url, version) for _, url, version in items
               if url in public and state.get(url) != version]
    chosen = pending[:LIMIT]
    print(f'Published posts: {len(items)}; pending live revisions: {len(pending)}; submit limit: {LIMIT}')
    if not chosen:
        print('No new live posts to submit.')
        return
    urls = [url for url, _ in chosen]
    if not submit(urls):
        raise RuntimeError('IndexNow did not accept this batch. State unchanged; next run can retry.')
    stamp = dt.datetime.now(dt.timezone.utc).isoformat()
    for url, version in chosen:
        state[url] = version
    write_state(state)
    print(f'SUBMITTED {len(urls)} URLs at {stamp}')
    for url in urls:
        print('  ' + url)

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('ERROR:', exc, file=sys.stderr)
        sys.exit(1)
