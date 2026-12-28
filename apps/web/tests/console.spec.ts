import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

test.describe('AGO Founder Executive Console', () => {
  test('renders Control Center & 3D/2D Company Brain with persisted running state and accessible contrast', async ({
    page,
  }) => {
    await page.goto('/');

    await expect(
      page.getByRole('heading', { name: /1\. Control Center & 3D Brain/i })
    ).toBeVisible();

    // Switch to 2D Canvas fallback (VIS-008) to verify deterministic rendering even without GPU WebGL
    await page.getByRole('button', { name: '2D Fallback' }).click();
    await expect(
      page.getByText(/2D Canvas Fallback \(VIS-008\)/i)
    ).toBeVisible();

    // Toggle persisted run on/off (VIS-002 / VIS-003)
    const toggleBtn = page.getByRole('button', {
      name: /Complete Persisted Run|Start Persisted Run/i,
    });
    const beforeLabel = await toggleBtn.textContent();
    await toggleBtn.click();
    const afterLabel = await toggleBtn.textContent();
    expect(afterLabel).not.toEqual(beforeLabel);

    // Accessibility check (WCAG 2.1 AA)
    const axeResults = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa'])
      .analyze();
    expect(axeResults.violations).toEqual([]);
  });

  test('opens durable employee event popup and distinguishes lifetime vs unread counts', async ({
    page,
  }) => {
    await page.goto('/');

    // Click FORGE node via keyboard-accessible selector
    await page.getByRole('button', { name: /FORGE/i }).first().click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText(/Lifetime Events:/i)).toBeVisible();
    await expect(dialog.getByText(/Unread:/i)).toBeVisible();

    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
  });

  test('navigates across all 8 executive workspaces and toggles light/dark theme', async ({
    page,
  }) => {
    await page.goto('/');

    // Toggle light theme
    await page.getByRole('button', { name: /Switch to light theme/i }).click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');

    const navLabels = [
      /2\. Projects & Pipeline/i,
      /3\. Board & Governance/i,
      /4\. Workforce & Hierarchy/i,
      /5\. Brain Skills & Memory/i,
      /6\. AI Models & Sandbox/i,
      /7\. Economics, Twin & Calendar/i,
      /8\. Chat, Reports & API/i,
    ];

    for (const label of navLabels) {
      await page.getByRole('button', { name: label }).click();
      await expect(page.getByRole('heading', { name: label })).toBeVisible();
    }
  });
});
