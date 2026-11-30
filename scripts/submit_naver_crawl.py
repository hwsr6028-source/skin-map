#!/usr/bin/env python3
"""Naver Search Advisor partner crawl-request API, independently of IndexNow.
Requires an approved Naver partner accessToken in NAVER_CRAWL_ACCESS_TOKEN.
Submits up to 50 live indexable changed blog URLs per run, persists successes.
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
SITE = 'https://skin-map.pages.dev'
STATE_FILE = ROOT / '.github' / 'naver-crawl-submitted.json'
MAX_PER_DAY = 50
API_URL = 'https://apis.naver.com/searchadvisor/crawl-request/submit.json'

def fetch(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'SkinMapCrawler/1.0'})
    with urllib.request.urlopen(request, timeout=35) as response:
        if response.status != 200:
            raise RuntimeError('Cannot verify live sitemap: ' + str(response.status))
        return response.read()

def published_versions():
    posts=[]
    for file in (ROOT/'content'/'posts').glob('*.json'):
        try:
            raw=file.read_bytes()
            post=json.loads(raw.decode('utf-8'))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            print('Skipping invalid content:',file.name,exc)
            continue
        if post.get('status')!='published':continue
        approved=post.get('seo_approved')
        if approved is False or (isinstance(approved,str) and approved.lower().strip() in ('false','0','no','off')):continue
        if 'noindex' in str(post.get('robots') or '').lower():continue
        slug=str(post.get('slug') or file.stem).strip().lower()
        if not re.fullmatch(r'[가-힣ㄱ-ㅎㅏ-ㅣa-z0-9]+(?:-[가-힣ㄱ-ㅎㅏ-ㅣa-z0-9]+)*',slug):continue
        url=SITE+'/blog/'+urllib.parse.quote(slug,safe='-')+'/'
        updated=str(post.get('updated_at') or post.get('imported_at') or post.get('created_at') or post.get('date') or '')
        posts.append((updated,url,hashlib.sha256(raw).hexdigest()))
    posts.sort(key=lambda v:(v[0],v[1]),reverse=True)
    return posts

def live_sitemap_urls():
    root=ET.fromstring(fetch(SITE+'/sitemap.xml'))
    ns={'s':'http://www.sitemaps.org/schemas/sitemap/0.9'}
    return {e.text.strip() for e in root.findall('s:url/s:loc',ns) if e.text}

def load_state():
    if not STATE_FILE.exists():return {}
    data=json.loads(STATE_FILE.read_text(encoding='utf-8'))
    return data.get('submitted',{})

def submit(token,urls):
    payload=json.dumps({'urls':[{'url':url,'type':'update'} for url in urls]},ensure_ascii=False).encode('utf-8')
    request=urllib.request.Request(API_URL,data=payload,method='POST',headers={
        'Authorization':'Bearer '+token,
        'Content-Type':'application/json; charset=utf-8',
        'User-Agent':'SkinMapCrawler/1.0'
    })
    try:
        with urllib.request.urlopen(request,timeout=60) as response:
            code=response.status
            raw=response.read(8192)
    except urllib.error.HTTPError as error:
        code=error.code
        raw=error.read(8192)
    try:
        body=json.loads(raw.decode('utf-8','replace'))
    except ValueError:
        body={'message':raw.decode('utf-8','replace')[:500]}
    print('Naver crawl response HTTP',code,'code',body.get('errorCode'),'message',body.get('message'))
    if code!=200 or str(body.get('errorCode')) not in ('0','000'):
        raise RuntimeError('Naver crawl API rejected this request; submission state was not changed.')
    result=body.get('result') or {}
    count=result.get('requestUpdateCount')
    if count is not None and int(count)!=len(urls):
        raise RuntimeError('API accepted a different URL count; refusing to mark this batch complete.')
    return True

def main():
    token=os.environ.get('NAVER_CRAWL_ACCESS_TOKEN','').strip()
    if not token:
        print('NOT CONFIGURED: Naver partner crawl API accessToken missing.')
        print('Apply for official partnership, then set NAVER_CRAWL_ACCESS_TOKEN GitHub Actions secret.')
        return
    state=load_state()
    available=live_sitemap_urls()
    pending=[(url,version) for _,url,version in published_versions()
             if url in available and state.get(url)!=version]
    selected=pending[:MAX_PER_DAY]
    print('Eligible new/changed live URLs:',len(pending),'; this batch:',len(selected))
    if not selected:return
    submit(token,[url for url,_ in selected])
    for url,version in selected:state[url]=version
    STATE_FILE.parent.mkdir(parents=True,exist_ok=True)
    STATE_FILE.write_text(json.dumps({'version':1,'submitted':dict(sorted(state.items()))},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('Accepted:',len(selected),'URLs at',dt.datetime.now(dt.timezone.utc).isoformat())

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('ERROR:',exc,file=sys.stderr)
        sys.exit(1)
