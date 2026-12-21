import type { ReactNode } from "react";
import Link from "next/link";
import "./globals.css";

export const metadata = { title: "FaultLine", description: "Autonomous incident root-cause investigation" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen">
        <header className="flex items-center gap-6 border-b border-line bg-panel px-5 py-3">
          <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight">
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-red" aria-hidden />
            FaultLine
          </Link>
          <nav className="flex gap-4 text-sm text-mute">
            <Link href="/" className="hover:text-ink">Overview</Link>
            <Link href="/observability" className="hover:text-ink">LLM observability</Link>
          </nav>
        </header>
        {children}
      </body>
    </html>
  );
}
