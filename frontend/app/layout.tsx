import type { Metadata } from "next";
import { GeistSans } from "geist/font/sans";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";
import Providers from "./providers";
import AppShell from "@/components/app-shell";

// Fonts are local npm packages (geist, @fontsource): the logon build needs no network.

export const metadata: Metadata = {
  title: "Internship Agent",
  description: "Local dashboard for the Internship Agent",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${GeistSans.variable} h-full antialiased`} suppressHydrationWarning>
      <body className="min-h-full">
        <Providers>
          <AppShell>{children}</AppShell>
        </Providers>
      </body>
    </html>
  );
}
