import { test, expect } from '@playwright/test';

const BASE = process.env.STUDIO_URL || 'http://127.0.0.1:8080';

const open = async page => {
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(BASE);
  await expect(page.getByText(/Atlas connected/)).toBeVisible();
  await expect(page.locator('.rule-node').first()).toBeVisible({ timeout: 30000 });
  return errors;
};
const chapter = (page, name) => page.getByRole('button', { name: new RegExp(name) }).click();
const run = async (page, name = 'Run it') => {
  await page.getByRole('button', { name, exact: false }).click();
  await expect(page.getByRole('button', { name: /Running in Atlas/ })).toHaveCount(0, { timeout: 120000 });
  await expect(page.locator('[role="alert"]')).toHaveCount(0);
};
const noHorizontalScroll = async page => {
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);
  await page.setViewportSize({ width: 1440, height: 1000 });
};

test('① follows declared links from the entry points and reveals the walk on the map', async ({ page }) => {
  test.setTimeout(120000);
  const errors = await open(page);
  await expect(page.getByRole('heading', { level: 1 })).toContainText('right rules');
  await expect(page.getByRole('img', { name: 'Rule relationship map' })).toBeVisible();
  await run(page);
  const outcome = page.getByTestId('follow-outcome');
  await expect(outcome).toContainText('5 entry points');
  await expect(page.locator('.rule-node.lit')).toHaveCount(28, { timeout: 10000 });
  await expect(page.locator('.rule-node.entry.lit')).toHaveCount(5);

  await page.getByLabel('Maximum graph depth').fill('1');
  await run(page);
  await expect(page.locator('.rule-node.lit').first()).toBeVisible();
  expect(await page.locator('.rule-node.lit').count()).toBeLessThan(28);

  await page.getByText('Under the hood').click();
  const code = page.locator('.code-pane');
  await expect(code).toContainText('$graphLookup');
  await expect(code).toContainText('ISODate(');
  await expect(code).toContainText('entryPoint');
  await expect(code).not.toContainText('"$sort"');
  const waterfall = page.getByLabel('Stage latency');
  await expect(waterfall).toContainText('$match', { timeout: 30000 });
  await expect(waterfall).toContainText('index: rule_entry_points_by_domain_and_dates');
  await expect(waterfall).toContainText('index: rule_graph_by_id_and_dates');
  await expect(waterfall).toContainText('index lookups');
  await expect(waterfall).toContainText('Database:');
  await expect(waterfall).not.toContainText('COLLSCAN');
  await noHorizontalScroll(page);
  expect(errors).toEqual([]);
});

test('② search lands mid-graph for the OOPM question and marks the starting points', async ({ page }) => {
  test.setTimeout(150000);
  await open(page);
  await chapter(page, 'Find a starting point');
  await expect(page.getByLabel(/OOPM/)).toBeChecked();
  await run(page);
  const outcome = page.getByTestId('find-outcome');
  await expect(outcome).toContainText('3 starting points');
  await expect(outcome).toContainText('Family Out-of-Pocket Accumulator Tracking');
  await expect(outcome).toContainText('mid-graph');
  await expect(outcome.locator('.insight')).toContainText('not an entry point');
  await expect(page.locator('.rule-node.seed')).toHaveCount(3);
  await expect(page.locator('.rule-node.seed[data-rule="Family Out-of-Pocket Accumulator Tracking"]')).toBeVisible();
  await expect(page.locator('.map-head')).toContainText('2026-10-25');

  await page.getByText('Under the hood').click();
  await expect(page.locator('.query-context')).toContainText('out-of-pocket maximum');
  await expect(outcome.locator('.rank-move')).toHaveCount(3);
  await expect(outcome.locator('.rank-move').first()).toContainText(/hybrid #\d+ → reranked #1/);
  const waterfall = page.getByLabel('Stage latency');
  await expect(waterfall).toContainText('$rerank', { timeout: 60000 });
  await expect(waterfall).toContainText('index: aira_rules_lexical');
  await expect(waterfall).toContainText('index: autoEmbed_ruleData');
  await expect(waterfall).toContainText('index: rule_graph_by_id_and_dates');
  await expect(waterfall).toContainText('explained separately');
  await expect(waterfall.locator('tr.unmeasured')).toHaveCount(1);
  await expect(page.locator('.code-pane')).toContainText('$rankFusion');
  await expect(page.locator('.code-pane')).toContainText('$rerank');
  await expect(page.getByLabel('Retrieval profile')).toHaveValue('terminology_rrf');
});

test('③ the date slider changes which rule versions and links are in force', async ({ page }) => {
  test.setTimeout(90000);
  await open(page);
  await chapter(page, 'Travel in time');
  const outcome = page.getByTestId('time-outcome');
  await expect(outcome).toContainText('31 rules');
  await expect(outcome).toContainText('18 rules took effect since Sep 15');
  await expect(page.locator('.rule-node.is-new')).toHaveCount(18);

  await page.getByLabel('Claim date').fill('2');
  await expect(outcome).toContainText('13 rules');
  await expect(page.locator('.rule-node')).toHaveCount(13);
  const fee = page.getByLabel('Specialty dispensing fee cap versions');
  await expect(fee.locator('li.current')).toContainText('$100.00');
  await page.getByLabel('Claim date').fill('1');
  await expect(fee.locator('li.current')).toContainText('$125.00');
  const mac = page.getByLabel('MAC price limit versions');
  await expect(mac.locator('li.current')).toContainText('0 links');
  await page.getByLabel('Claim date').fill('0');
  await expect(mac.locator('li.current')).toContainText('not yet in force');
  await expect(fee.locator('li.current')).toContainText('$150.00');

  await page.getByText('Under the hood').click();
  const plan = page.getByLabel('Query plan');
  await expect(plan).toContainText('uses an index');
  await expect(plan).toContainText('rule_strategies_by_dates');
  await expect(plan).not.toContainText('COLLSCAN');
});

test('④ stored context is an exact-key lookup with a hit and a miss', async ({ page }) => {
  test.setTimeout(90000);
  await open(page);
  await chapter(page, 'Reuse what is known');
  await page.getByLabel('Claim to look up').selectOption('gen-rule-claim-tier-3-brand');
  await run(page, 'Look it up');
  const outcome = page.getByTestId('reuse-outcome');
  await expect(outcome).toContainText('Found');
  await expect(outcome).toContainText('12 rules');
  await expect(page.locator('.rule-node.lit')).toHaveCount(12);
  await expect(page.locator('.rule-node.seed')).toHaveCount(1);
  await page.getByText('Under the hood').click();
  await expect(page.locator('.code-pane')).toContainText('db.rule_strategies.findOne');
  const plan = page.getByLabel('Query plan');
  await expect(plan).toContainText('IXSCAN(ux_claim_ref)');
  await expect(plan).toContainText('Keys examined1');

  await page.getByLabel('Claim to look up').selectOption('gen-claim-0006-oop-max-reached');
  await run(page, 'Look it up');
  await expect(outcome).toContainText('Nothing stored');
  await expect(page.locator('.rule-node.lit')).toHaveCount(0);
});

test('a rule card shows every version and navigates links without leaving the map', async ({ page }) => {
  test.setTimeout(60000);
  await open(page);
  await page.locator('[data-rule="Maximum Allowable Cost (MAC) Price Limit"]').click();
  const card = page.getByRole('complementary', { name: 'Rule details' });
  await expect(card).toContainText('Maximum Allowable Cost (MAC) Price Limit');
  await expect(card.locator('.version-timeline li')).toHaveCount(2);
  await expect(card.locator('.version-timeline li.current')).toContainText('v3');
  await card.getByRole('button', { name: 'View document' }).click();
  await expect(card.locator('.doc-view')).toContainText('"relationships"');
  await card.getByRole('button', { name: 'MAC List Effective Version Selection' }).click();
  await expect(card.locator('h3')).toHaveText('MAC List Effective Version Selection');
  await card.getByRole('button', { name: 'Close rule details' }).click();
  await expect(card).toHaveCount(0);
});
