import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Property Marketplace",
  description: "WhatsApp-first property marketplace",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full">{children}</body>
    </html>
  );
}
