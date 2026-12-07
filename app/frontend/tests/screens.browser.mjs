import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { chromium } from 'playwright-core';

import {
  origin,
  fingerprint,
  record,
  hubID,
  hubItem,
  installFixtures,
} from './browser-fixtures.mjs';

test('five tabs, plan import/save, deep links, and revision pinning work in a browser', async (t) => {
  const browser = await chromium.launch(
    process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {},
  );
  t.after(() => browser.close());
  const context = await browser.newContext();
  await context.addInitScript(
    ({ fingerprint, origin }) => {
      if (location.origin === origin) {
        localStorage.setItem(
          'research-portfolio-plan-v1:' + fingerprint,
          JSON.stringify({ 2030: { stock: { quantity: 0, unit_price: 456 } } }),
        );
      }
    },
    { fingerprint, origin },
  );
  const errors = [];
  const page = await context.newPage();
  page.on('pageerror', (e) => errors.push(e.message));
  page.setDefaultTimeout(7000);
  const fixtures = await installFixtures(context);
  await page.goto(origin + '/dashboard/');
  const nav = page.getByRole('navigation', { name: 'Workspace sections' });
  assert.equal(await nav.getByRole('link').count(), 5);
  await page.getByRole('button', { name: 'List', exact: true }).click();
  await page.getByRole('link', { name: 'Configurations', exact: true }).click();
  await page.getByRole('textbox', { name: 'What do you want to monitor?' }).fill('Fixture series');
  await nav.getByRole('link', { name: 'Information Hub' }).click();
  await page.getByRole('link', { name: 'Review queue' }).click();
  await page.getByRole('heading', { name: 'Review queue' }).waitFor();
  await nav.getByRole('link', { name: 'Valuation Desk' }).click();
  await page.getByRole('link', { name: 'Evidence', exact: true }).last().click();
  await page.getByRole('button', { name: 'Link a saved source' }).click();
  await page.getByLabel('Information Hub source').selectOption(hubID);
  await page.getByRole('button', { name: 'Link revision', exact: true }).click();
  await page.getByText('Mixed evidence', { exact: false }).waitFor();
  await page.getByRole('button', { name: 'Unlink Synthetic source revision 3' }).click();
  await page.getByText('No saved reading linked yet.').waitFor();
  await nav.getByRole('link', { name: 'Trading Coach' }).click();
  await page.getByRole('button', { name: 'Rules & configuration' }).click();
  await page.getByRole('heading', { name: 'Your trading rules' }).waitFor();
  await nav.getByRole('link', { name: 'Portfolio' }).click();
  await page.getByRole('button', { name: 'Fixture UK equity', exact: true }).click();
  await page.getByText('Inspect original formulas').click();
  await page.getByText('=B11*C11/100').waitFor();
  await page.getByRole('button', { name: 'Close details' }).click();
  await page.getByRole('button', { name: 'Annual plan', exact: true }).click();
  await page.getByRole('button', { name: 'Load draft from this browser' }).click();
  assert.equal(
    await page.getByRole('spinbutton', { name: /planned units in 2030/ }).inputValue(),
    '0',
  );
  assert.equal(fixtures.saved.revision, 0);
  const downloadPending = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export draft' }).click();
  const downloaded = await downloadPending;
  const exported = JSON.parse(await readFile(await downloaded.path(), 'utf8'));
  assert.deepEqual(exported.draft, { 2030: { stock: { quantity: 0, unit_price: 456 } } });
  assert.equal(exported.fingerprint, fingerprint);
  await page.locator('input[type=file]').setInputFiles({
    name: 'mismatch.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify({ ...exported, fingerprint: 'd'.repeat(64) })),
  });
  await page
    .getByRole('alert')
    .filter({ hasText: /workbook fingerprint/ })
    .waitFor();
  await page.locator('input[type=file]').setInputFiles({
    name: 'valid.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(exported)),
  });
  await page
    .getByRole('status')
    .filter({ hasText: /Draft imported for review/ })
    .waitFor();
  await page.getByRole('spinbutton', { name: /planned units in 2030/ }).fill('35');
  await page.getByRole('spinbutton', { name: /expected unit price in 2030/ }).fill('456');
  await page.getByText('159.60', { exact: false }).waitFor();
  await page.getByRole('button', { name: 'Save draft', exact: true }).click();
  await page.getByText('Annual plan saved.').waitFor();
  assert.deepEqual(fixtures.saved.draft, { 2030: { stock: { quantity: 35, unit_price: 456 } } });
  await page.getByRole('button', { name: /2031/ }).click();
  await page.getByRole('button', { name: 'Overview', exact: true }).click();
  await page.getByRole('button', { name: 'Annual plan', exact: true }).click();
  await page.getByRole('heading', { name: '2031 annual plan' }).waitFor();
  await page.reload();
  await page.getByRole('button', { name: 'Annual plan', exact: true }).click();
  assert.equal(
    await page.getByRole('spinbutton', { name: /planned units in 2030/ }).inputValue(),
    '35',
  );
  await page.getByRole('button', { name: 'Source notes' }).click();
  await page.getByRole('heading', { name: 'Your original workbook' }).waitFor();
  assert.deepEqual(errors, []);
});

async function openFixtureBrowser(t, options = {}, fixtureOptions) {
  const browser = await chromium.launch(
    process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {},
  );
  t.after(() => browser.close());
  const context = await browser.newContext(options);
  await installFixtures(context, fixtureOptions);
  const page = await context.newPage();
  page.setDefaultTimeout(7000);
  return { browser, context, page };
}

async function settled(page) {
  await page.getByRole('button', { name: 'Workspace settings', exact: true }).waitFor();
  await page.waitForFunction(() => !document.querySelector('[aria-busy="true"]'));
  await page.evaluate(
    () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
  );
}

const billingPath = '/api/settings/agent-execution';

async function openBilling(page) {
  await page.getByRole('button', { name: 'Workspace settings', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Workspace settings' });
  return { dialog, checkbox: dialog.getByRole('checkbox', { name: 'Use API billing' }) };
}

test('workspace billing waits for confirmation and reopens with the saved mode across sections', async (t) => {
  const release = Promise.withResolvers();
  const { page } = await openFixtureBrowser(t, {}, { beforeBillingSave: () => release.promise });
  const methods = [];
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === billingPath) methods.push(request.method());
  });
  await page.goto(origin + '/dashboard/');
  assert.deepEqual(methods, []);
  const { dialog, checkbox } = await openBilling(page);
  await page.waitForSelector('.workspace-billing input:enabled');
  assert.equal(await checkbox.isChecked(), false);
  await checkbox.click();
  await dialog.getByText('Saving billing setting…').waitFor();
  assert.equal(await checkbox.isChecked(), false);
  assert.equal(await checkbox.isDisabled(), true);
  await page.keyboard.press('Escape');
  await openBilling(page);
  await dialog.getByText('Loading billing setting…').waitFor();
  assert.equal(await checkbox.evaluate((input) => input.indeterminate), true);
  release.resolve();
  await page.waitForSelector('.workspace-billing input:enabled');
  assert.equal(await checkbox.isChecked(), true);
  assert.deepEqual(methods, ['GET', 'PUT', 'GET']);
  await dialog.getByRole('button', { name: 'Close settings' }).click();
  await page
    .getByRole('navigation', { name: 'Workspace sections' })
    .getByRole('link', { name: 'Portfolio' })
    .click();
  const next = await openBilling(page);
  await page.waitForSelector('.workspace-billing input:enabled');
  assert.equal(await next.checkbox.isChecked(), true);
  await next.checkbox.click();
  await next.dialog.getByText('Saved. New jobs use the Codex allowance.').waitFor();
  assert.equal(await next.checkbox.isChecked(), false);
  await next.checkbox.click();
  await next.dialog.getByText('Saved. New jobs use API billing.').waitFor();
  assert.equal(await next.checkbox.isChecked(), true);
});

test('workspace billing recovers from read failures, conflicts and an unconfirmed save by reloading', async (t) => {
  const { page } = await openFixtureBrowser(t);
  await page.route(origin + billingPath, (route) => route.abort(), { times: 1 });
  await page.goto(origin + '/hub/');
  const { dialog, checkbox } = await openBilling(page);
  const reload = dialog.getByRole('button', { name: 'Reload billing setting' });
  await dialog.getByText('Could not load the workspace billing setting.').waitFor();
  assert.equal(await checkbox.isDisabled(), true);
  await reload.click();
  await page.waitForSelector('.workspace-billing input:enabled');
  assert.equal(await checkbox.isChecked(), false);
  // A second session writes after this dialog read the original revision.
  const external = await page.evaluate(async (path) => {
    const response = await fetch(path, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ use_api: true, expected_revision: 0 }),
    });
    return response.ok;
  }, billingPath);
  assert.equal(external, true);
  await checkbox.click();
  await dialog.getByRole('alert').filter({ hasText: 'changed in another session' }).waitFor();
  assert.equal(await checkbox.isDisabled(), true);
  await reload.click();
  await page.waitForSelector('.workspace-billing input:enabled');
  assert.equal(await checkbox.isChecked(), true);
  await page.route(origin + billingPath, (route) => route.abort(), { times: 1 });
  await checkbox.click();
  await dialog.getByRole('alert').filter({ hasText: 'Could not confirm' }).waitFor();
  assert.equal(await checkbox.evaluate((input) => input.indeterminate), true);
  await reload.click();
  await page.waitForSelector('.workspace-billing input:enabled');
  assert.equal(await checkbox.isChecked(), true);
});

async function assertFits(page, description, dialog) {
  const dimensions = await page.evaluate((selector) => {
    const element = selector ? document.querySelector(selector) : document.documentElement;
    const rect = element.getBoundingClientRect();
    return {
      viewport: innerWidth,
      pageWidth: document.documentElement.scrollWidth,
      width: element.clientWidth,
      content: element.scrollWidth,
      left: rect.left,
      right: rect.right,
      top: rect.top,
      bottom: rect.bottom,
      height: innerHeight,
    };
  }, dialog || null);
  assert.ok(
    dimensions.pageWidth <= dimensions.viewport + 1,
    `${description}: page overflows ${JSON.stringify(dimensions)}`,
  );
  if (dialog) {
    assert.ok(
      dimensions.left >= -1 && dimensions.right <= dimensions.viewport + 1,
      `${description}: dialog outside viewport`,
    );
    assert.ok(
      dimensions.top >= -1 && dimensions.bottom <= dimensions.height + 1,
      `${description}: dialog exceeds viewport height`,
    );
    assert.ok(
      dimensions.content <= dimensions.width + 1,
      `${description}: dialog content overflows horizontally`,
    );
  }
}

async function assertDarkSurfaces(page, selector, description) {
  const colors = await page.locator(selector).evaluateAll((elements) => {
    const luminance = (color) => {
      const values = color.match(/[\d.]+/g)?.map(Number);
      if (!values || (values.length === 4 && values[3] === 0)) return null;
      return (values[0] * 0.2126 + values[1] * 0.7152 + values[2] * 0.0722) / 255;
    };
    return elements
      .filter((element) => element.getClientRects().length)
      .map((element) => {
        let parent = element;
        let value = null;
        while (parent && value == null) {
          value = luminance(getComputedStyle(parent).backgroundColor);
          parent = parent.parentElement;
        }
        return { element: element.tagName + '.' + element.className, brightness: value };
      });
  });
  assert.ok(colors.length, `${description}: expected representative surfaces`);
  for (const color of colors) {
    assert.ok(
      color.brightness != null && color.brightness < 0.45,
      `${description}: bright surface ${JSON.stringify(color)}`,
    );
  }
}

async function screenshot(page, name) {
  if (process.env.SCREENSHOT_DIR)
    await page.screenshot({
      path: process.env.SCREENSHOT_DIR + '/' + name + '.png',
      fullPage: true,
      animations: 'disabled',
    });
}

async function chooseAppearance(page, value) {
  await page.getByRole('button', { name: 'Workspace settings', exact: true }).click();
  await page.getByLabel('Appearance', { exact: true }).selectOption(value);
  await page.waitForFunction((theme) => document.documentElement.dataset.theme === theme, value);
  await assertFits(page, `Settings in ${value} mode`, 'dialog[open]');
  if (value === 'dark')
    await assertDarkSurfaces(page, 'dialog[open], dialog[open] select', 'Settings');
  await page.getByRole('button', { name: 'Close settings', exact: true }).click();
}

test('all sections and their controls fit phone, tablet and desktop viewports in both themes', async (t) => {
  const { context, page } = await openFixtureBrowser(t);
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const routes = [
    '/dashboard/',
    '/dashboard/configurations',
    '/hub/',
    '/valuation/',
    '/portfolio/',
    '/trading/',
  ];
  for (const [width, height] of [
    [320, 844],
    [390, 844],
    [768, 1024],
    [820, 1180],
    [1024, 768],
    [844, 390],
    [1440, 1024],
  ]) {
    await page.setViewportSize({ width, height });
    for (const path of routes) {
      await page.goto(origin + path);
      await settled(page);
      const nav = page.getByRole('navigation', { name: 'Workspace sections' });
      assert.equal(await nav.getByRole('link').count(), 5);
      const activeLink = await nav.locator('[aria-current=page]').boundingBox();
      const navigationBounds = await nav.boundingBox();
      assert.ok(
        activeLink &&
          navigationBounds &&
          activeLink.x >= navigationBounds.x - 1 &&
          activeLink.x + activeLink.width <= navigationBounds.x + navigationBounds.width + 1,
        `${path}: active section is visible at ${width}px`,
      );
      const settings = await page
        .getByRole('button', { name: 'Workspace settings', exact: true })
        .boundingBox();
      assert.ok(
        settings && settings.x >= 0 && settings.x + settings.width <= width + 1,
        `${path} settings remains visible at ${width}px`,
      );
      for (const theme of ['light', 'dark']) {
        await chooseAppearance(page, theme);
        await assertFits(page, `${path} ${width}px ${theme}`);
        const scheme = await page
          .locator('html')
          .evaluate((el) => getComputedStyle(el).colorScheme);
        assert.ok(scheme.includes(theme), `${path}: native controls use ${theme} scheme`);
        if (theme === 'dark') {
          const selectors = {
            '/dashboard/': 'body, .board, .card, .side-panel',
            '/dashboard/configurations': 'body, .config-panel, .source-view, textarea, input',
            '/hub/': 'body, .source-card, .search-wrap',
            '/valuation/': 'body, .card, .summary-card',
            '/portfolio/': 'body, .panel, .metric-card, .search, .holdings-table td',
            '/trading/': 'body, .panel, .metric, .coach-card',
          };
          await assertDarkSurfaces(page, selectors[path], path);
        }
        if (width === 390 || width === 820) {
          await screenshot(
            page,
            path.split('/').filter(Boolean).join('-') +
              (width === 390 ? '-phone-' : '-tablet-') +
              theme,
          );
        }
      }
      if (path === '/hub/') {
        if (await page.getByRole('button', { name: 'Open navigation', exact: true }).isVisible()) {
          await page.getByRole('button', { name: 'Open navigation', exact: true }).click();
        }
        await page.getByRole('button', { name: 'Add source', exact: true }).click();
        await page.getByRole('dialog').waitFor();
        await assertFits(page, `Hub add source ${width}px`, 'dialog[open]');
        await assertDarkSurfaces(
          page,
          'dialog[open], dialog[open] input, dialog[open] textarea',
          'Hub capture form',
        );
        await page.keyboard.press('Escape');
      } else if (path === '/valuation/') {
        await page.getByRole('button', { name: 'New estimation', exact: true }).click();
        await assertFits(page, `Valuation request ${width}px`, 'dialog[open]');
        await assertDarkSurfaces(
          page,
          'dialog[open], dialog[open] input',
          'Valuation request form',
        );
        await page.getByRole('textbox', { name: 'Ticker symbol', exact: true }).fill('TEST');
        await page.keyboard.press('Escape');
      } else if (path === '/portfolio/') {
        await page.getByRole('button', { name: 'Fixture UK equity', exact: true }).click();
        await assertFits(page, `Portfolio details ${width}px`, 'dialog[open]');
        await assertDarkSurfaces(page, 'dialog[open]', 'Portfolio details');
        await page.getByRole('button', { name: 'Close details', exact: true }).click();
        await page.getByRole('button', { name: 'Annual plan', exact: true }).click();
        await page.getByRole('spinbutton', { name: /planned units in 2030/ }).waitFor();
        await assertFits(page, `Portfolio annual plan ${width}px`);
        await assertDarkSurfaces(
          page,
          '.panel, .metric-card, .plan-table td, input',
          'Portfolio annual plan',
        );
        if (width === 390 || width === 820)
          await screenshot(page, 'portfolio-plan-' + width + '-dark');
      } else if (path === '/trading/') {
        await page.getByRole('button', { name: 'New trade setup', exact: true }).click();
        await assertFits(page, `Trade editor ${width}px`, 'dialog[open]');
        await assertDarkSurfaces(
          page,
          'dialog[open], dialog[open] input, dialog[open] textarea',
          'Trade editor',
        );
        if (width === 390 || width === 820)
          await screenshot(page, 'trade-editor-' + width + '-dark');
        await page.getByRole('button', { name: 'Close trade editor', exact: true }).click();
        await page.getByRole('button', { name: 'Rules & configuration', exact: true }).click();
        await page.getByRole('heading', { name: 'Your trading rules', exact: true }).waitFor();
        await assertFits(page, `Trading rules ${width}px`);
        await assertDarkSurfaces(page, '.panel, input, textarea', 'Trading rules');
      }
    }
  }
  await context.close();
  assert.deepEqual(errors, []);
});

test('appearance follows the device and saves an explicit preference across sections, reloads and tabs', async (t) => {
  const { context, page } = await openFixtureBrowser(t, {
    colorScheme: 'dark',
    viewport: { width: 390, height: 844 },
  });
  await page.goto(origin + '/dashboard/');
  await settled(page);
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
  await page.getByRole('button', { name: 'Workspace settings', exact: true }).click();
  assert.equal(await page.getByLabel('Appearance', { exact: true }).inputValue(), 'system');
  await page.getByLabel('Appearance', { exact: true }).selectOption('light');
  await page.keyboard.press('Escape');
  assert.equal(
    await page
      .getByRole('button', { name: 'Workspace settings', exact: true })
      .evaluate((el) => el === document.activeElement),
    true,
  );
  await page
    .getByRole('navigation', { name: 'Workspace sections' })
    .getByRole('link', { name: 'Trading Coach', exact: true })
    .click();
  await settled(page);
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
  await page.reload();
  await settled(page);
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
  await page.getByRole('button', { name: 'Workspace settings', exact: true }).click();
  assert.equal(await page.getByLabel('Appearance', { exact: true }).inputValue(), 'light');
  await page.getByLabel('Appearance', { exact: true }).selectOption('system');
  await page.waitForFunction(() => document.documentElement.dataset.theme === 'dark');
  await page.emulateMedia({ colorScheme: 'light' });
  await page.waitForFunction(() => document.documentElement.dataset.theme === 'light');
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.waitForFunction(() => document.documentElement.dataset.theme === 'dark');
  await page.getByRole('button', { name: 'Close settings', exact: true }).click();
  const other = await context.newPage();
  await other.goto(origin + '/hub/');
  await settled(other);
  await chooseAppearance(other, 'light');
  await page.waitForFunction(() => document.documentElement.dataset.theme === 'light');
  await page.getByRole('button', { name: 'Workspace settings', exact: true }).click();
  assert.equal(await page.getByLabel('Appearance', { exact: true }).inputValue(), 'light');
});

test('appearance remains usable when browser storage is unavailable', async (t) => {
  const { context, page } = await openFixtureBrowser(t, { colorScheme: 'dark' });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await context.addInitScript(() => {
    for (const method of ['getItem', 'setItem']) {
      const original = Storage.prototype[method];
      Storage.prototype[method] = function (key, ...args) {
        if (key === 'research-workspace-theme')
          throw new DOMException('Storage disabled', 'SecurityError');
        return original.call(this, key, ...args);
      };
    }
  });
  await page.goto(origin + '/dashboard/');
  await settled(page);
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
  await chooseAppearance(page, 'light');
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
  await page.reload();
  await settled(page);
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
  assert.deepEqual(errors, []);
});
