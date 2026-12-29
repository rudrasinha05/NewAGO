import { expect, test, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const WORKSPACE_LABELS = [
  /1\. Control Center & 3D Brain/i,
  /2\. Projects & Pipeline/i,
  /3\. Board & Governance/i,
  /4\. Workforce & Hierarchy/i,
  /5\. Brain Skills & Memory/i,
  /6\. AI Models & Sandbox/i,
  /7\. Economics, Twin & Calendar/i,
  /8\. Chat, Reports & API/i,
];

function attachErrorCollectors(page: Page) {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];

  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      const text = msg.text();
      const locUrl = msg.location().url ?? '';
      // Ignore benign WebGL context warnings in headless software environments without GPU
      if (/webgl/i.test(text) && /could not create|not supported|context lost/i.test(text)) {
        return;
      }
      // Ignore expected offline backend API probe when running standalone frontend server
      if (locUrl.startsWith('http://127.0.0.1:8000/') && /ERR_CONNECTION_REFUSED/i.test(text)) {
        return;
      }
      // Ignore missing browser favicon request
      if (locUrl.endsWith('/favicon.ico') && /404/.test(text)) {
        return;
      }
      consoleErrors.push(`${text}${locUrl ? ` (${locUrl})` : ''}`);
    }
  });
  page.on('pageerror', (err) => {
    pageErrors.push(err.message);
  });

  return { consoleErrors, pageErrors };
}

async function navigateToWorkspace(page: Page, label: RegExp) {
  const menuButton = page.getByRole('button', { name: /Open navigation menu/i });
  if (await menuButton.isVisible()) {
    await menuButton.click();
    const drawer = page.getByRole('complementary', {
      name: /Mobile workspace navigation/i,
    });
    await expect(drawer).toBeVisible();
    await drawer.getByRole('button', { name: label }).click();
  } else {
    const sidebar = page.getByRole('complementary', {
      name: /AGO Console Workspaces/i,
    });
    await sidebar.getByRole('button', { name: label }).click();
  }
  await expect(page.getByRole('heading', { name: label })).toBeVisible();
}

test.describe('AGO Founder Executive Console', () => {
  test('renders all 8 workspaces cleanly with 0 console/page errors and toggles theme', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await page.goto('/');

    await expect(
      page.getByRole('heading', { name: WORKSPACE_LABELS[0]! })
    ).toBeVisible();

    for (const label of WORKSPACE_LABELS.slice(1)) {
      await navigateToWorkspace(page, label);
    }

    // Navigate back to Control Center and verify light/dark theme toggle
    await navigateToWorkspace(page, WORKSPACE_LABELS[0]!);
    await page.getByRole('button', { name: /Switch to light theme/i }).click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
    await page.getByRole('button', { name: /Switch to dark theme/i }).click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('renders interactive Company Brain 3D/2D fallback canvas and switches nodes (VIS-001, VIS-008, ACC-48)', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await page.goto('/');

    await expect(
      page.getByRole('heading', { name: /1\. Control Center & 3D Brain/i })
    ).toBeVisible();

    // Switch to 2D Canvas fallback (VIS-008) for deterministic canvas verification without GPU
    await page.getByRole('button', { name: '2D Fallback' }).click();
    await expect(
      page.getByText(/2D Canvas Fallback \(VIS-008\)/i)
    ).toBeVisible();

    const canvas = page.getByLabel(/Interactive 2D Company Brain hierarchy fallback canvas/i);
    await expect(canvas).toBeVisible();
    const box = await canvas.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.width).toBeGreaterThan(200);
    expect(box!.height).toBeGreaterThan(200);

    // Switch selected node via keyboard-accessible node selector
    const nodeButton = page.locator('#panel-company-brain button').filter({ hasText: /FORGE/i }).first();
    await expect(nodeButton).toBeVisible();
    await nodeButton.click();

    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText(/FORGE/i).first()).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();

    // Switch to another node and confirm inspector updates
    const otherNodeBtn = page
      .locator('#panel-company-brain button')
      .filter({ hasText: /FOUNDER|CEO|ATLAS|VERA|NOVA/i })
      .first();
    await expect(otherNodeBtn).toBeVisible();
    const otherNodeText = (await otherNodeBtn.textContent()) ?? '';
    await otherNodeBtn.click();
    await expect(dialog).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();

    const firstToken = otherNodeText.trim().split(/[\s\[]+/)[0];
    if (firstToken) {
      await expect(page.locator('#panel-company-brain')).toContainText(firstToken);
    }

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('verifies red active-task state, project title labels, and durable counted employee event modal (VIS-002, VIS-003, VIS-004, VIS-009)', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await page.goto('/');

    // Toggle persisted run on/off and verify red active-task badge updates (VIS-002 / VIS-003)
    const toggleBtn = page.getByRole('button', {
      name: /Complete Persisted Run|Start Persisted Run/i,
    });
    const beforeLabel = (await toggleBtn.textContent()) ?? '';
    const beforeRunningBadge = await page
      .getByText(/Persisted Running Nodes:\s*\d+/i)
      .textContent();
    await toggleBtn.click();

    const afterLabel = (await toggleBtn.textContent()) ?? '';
    expect(afterLabel).not.toEqual(beforeLabel);
    const afterRunningBadge = await page
      .getByText(/Persisted Running Nodes:\s*\d+/i)
      .textContent();
    expect(afterRunningBadge).not.toEqual(beforeRunningBadge);

    // Ensure persisted run is active to verify red active-task state and project label
    if (/Start Persisted Run/i.test(afterLabel)) {
      await toggleBtn.click();
    }
    await expect(
      page.getByText(/Persisted Running Nodes:\s*[1-9]\d*/i)
    ).toBeVisible();

    // Verify project title label appears in node selector / inspector (VIS-004)
    await expect(
      page.locator('#panel-company-brain').getByText(/Project:\s*\S+/i).first()
    ).toBeVisible();

    // Open FORGE durable event modal (VIS-009 / VIS-010 / VIS-011)
    await page.locator('#panel-company-brain button').filter({ hasText: /FORGE/i }).first().click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();

    const lifetimeText = await dialog.getByText(/Lifetime Events:\s*\d+/i).textContent();
    const unreadText = await dialog.getByText(/Unread:\s*\d+/i).textContent();
    expect(lifetimeText).toMatch(/Lifetime Events:\s*\d+/i);
    expect(unreadText).toMatch(/Unread:\s*\d+/i);

    const lifetimeBefore = Number(lifetimeText?.match(/\d+/)?.[0] ?? '0');

    // Acknowledge unread events if present and verify lifetime count is preserved
    const ackBtn = dialog.getByRole('button', { name: /Acknowledge \d+ Unread/i });
    if ((await ackBtn.count()) > 0 && (await ackBtn.isEnabled())) {
      await ackBtn.click();
      await expect(dialog.getByText(/Unread:\s*0/i)).toBeVisible();
      await expect(dialog.getByText(new RegExp(`Lifetime Events:\\s*${lifetimeBefore}`))).toBeVisible();
    }

    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test('passes responsive layout and WCAG 2.1 AA axe audit (0 critical/serious violations)', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorCollectors(page);
    await page.goto('/');

    // Wait for main heading & render stability
    await expect(
      page.getByRole('heading', { name: /1\. Control Center & 3D Brain/i })
    ).toBeVisible();

    // Check deterministic 2D canvas fallback for axe consistency
    await page.getByRole('button', { name: '2D Fallback' }).click();
    await expect(
      page.getByText(/2D Canvas Fallback \(VIS-008\)/i)
    ).toBeVisible();

    // Run axe WCAG 2.1 AA audit
    const axeResults = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa'])
      .analyze();

    const criticalOrSerious = axeResults.violations.filter(
      (v) => v.impact === 'critical' || v.impact === 'serious'
    );

    expect(
      criticalOrSerious,
      `Found critical/serious axe violations:\n${JSON.stringify(
        criticalOrSerious.map((v) => ({
          id: v.id,
          impact: v.impact,
          help: v.help,
          nodes: v.nodes.map((n) => n.target),
        })),
        null,
        2
      )}`
    ).toEqual([]);

    // Basic responsive sanity: body width does not wildly exceed viewport width
    const layoutMetrics = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }));
    expect(layoutMetrics.scrollWidth).toBeLessThanOrEqual(layoutMetrics.clientWidth + 2);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
