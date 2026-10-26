import sys,re,json,urllib.request,ssl
base=sys.argv[1].rstrip('/'); paths=sys.argv[2:] or ['/']
ctx=ssl.create_default_context()
def get(u):
    r=urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'live-check'}),timeout=60,context=ctx); return r.status,r.read().decode('utf8','ignore'),r.geturl()
for p in paths:
    try: st,html,final=get(base+p)
    except Exception as e: print(f'  {p}: {e}'); continue
    m=re.search(r'<script type="importmap"[^>]*>(.*?)</script>',html,re.S)
    if not m: print(f'  {p}: {st} no importmap'); continue
    im=json.loads(m.group(1))['imports']
    out={}
    for k in ('router','@symfony/ux-router'):
        u=im.get(k)
        if not u: out[k]='MISSING'; continue
        if u.startswith('/'): u=re.match(r'(https?://[^/]+)',final).group(1)+u
        try: out[k]=get(u)[0]
        except Exception as e: out[k]=str(e)[:40]
    print(f'  {p}: {st} importmap router={out["router"]} ux-router={out["@symfony/ux-router"]}')
