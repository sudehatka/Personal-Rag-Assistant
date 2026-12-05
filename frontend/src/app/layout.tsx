import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";

const inter = Inter({
  subsets: ["latin", "latin-ext"],
  variable: "--font-inter",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-jetbrains-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Kişisel Asistan",
  description:
    "Yapılacaklarını, planını, belgelerini ve e-postalarını bir arada yöneten gizlilik odaklı kişisel asistan.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="tr" className={`dark ${inter.variable} ${jetbrainsMono.variable}`}>
      <body className="font-sans bg-[#09090B] text-zinc-100 antialiased selection:bg-white/15 selection:text-white overflow-hidden">
        {children}
      </body>
    </html>
  );
}
