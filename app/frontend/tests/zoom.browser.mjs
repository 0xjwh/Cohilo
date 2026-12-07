import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { chromium } from 'playwright-core';
import { installFixtures, origin } from './browser-fixtures.mjs';

// Chrome's own settings API changes page zoom, as Ctrl/Cmd +/- does. CSS zoom and
// Emulation.setPageScaleFactor only simulate different behavior and miss reflow.
async function setBrowserZoom(settings, page, factor) {
  await settings.evaluate(async (zoom) => {
    await new Promise((resolve) => chrome.settingsPrivate.setDefaultZoom(zoom, resolve));
  }, factor);
  await page.bringToFront();
  if (page.url().startsWith(origin))
    await page.waitForFunction((zoom) => Math.abs(innerWidth - 1280 / zoom) <= 1, factor);
}

async function settled(page) {
  await page.getByRole('button', { name: 'Workspace settings', exact: true }).waitFor();
  await page.waitForFunction(() => !document.querySelector('[aria-busy="true"]'));
}

async function reachable(locator, description) {
  await locator.scrollIntoViewIfNeeded();
  try {
    await locator.click({ trial: true, timeout: 1500 });
  } catch (error) {
    throw new Error(description + ': ' + error.message);
  }
  const clipped = await locator.evaluate((element) => {
    const rect = element.getBoundingClientRect();
    const failures = [];
    for (let parent = element.parentElement; parent; parent = parent.parentElement) {
      const css = getComputedStyle(parent);
      const box = parent.getBoundingClientRect();
      if (
        ['hidden', 'clip'].includes(css.overflowY) &&
        (rect.bottom > box.bottom + 2 || rect.top < box.top - 2)
      ) {
        failures.push(parent.tagName + '#' + parent.id + '.' + parent.className);
      }
    }
    return failures;
  });
  assert.deepEqual(clipped, [], description + ': clipped by a non-scrollable ancestor');
}

async function screenshot(page, label) {
  if (!process.env.SCREENSHOT_DIR) return;
  // Playwright's clip is in CSS pixels; Chrome page zoom needs the complete
  // physical viewport captured without a clip to avoid a misleading crop.
  const cdp = await page.context().newCDPSession(page);
  try {
    const image = await cdp.send('Page.captureScreenshot', {
      format: 'png',
      captureBeyondViewport: false,
    });
    await writeFile(
      join(process.env.SCREENSHOT_DIR, label + '.png'),
      Buffer.from(image.data, 'base64'),
    );
  } finally {
    await cdp.detach();
  }
}

test('Chrome page zoom preserves readable content and reachable controls from 100% to 500%', async (t) => {
  const profile = await mkdtemp(join(tmpdir(), 'workspace-page-zoom-'));
  const context = await chromium.launchPersistentContext(profile, {
    // Full Chromium exposes the settings page needed for real browser zoom;
    // Playwright's default headless shell does not include that browser UI.
    ...(process.env.CHROMIUM_PATH
      ? { executablePath: process.env.CHROMIUM_PATH }
      : { channel: 'chromium' }),
    viewport: null,
    args: ['--window-size=1280,887'],
  });
  t.after(async () => {
    await context.close();
    await rm(profile, { recursive: true, force: true });
  });
  const settings = context.pages()[0];
  await settings.goto('chrome://settings/appearance');
  await installFixtures(context);
  const page = await context.newPage();
  page.setDefaultTimeout(2500);
  const failures = [];
  const check = async (name, action) => {
    try {
      await action();
    } catch (error) {
      failures.push(name + ': ' + error.message.split('\n')[0]);
      t.diagnostic(failures.at(-1));
    }
  };
  await setBrowserZoom(settings, page, 1);
  await page.goto(origin + '/dashboard/');
  await settled(page);
  assert.equal(
    await page.getByRole('button', { name: 'Canvas', exact: true }).getAttribute('aria-pressed'),
    'true',
  );
  await setBrowserZoom(settings, page, 4);
  await check('live zoom selects a readable board layout', async () => {
    await page.waitForFunction(
      () => document.querySelector('#view-list').getAttribute('aria-pressed') === 'true',
    );
    await reachable(
      page.getByRole('button', { name: 'Source details', exact: true }),
      'zoomed monitor details',
    );
    const title = await page
      .locator('.card h3')
      .evaluate((element) => ({ content: element.scrollWidth, width: element.clientWidth }));
    assert.ok(title.content <= title.width + 1, 'Monitor title is readable in the mobile list');
  });
  await page.getByRole('button', { name: 'Canvas', exact: true }).click();
  await setBrowserZoom(settings, page, 1);
  await setBrowserZoom(settings, page, 4);
  assert.equal(
    await page.getByRole('button', { name: 'Canvas', exact: true }).getAttribute('aria-pressed'),
    'true',
    'Explicit canvas choice survives zoom',
  );
  await page.getByRole('button', { name: 'List', exact: true }).click();
  await setBrowserZoom(settings, page, 1);
  assert.equal(
    await page.getByRole('button', { name: 'List', exact: true }).getAttribute('aria-pressed'),
    'true',
    'Explicit list choice survives zoom',
  );
  for (const path of ['/portfolio/', '/trading/']) {
    await setBrowserZoom(settings, page, 1);
    await page.goto(origin + path);
    await settled(page);
    await setBrowserZoom(settings, page, 4);
    await check('active section stays visible after live zoom: ' + path, async () => {
      await page.waitForFunction(() => {
        const nav = document.querySelector('.workspace-switcher').getBoundingClientRect();
        const active = document
          .querySelector('.workspace-switcher [aria-current]')
          .getBoundingClientRect();
        return active.left >= nav.left - 1 && active.right <= nav.right + 1;
      });
    });
  }
  const factors = process.env.ZOOM_FACTORS
    ? process.env.ZOOM_FACTORS.split(',').map(Number)
    : [1, 1.25, 1.5, 2, 2.5, 3, 4, 5];
  for (const factor of factors) {
    await setBrowserZoom(settings, page, factor);
    for (const path of [
      '/dashboard/',
      '/dashboard/configurations',
      '/hub/',
      '/valuation/',
      '/portfolio/',
      '/trading/',
    ]) {
      const label = Math.round(factor * 100) + '% ' + path;
      await page.goto(origin + path);
      await settled(page);
      const dimensions = await page.evaluate(() => ({
        width: innerWidth,
        height: innerHeight,
        dpr: devicePixelRatio,
        scale: visualViewport.scale,
        scrollWidth: document.documentElement.scrollWidth,
      }));
      assert.ok(
        Math.abs(dimensions.width - 1280 / factor) <= 1,
        'Real page zoom changes CSS viewport: ' + JSON.stringify(dimensions),
      );
      assert.ok(Math.abs(dimensions.dpr - factor) < 0.02, 'Real page zoom changes DPR');
      assert.equal(dimensions.scale, 1, 'No pinch magnification');
      await check(label + ' page width', async () =>
        assert.ok(dimensions.scrollWidth <= dimensions.width + 1, JSON.stringify(dimensions)),
      );
      await check(label + ' settings', async () => {
        await page.getByRole('button', { name: 'Workspace settings', exact: true }).click();
        await reachable(page.getByLabel('Appearance', { exact: true }), label + ' Appearance');
        await page.getByLabel('Appearance', { exact: true }).selectOption('dark');
        await reachable(
          page.getByRole('checkbox', { name: 'Use API billing' }),
          label + ' billing',
        );
        await reachable(
          page.getByRole('button', { name: 'Close settings', exact: true }),
          label + ' settings close',
        );
        await page.getByRole('button', { name: 'Close settings', exact: true }).click();
      });
      await page.keyboard.press('Escape');
      if (path === '/dashboard/') {
        await check(label + ' list card', async () => {
          await page.getByRole('button', { name: 'List', exact: true }).click();
          await reachable(
            page.getByRole('button', { name: 'Source details', exact: true }),
            label + ' card source details',
          );
          await reachable(
            page.getByRole('button', { name: 'Value history', exact: true }),
            label + ' card value history',
          );
          await reachable(
            page.getByRole('button', { name: 'Refresh', exact: true }),
            label + ' card refresh',
          );
        });
        await check(label + ' canvas card', async () => {
          await page.getByRole('button', { name: 'Canvas', exact: true }).click();
          await reachable(
            page.getByRole('button', { name: 'Source details', exact: true }),
            label + ' canvas source details',
          );
          await reachable(
            page.getByRole('button', { name: 'Value history', exact: true }),
            label + ' canvas value history',
          );
          await reachable(
            page.getByRole('button', { name: 'Refresh', exact: true }),
            label + ' canvas refresh',
          );
        });
        await screenshot(page, 'zoom-' + factor * 100 + '-dashboard-canvas');
      } else if (path === '/dashboard/configurations') {
        await check(label + ' configuration editor', async () => {
          await page.getByRole('button', { name: 'Edit configuration', exact: true }).click();
          const fields = page.locator('#editor input:not([type=hidden]), #editor textarea');
          for (const field of await fields.all())
            if (await field.isVisible()) await reachable(field, label + ' configuration field');
          await reachable(
            page.getByRole('button', { name: 'Validate and save', exact: true }),
            label + ' configuration save',
          );
        });
        await screenshot(page, 'zoom-' + factor * 100 + '-configuration-dialog');
      } else if (path === '/hub/') {
        await check(label + ' navigation', async () => {
          const menu = page.getByRole('button', { name: 'Open navigation', exact: true });
          if (await menu.isVisible()) await menu.click();
          await reachable(
            page.getByRole('link', { name: 'Browse tags', exact: true }),
            label + ' tags',
          );
          await reachable(
            page.getByRole('button', { name: 'Add source', exact: true }),
            label + ' add source',
          );
        });
        await screenshot(page, 'zoom-' + factor * 100 + '-hub-navigation');
      } else if (path === '/valuation/') {
        await check(label + ' history drawer', async () => {
          const menu = page.getByRole('button', { name: 'Show estimation history', exact: true });
          if (await menu.isVisible()) await menu.click();
          await reachable(page.locator('#history a').first(), label + ' first saved run');
          await reachable(
            page.getByRole('searchbox', {
              name: 'Filter saved research by ticker, company or run',
              exact: true,
            }),
            label + ' history search',
          );
        });
        await screenshot(page, 'zoom-' + factor * 100 + '-valuation-history');
      } else if (path === '/portfolio/') {
        await check(label + ' portfolio table', async () => {
          await reachable(
            page.getByRole('button', { name: 'Fixture UK equity', exact: true }),
            label + ' asset details',
          );
          await page.getByRole('button', { name: 'Annual plan', exact: true }).click();
          await reachable(
            page.getByRole('spinbutton', { name: /planned units in 2030/ }),
            label + ' units',
          );
          await reachable(
            page.getByRole('spinbutton', { name: /expected unit price in 2030/ }),
            label + ' price',
          );
        });
        await screenshot(page, 'zoom-' + factor * 100 + '-portfolio-plan');
      } else if (path === '/trading/') {
        await check(label + ' trade form', async () => {
          await page.getByRole('button', { name: 'New trade setup', exact: true }).click();
          const fields = page.locator(
            '#trade-dialog input:not([type=hidden]), #trade-dialog textarea',
          );
          for (const field of await fields.all())
            if (await field.isVisible()) await reachable(field, label + ' trade field');
          await reachable(
            page.getByRole('button', { name: 'Save trade', exact: true }),
            label + ' trade save',
          );
        });
        await screenshot(page, 'zoom-' + factor * 100 + '-trade-dialog');
      }
      await page.keyboard.press('Escape');
    }
  }
  assert.deepEqual(failures, []);
});
