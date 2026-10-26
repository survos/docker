#!/usr/bin/env python3
"""Move one Survos app's browser path() to symfony/ux-router. Usage: migrate_app.py <app-dir>

Does NOT commit. Steps: undo mono symlinks, require ux-router, update survos/*, map 'router' in
importmap.php, make var/routes exist before cache:clear, convert survos_js_twig.routing, replace the
old JsonRoutingTest with a ux-router wiring test.
"""
import collections, json, os, re, subprocess, sys
from pathlib import Path

app = Path(sys.argv[1]).resolve()
os.chdir(app)

def run(*cmd, check=True, env=None):
    print('$', ' '.join(cmd), flush=True)
    r = subprocess.run(cmd, text=True, capture_output=True, env={**os.environ, **(env or {})})
    out = (r.stdout + r.stderr)
    for line in out.splitlines():
        if re.search(r'Upgrading survos|Installing symfony/ux-router|Configuring symfony/ux-router|Problem|\\[ERROR\\]|Skipping recipe|Your requirements', line) and 'Extracting' not in line:
            print('   ', line[:200])
    if check and r.returncode:
        print(out[-2000:])
        sys.exit(f'FAILED: {" ".join(cmd)}')
    return r

# 1. undo mono symlinks
links = [p for p in Path('vendor/survos').iterdir() if p.is_symlink()] if Path('vendor/survos').is_dir() else []
if links:
    run('../mono/link', '.', '--rollback')
    run('composer', 'install', '--no-interaction')

# 2. install + update
Path('var/routes').mkdir(parents=True, exist_ok=True)
if 'symfony/ux-router' not in Path('composer.json').read_text():
    run('composer', 'require', 'symfony/ux-router', '--no-interaction')
run('composer', 'update', 'survos/*', '--with-dependencies', '--no-interaction')

# 3. importmap
im = Path('importmap.php'); s = im.read_text()
if "'router' =>" not in s:
    if "'@symfony/ux-router'" not in s:
        s = s.replace("return [\n", "return [\n    '@symfony/ux-router' => ['path' => './vendor/symfony/ux-router/assets/dist/router_controller.js'],\n", 1)
    s = s.replace("    '@symfony/ux-router' =>", "    'router' => ['path' => './assets/router.js'],\n    '@symfony/ux-router' =>", 1)
    im.write_text(s)
assert "'router' =>" in im.read_text(), 'router entry not added'

# 4. composer scripts
d = json.loads(Path('composer.json').read_text(), object_pairs_hook=collections.OrderedDict)
sc = d.get('scripts') or collections.OrderedDict()
new = collections.OrderedDict()
if 'pre-install-cmd' not in sc:
    new['pre-install-cmd'] = 'mkdir -p var/routes'
for k, v in sc.items():
    new[k] = v
if 'pre-update-cmd' not in new:
    new['pre-update-cmd'] = 'mkdir -p var/routes'
d['scripts'] = new
raw = Path('composer.json').read_text()
indent = 4 if re.search(r'\n    "', raw) else 2
Path('composer.json').write_text(json.dumps(d, indent=indent, ensure_ascii=False).replace('\\/', '/') + '\n')

# 5. survos_js_twig.routing -> ux_router.routes
cfg = Path('config/packages/survos_js_twig.yaml')
patterns = []
if cfg.exists():
    text = cfg.read_text()
    m = re.search(r'routes_to_expose:\n((?:\s+- .*\n?)+)', text)
    if m:
        for item in re.findall(r'-\s+(.+)', m.group(1)):
            item = item.strip().strip("'\"")
            r = re.fullmatch(r'/\^?([A-Za-z0-9_]+)(?:\.\*)?\$?/', item)
            patterns.append((r.group(1) + '*') if r else item)
    # drop the routing node, keep other keys
    text = re.sub(r'\n?\s*routing:\n(?:\s+.*\n?)*', '\n', text).rstrip() + '\n'
    if re.fullmatch(r'\s*survos_js_twig:\s*', text):
        subprocess.run(['git', 'rm', '-q', str(cfg)])
    else:
        cfg.write_text(text)
if patterns:
    uy = Path('config/packages/ux_router.yaml'); t = uy.read_text()
    block = 'routes:\n' + ''.join(f"        - '{p}'\n" for p in dict.fromkeys(patterns))
    t = re.sub(r'(?m)^    routes:.*\n', '    ' + block.replace('\n        ', '\n        '), t, count=1) if re.search(r'(?m)^    routes:', t) else t
    uy.write_text(t)
    print('   routes patterns:', patterns)

# 6. warm + list exposed routes
run('rm', '-rf', 'var/routes', check=False)
Path('var/routes').mkdir(parents=True, exist_ok=True)
subprocess.run(['rm', '-rf', 'var/cache/dev'])
run('php', 'bin/console', 'cache:clear')
idx = Path('var/routes/index.js').read_text()
exposed = re.findall(r'^    "([^"]+)": \{', idx, re.M)
print('   exposed routes:', len(exposed), exposed[:8])

# 7. replace the old routing test
tests = Path('tests'); old = tests / 'JsonRoutingTest.php'
if old.exists():
    subprocess.run(['git', 'rm', '-q', str(old)])
if tests.is_dir():
    pick = [n for n in exposed if not n.startswith(('_', 'api_', 'survos_', 'app_login', 'app_logout'))][:3] or exposed[:2]
    asserts = '\n'.join(f"        self::assertStringContainsString('\"{n}\"', $dumped);" for n in pick)
    (tests / 'UxRouterWiringTest.php').write_text(f'''<?php

declare(strict_types=1);

namespace App\\Tests;

use App\\Kernel;
use Symfony\\Bundle\\FrameworkBundle\\Test\\KernelTestCase;
use Symfony\\Component\\Filesystem\\Filesystem;

/** Browser path() comes from symfony/ux-router: routes are dumped on warmup and the app maps `router`. */
final class UxRouterWiringTest extends KernelTestCase
{{
    protected static function getKernelClass(): string
    {{
        return Kernel::class;
    }}

    public function testWarmupDumpsRoutesAndTheRouterIsMapped(): void
    {{
        $projectDir = dirname(__DIR__);
        // Reproduce a fresh checkout instead of passing on a stale route dump.
        (new Filesystem())->remove($projectDir.'/var/routes');
        self::bootKernel();
        $warmer = self::getContainer()->get('cache_warmer');
        $warmer->enableOptionalWarmers();
        $warmer->warmUp(self::$kernel->getCacheDir());

        self::assertFalse(class_exists('FOS\\\\JsRoutingBundle\\\\FOSJsRoutingBundle'));
        $dumped = file_get_contents($projectDir.'/var/routes/index.js');
{asserts}

        $entries = require $projectDir.'/importmap.php';
        self::assertArrayHasKey('router', $entries);
        self::assertArrayHasKey('@symfony/ux-router', $entries);
        foreach (array_keys($entries) as $entry) {{
            self::assertStringNotContainsString('@survos/js-twig/', $entry);
        }}
        self::assertFileExists($projectDir.'/assets/router.js');
    }}
}}
''')
print('   wrote tests/UxRouterWiringTest.php asserting', pick)

# 8. test env cache + phpunit
subprocess.run(['rm', '-rf', 'var/cache/test'])
r = subprocess.run(['php', 'vendor/bin/phpunit'], text=True, capture_output=True)
tail = re.sub(r'\x1b\[[0-9;]*m', '', r.stdout + r.stderr)
print('   phpunit:', [l for l in tail.splitlines() if re.match(r'(OK|Tests:|FAILURES|ERRORS|No tests)', l)])

# 9. prod rehearsal: fresh cache, compile assets
subprocess.run(['rm', '-rf', 'var/routes', 'var/cache/prod']); Path('var/routes').mkdir(parents=True)
env = {'APP_ENV': 'prod', 'APP_DEBUG': '0'}
r1 = run('php', 'bin/console', 'cache:clear', check=False, env=env)
r2 = run('php', 'bin/console', 'asset-map:compile', check=False, env=env)
ok = r1.returncode == 0 and r2.returncode == 0 and any(Path('public/assets').glob('router-*.js'))
print('   prod cache:clear', r1.returncode, ' asset-map:compile', r2.returncode, ' router asset:', ok)
subprocess.run(['rm', '-rf', 'public/assets'])
subprocess.run(['git', 'status', '--short'])
