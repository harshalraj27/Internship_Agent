import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";
import Providers from "./providers";

export const metadata: Metadata = {
  title: "Internship Agent",
  description: "Local dashboard for the Internship Agent",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col bg-zinc-50 text-zinc-900 font-sans">
        <nav className="border-b bg-white">
          <div className="mx-auto flex w-full max-w-6xl gap-4 px-6 py-3 text-sm">
            <span className="font-semibold">Internship Agent</span>
            <Link href="/" className="text-zinc-600 hover:text-zinc-900">
              Today
            </Link>
            <Link href="/discover" className="text-zinc-600 hover:text-zinc-900">
              Discover
            </Link>
            <Link href="/contacts" className="text-zinc-600 hover:text-zinc-900">
              Contacts
            </Link>
            <Link href="/x" className="text-zinc-600 hover:text-zinc-900">
              Add from X
            </Link>
            <Link href="/pipeline" className="text-zinc-600 hover:text-zinc-900">
              Pipeline
            </Link>
            <Link href="/profile" className="text-zinc-600 hover:text-zinc-900">
              Profile
            </Link>
            <Link href="/opportunities" className="text-zinc-600 hover:text-zinc-900">
              Opportunities
            </Link>
            <Link href="/shortlist" className="text-zinc-600 hover:text-zinc-900">
              Shortlist
            </Link>
            <Link href="/health" className="text-zinc-600 hover:text-zinc-900">
              Health
            </Link>
          </div>
        </nav>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
