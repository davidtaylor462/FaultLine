import type { ReactNode } from "react";

export const metadata = { title: "FaultLine", description: "Autonomous incident root-cause investigation" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
