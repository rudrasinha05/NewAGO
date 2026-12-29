import { expect, test, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const API_BASE = 'http://127.0.0.1:8000';
const TENANT_ID = 'pw-live-tenant';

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

function attachStrictErrorCollectors(page: Page) {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  const requestFailures: string[] = [];

  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      const text = msg.text();
      const locUrl = msg.location().url ?? '';
      // Ignore missing browser favicon request (static asset only)
      if (locUrl.endsWith('/favicon.ico') && /404/.test(text)) {
        return;
      }
      // Strictly fail on ANY other console error including ERR_CONNECTION_REFUSED and backend errors
      consoleErrors.push(`${text}${locUrl ? ` (${locUrl})` : ''}`);
    }
  });
  page.on('pageerror', (err) => {
    pageErrors.push(err.message);
  });
  page.on('requestfailed', (req) => {
    const failureText = req.failure()?.errorText ?? 'unknown failure';
    requestFailures.push(`${req.method()} ${req.url()} -> ${failureText}`);
  });

  return { consoleErrors, pageErrors, requestFailures };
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

async function waitForLiveBackendHydration(page: Page) {
  await expect(
    page.getByRole('heading', { name: WORKSPACE_LABELS[0]! })
  ).toBeVisible();
  await page.waitForLoadState('networkidle');
  // Backend offline banner must NOT appear when live backend is running
  await expect(page.getByTestId('backend-offline-banner')).toBeHidden();
  await expect(page.getByText(/Backend offline/i)).toHaveCount(0);
}

async function readMetricValue(page: Page, labelText: string): Promise<string> {
  const card = page.locator('[aria-label="Executive Control Center telemetry"] > div').filter({
    hasText: labelText,
  });
  await expect(card).toBeVisible();
  // Metric value is rendered inside the card after the label
  const text = (await card.textContent()) ?? '';
  const match = text.match(new RegExp(`${labelText}\\s*(\\d+)`, 'i'));
  if (!match) {
    throw new Error(`Could not parse numeric metric value for "${labelText}" from "${text}"`);
  }
  return match[1]!;
}

test.describe('AGO Founder Executive Console (Live PostgreSQL)', () => {
  test('renders all 8 workspaces cleanly with live backend and 0 console/page/network errors', async ({
    page,
  }) => {
    const { consoleErrors, pageErrors, requestFailures } = attachStrictErrorCollectors(page);
    await page.goto('/');
    await waitForLiveBackendHydration(page);

    for (const label of WORKSPACE_LABELS.slice(1)) {
      await navigateToWorkspace(page, label);
      await expect(page.getByTestId('backend-offline-banner')).toBeHidden();
    }

    // Navigate back to Control Center and verify light/dark theme toggle
    await navigateToWorkspace(page, WORKSPACE_LABELS[0]!);
    await page.getByRole('button', { name: /Switch to light theme/i }).click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
    await page.getByRole('button', { name: /Switch to dark theme/i }).click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
    expect(requestFailures).toEqual([]);
  });

  test('persists real task lifecycle (queued -> running -> completed) via PostgreSQL backend', async ({
    page,
    request,
  }) => {
    const { consoleErrors, pageErrors, requestFailures } = attachStrictErrorCollectors(page);

    // 1. Create a real queued task in PostgreSQL
    const createRes = await request.post(`${API_BASE}/projects/tasks`, {
      data: {
        tenant_id: TENANT_ID,
        project_id: 'pw-proj-1',
        project_title: 'LivePWProject',
        employee_id: 'emp-pw-1',
        title: 'Real PG task',
      },
    });
    expect(createRes.status()).toBe(200);
    const created = (await createRes.json()) as { task_id: string; status: string };
    expect(created.task_id).toBeTruthy();
    expect(created.status).toBe('queued');

    // Load console and verify task appears as queued (NOT running)
    await page.goto('/');
    await waitForLiveBackendHydration(page);

    const tasksPanel = page.locator('#panel-persisted-tasks');
    const taskRow = tasksPanel.locator('tr').filter({ hasText: created.task_id });
    await expect(taskRow).toBeVisible();
    await expect(taskRow).toContainText('Real PG task');
    await expect(taskRow).toContainText('LivePWProject');
    await expect(taskRow).toContainText('queued');
    await expect(taskRow).not.toContainText('running');

    // 2. Start the task in PostgreSQL and reload page
    const startRes = await request.post(`${API_BASE}/projects/tasks/${created.task_id}/start`);
    expect(startRes.status()).toBe(200);
    const started = (await startRes.json()) as { status: string };
    expect(started.status).toBe('running');

    await page.reload();
    await waitForLiveBackendHydration(page);

    const runningCount = Number(await readMetricValue(page, 'Persisted Running Tasks'));
    expect(runningCount).toBeGreaterThanOrEqual(1);

    const runningTaskRow = page.locator('#panel-persisted-tasks tr').filter({
      hasText: created.task_id,
    });
    await expect(runningTaskRow).toBeVisible();
    await expect(runningTaskRow).toContainText('LivePWProject');
    await expect(runningTaskRow).toContainText('running');

    // 3. Complete the task in PostgreSQL and reload page
    const completeRes = await request.post(`${API_BASE}/projects/tasks/${created.task_id}/complete`);
    expect(completeRes.status()).toBe(200);
    const completed = (await completeRes.json()) as { status: string };
    expect(completed.status).toBe('completed');

    await page.reload();
    await waitForLiveBackendHydration(page);

    const completedTaskRow = page.locator('#panel-persisted-tasks tr').filter({
      hasText: created.task_id,
    });
    await expect(completedTaskRow).toBeVisible();
    await expect(completedTaskRow).toContainText('completed');
    await expect(completedTaskRow).not.toContainText('running');

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
    expect(requestFailures).toEqual([]);
  });

  test('passes responsive layout and WCAG 2.1 AA axe audit across all 8 workspaces', async ({
    page,
  }, testInfo) => {
    const { consoleErrors, pageErrors, requestFailures } = attachStrictErrorCollectors(page);
    await page.goto('/');
    await waitForLiveBackendHydration(page);

    const allViolations: Array<{
      workspace: string;
      id: string;
      impact: string | null | undefined;
      help: string;
      nodes: string[];
    }> = [];

    for (let i = 0; i < WORKSPACE_LABELS.length; i++) {
      const label = WORKSPACE_LABELS[i]!;
      if (i > 0) {
        await navigateToWorkspace(page, label);
        await expect(page.getByTestId('backend-offline-banner')).toBeHidden();
      }

      // On Control Center switch to 2D Fallback for deterministic canvas rendering
      if (i === 0) {
        const fallbackBtn = page.getByRole('button', { name: '2D Fallback' });
        if (await fallbackBtn.isVisible()) {
          await fallbackBtn.click();
          await expect(page.getByText(/2D Canvas Fallback \(VIS-008\)/i)).toBeVisible();
        }
      }

      const axeResults = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa'])
        .analyze();

      for (const v of axeResults.violations) {
        if (v.impact === 'critical' || v.impact === 'serious') {
          allViolations.push({
            workspace: `ws-${i + 1}`,
            id: v.id,
            impact: v.impact,
            help: v.help,
            nodes: v.nodes.map((n) => n.target.join(' ')),
          });
        }
      }

      const layoutMetrics = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth,
      }));
      expect(
        layoutMetrics.scrollWidth,
        `Horizontal overflow on workspace ${i + 1} (${testInfo.project.name})`
      ).toBeLessThanOrEqual(layoutMetrics.clientWidth + 2);
    }

    console.log(
      `[AXE] ${testInfo.project.name}: critical/serious violations=${allViolations.length}`
    );

    expect(
      allViolations,
      `Found critical/serious axe violations:\n${JSON.stringify(allViolations, null, 2)}`
    ).toEqual([]);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
    expect(requestFailures).toEqual([]);
  });

  test('shows Backend offline banner and no invented data when backend is unreachable', async ({
    page,
  }) => {
    // Route abort ONLY inside this dedicated offline test
    await page.route(`${API_BASE}/**`, (route) => route.abort('connectionrefused'));

    await page.goto('/');
    await expect(
      page.getByRole('heading', { name: WORKSPACE_LABELS[0]! })
    ).toBeVisible();

    const offlineBanner = page.getByTestId('backend-offline-banner');
    await expect(offlineBanner).toBeVisible();
    await expect(offlineBanner).toContainText(/Backend offline/i);

    // Must show honest empty state with zero invented projects/tasks/nodes
    const runningCount = Number(await readMetricValue(page, 'Persisted Running Tasks'));
    const projectCount = Number(await readMetricValue(page, 'Governed Projects'));
    expect(runningCount).toBe(0);
    expect(projectCount).toBe(0);

    await expect(page.locator('#panel-persisted-tasks')).toContainText(/No tasks yet/i);
    await expect(page.locator('#panel-employee-states')).toContainText(
      /No employees or hierarchy nodes yet/i
    );
    await expect(page.getByText(/LivePWProject/i)).toHaveCount(0);
    await expect(page.getByText(/Real PG task/i)).toHaveCount(0);
  });
});
