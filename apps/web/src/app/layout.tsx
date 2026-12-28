import type { Metadata, Viewport } from 'next';
import { AgoStoreProvider } from '@/lib/ago-store';
import './globals.css';

export const metadata: Metadata = {
  title: 'AGO Founder Executive Console',
  description:
    'Autonomous Governed Organization — 8-Workspace Executive Console & Interactive 3D Company Brain',
};

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  themeColor: [
    { media: '(prefers-color-scheme: dark)', color: '#0e1116' },
    { media: '(prefers-color-scheme: light)', color: '#f6f8fa' },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" data-theme="dark" suppressHydrationWarning>
      <body>
        <a href="#main-content" className="ago-skip-link">
          Skip to main console content
        </a>
        <AgoStoreProvider>{children}</AgoStoreProvider>
      </body>
    </html>
  );
}
