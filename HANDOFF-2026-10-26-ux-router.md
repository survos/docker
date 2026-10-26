# Handoff 2026-10-26: browser `path()` moved to symfony/ux-router

## What changed
Browser-side `path()` now comes from **symfony/ux-router** everywhere in mono. `js-twig-bundle` still renders
Twig in the browser; it no longer ships a route generator.

- mono **2.43.21** (commit `b51ace1e5`): `search`, `meili`, `folio`, `api-grid`, `tree`, `js-twig` bundles import the
  app's `router` module. Removed from js-twig-bundle: `assets/routing.js`, `RoutingImportCompiler`,
  `FosRoutingCacheWarmer`, `ExposedRoutesExtractor`, `RoutesResponse`, `routing-migration.md`. The
  `survos_js_twig.routing` config key still parses but is deprecated and does nothing (remove it in a later release).
- `api-grid-bundle`'s `assets/package.json` declares the `@survos/grid-bundle/src/controllers/grid_controller.js`
  importmap entry (Flex copies it when `synchronize_package_json` is on; confirmed in bench).
- `tests/release/test_asset_namespaces.py` (mono) fails if a bundle's asset namespace is not `@` + its Composer name.

## What an app needs (the contract)
1. `composer require symfony/ux-router` (creates `assets/router.js`, `config/packages/ux_router.yaml`).
2. `importmap.php`: `'router' => ['path' => './assets/router.js']` and `'@symfony/ux-router'` (Flex omits both when
   `synchronize_package_json` is false, e.g. tree-demo).
3. `composer.json` scripts: `"pre-install-cmd": "mkdir -p var/routes"` and the same for `pre-update-cmd`.
   Without it a fresh build fails at `cache:clear` with "DoctrineMetadataCacheWarmer must load metadata first"
   (ux-router's warmer is only optional once `var/routes` exists). Reported at https://github.com/symfony/ux/discussions/4150.
4. Expose every route client code calls: `options: ['expose' => true]` or `ux_router.routes` globs (`'app_*'`).
5. Replace imports of `@survos/js-twig-bundle/routing`, `@survos/js-twig/routing`, `@survos/js-twig/generated/fos_routes.js` with `router`.

Scripts in this folder: `ux-router-migrate-app.py <app>` (does 1-5 plus the wiring test and a prod rehearsal, never commits),
`ux-router-deploy-app.sh <app>` (push origin + dokku, stops on failure, checks the live site),
`ux-router-live-check.py <url> [paths]` (checks the live importmap and the router assets).

## Done and live (pushed to origin and Dokku, home page + importmap checked live)
tree-demo, cue, showcase, rsun, rut, pressia, packages, ssai.

## Outstanding
- **bench: committed on `main` (3dfec92) and pushed to GitHub, NOT deployed.** Production (`searchbench`) runs the `es`
  branch (Elasticsearch, last commit 2026-09-18); `main` is a different line (Meilisearch, Symfony 8.2), so Dokku refuses it
  as non-fast-forward. Do not force-push. The same migration has to be applied to `es`. Also on `main`: `request_data()` Twig
  function no longer exists (removed with scraper-bundle), so `/simple` and `/grid` return 500; several `/meili-dashboard`
  pages need tables/Meilisearch that are not there locally.
- **Apps not migrated** (all have `survos/js-twig-bundle`; most had uncommitted work from other sessions): ff, kpa,
  mediary, pgsc, ink, zm, harvest, fotostory, ai-pipeline-demo, fw7-demo, dummy, TablerApp. Any of them that updates
  api-grid/tree/search/meili/folio **without** the `router` importmap entry loses client-side `path()`. Run
  `ux-router-migrate-app.py <app>` once its tree is clean.
- **zm** prod build fails at `cache:clear` with the same Doctrine warmer error (reported by the Mastheads-search session).
  Probably the `var/routes` problem above; not confirmed.
- **Dependency traps found while deploying (not caused by this work):**
  `pentiminax/ux-datatables` v1.2.0 was re-tagged upstream on 2026-10-19, so any lock pinned to commit `381fdc7` 404s on a
  fresh Docker build (fix: `composer update pentiminax/ux-datatables`, v1.2.1). Locks with `symfony/console` 8.2.x-dev `93f7168`
  and `symfony/messenger` `9ab8958` crash `messenger:consume` (`CommandInvocation` not found); fix: `composer update symfony/console`.
- **Not verified in a browser:** search-bundle, meili-bundle chat/instantsearch and folio-bundle pages on the migrated apps
  (their imports were changed identically to api-grid/tree, which were verified on tree-demo and packages).
- **rut:** folio's photo grid calls `path('survos_folio_row_show')` but the app has no such route. folio-bundle's route should carry
  `options: ['expose' => true]`.
- **ssai:** `assets/controllers/buttons_controller.js` calls `path('image_update')`, a route that does not exist (already broken
  before). `ImgProxyServiceTest` has 3 failing tests (survos/imgproxy-bundle 2.42.5 `flickrSize()` gets a string preset).
- **pressia:** still has old FOSJsRouting `Routing.generate` code in `assets/js/` (separate legacy mechanism).
- **Later cleanup in mono:** remove the deprecated `survos_js_twig.routing` config node; consider dropping pentiminax from pressia
  (grid-bundle/api-grid-bundle replace it); `survos_folio_row_show` expose option.

## Other sessions' uncommitted/unpushed work (asked 2026-10-26 to commit; none pushed without Tac's say-so)
harvest (23 dirty, branch `feat/vsda-yearbooks`, local `main` 8 ahead of origin), zm (26 dirty, `feat/home-last-sync`),
mastheads (9 dirty: composer.*, bundles.php, symfony.lock, icons, a migration), packages (20 dirty: Rector YAML to PHP,
no owner replied), fotostory (main 2 ahead, 1 dirty), ai-tools branch `fix/hog-small-image-crash` (pushed 2026-10-26, not merged),
mediary (2 dirty files from a third session). Sessions that did not reply: bags-retire-vaults, zm-cleanup, mediary-statebundle,
ink-publish-papers.
