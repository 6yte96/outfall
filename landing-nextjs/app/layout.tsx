import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

const mono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Alone Router — a local-first AI router with a privacy gate",
  description:
    "A small local worker answers what it can. When a task genuinely needs a frontier model, the query is generalised on your machine first — paths, hostnames, repo names and credentials never cross the boundary.",
  keywords: [
    "local-first AI",
    "privacy gate",
    "on-premises LLM",
    "data sovereignty",
    "OpenAI-compatible proxy",
    "local inference",
  ],
  authors: [{ name: "Alone Router contributors" }],
  openGraph: {
    title: "Alone Router — frontier capability without shipping your machine",
    description:
      "A local worker answers what it can. What escalates is generalised on your machine first.",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Alone Router — a local-first AI router with a privacy gate",
    description:
      "A local worker answers what it can. What escalates is generalised on your machine first.",
  },
  robots: { index: true, follow: true },
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${inter.variable} ${mono.variable}`}>
      <body>{children}</body>
    </html>
  );
}